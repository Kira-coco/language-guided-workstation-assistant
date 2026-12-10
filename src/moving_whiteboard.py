"""Step-coupled scripted movement of the L03 whiteboard.

Install only while bridge and navigator each increment bridge.physics_steps once
per world.step. This controller never steps the world or increments that counter.
"""
import math

PANEL = '/World/ObstacleBlocker/WhiteboardPanel'


def advance(distance, speed, dt, target):
    """Advance a scalar displacement by one physics interval, clamped at target."""
    if not all(math.isfinite(float(x)) for x in (distance, speed, dt, target)):
        raise ValueError('Motion inputs must be finite')
    if distance < 0 or speed <= 0 or dt <= 0 or target <= 0 or distance > target:
        raise ValueError('Invalid motion inputs')
    result = distance + speed * dt
    return target if result >= target - 1e-12 * max(1., target) else result


def refresh_navigation(nav, controller, lookahead_m=.10):
    """Refresh only whiteboard obstacle bounds, without advancing simulation.

    Actual geometry uses the current measured AABB; planning rectangles include
    the remaining positive-X motion up to lookahead_m.
    """
    import numpy as np
    path = '/World/ObstacleBlocker'
    lookahead_m = float(lookahead_m)
    if not math.isfinite(lookahead_m) or lookahead_m < 0:
        raise ValueError('Lookahead must be finite and nonnegative')
    box = controller.last_bbox
    links = nav.map_metadata.get('robot_link_envelopes')
    if not box or not isinstance(links, list) or not links:
        raise RuntimeError('Whiteboard bounds or robot link envelopes unavailable')
    lo = np.asarray(box['min'], dtype=float)
    hi = np.asarray(box['max'], dtype=float)
    if lo.shape != (3,) or hi.shape != (3,) or not np.isfinite(lo).all() or not np.isfinite(hi).all() or np.any(hi < lo):
        raise RuntimeError('Invalid whiteboard bounds')
    remaining = float(controller.distance) - float(getattr(controller,'observed_progress',controller.progress))
    clearance = float(nav.clearance)
    if not math.isfinite(remaining) or remaining < -1e-4 or not math.isfinite(clearance) or clearance < 0:
        raise RuntimeError('Invalid motion progress or clearance')
    remaining=max(0.,remaining)  # native float32 ray endpoint can overshoot by sub-micrometres
    obstacles = list(nav.static_obstacles)
    if sum(op == path for op, _, _ in obstacles) != 1:
        raise RuntimeError('Navigation map must contain exactly one whiteboard obstacle')
    predicted_hi = hi.copy()
    predicted_hi[0] += min(lookahead_m, max(0., remaining))
    rebuilt = []
    for link in links:
        llo = np.asarray(link['min_relative_xy_world_z'], dtype=float)
        lhi = np.asarray(link['max_relative_xy_world_z'], dtype=float)
        lp = link['path']
        if not lp or llo.shape != (3,) or lhi.shape != (3,) or not np.isfinite(llo).all() or not np.isfinite(lhi).all() or np.any(lhi < llo):
            raise RuntimeError('Invalid robot link envelope')
        if lhi[2] + clearance < lo[2] or llo[2] - clearance > hi[2]:
            continue
        rebuilt.append((lo[:2] - lhi[:2] - clearance,
                        predicted_hi[:2] - llo[:2] + clearance, path, lp))
    if not rebuilt:
        raise RuntimeError('No robot link overlaps the whiteboard vertically')
    nav.static_obstacles = [(op, lo.copy(), hi.copy()) if op == path else (op, olo, ohi)
                            for op, olo, ohi in obstacles]
    nav.bounds = [entry for entry in nav.bounds if entry[2] != path] + rebuilt


class MovingWhiteboard:
    def __init__(self, rt, bridge, speed=1.0, distance=3.4):
        from pxr import Gf, UsdGeom
        self.rt, self.bridge = rt, bridge
        self.world = rt.world
        self.speed, self.distance = float(speed), float(distance)
        advance(0., self.speed, float(self.world.get_physics_dt()), self.distance)
        self._Gf, self._UsdGeom = Gf, UsdGeom
        prim = rt.stage.GetPrimAtPath('/World/ObstacleBlocker')
        if not prim or not prim.IsValid():
            raise RuntimeError('Missing whiteboard prim')
        self.prim = prim
        xf = UsdGeom.Xformable(prim)
        self.op = next((x for x in xf.GetOrderedXformOps() if x.GetOpType() == UsdGeom.XformOp.TypeTranslate), None)
        if self.op is None:
            self.op = xf.AddTranslateOp()
        self.original = tuple(float(x) for x in (self.op.Get() or Gf.Vec3d(0, 0, 0)))
        self.progress = 0.0
        self.started = False
        self.finished = False
        self.start_tick = None
        self.command_start_tick = None
        self.done_tick = None
        self.observed_progress = 0.0
        self.trace = []
        self.last_bbox = None
        self.on_after_step = []
        self._original_step = None
        self._wrapper = None

    def install(self):
        if self._original_step is not None:
            raise RuntimeError('Whiteboard controller already installed')
        self._original_step = self.world.step
        def wrapped(*args, **kwargs):
            moving = self.started and not self.finished
            if moving:
                dt = float(self.world.get_physics_dt())
                next_progress = advance(self.progress, self.speed, dt, self.distance)
                self.op.Set(self._Gf.Vec3d(self.original[0] + next_progress, self.original[1], self.original[2]))
                # Static USD colliders must receive every transform notice,
                # including ticks that the normal 10fps recorder would skip.
                if args:args=(True,)+tuple(args[1:])
                else:kwargs['render']=True
            result = self._original_step(*args, **kwargs)
            if moving:
                self.progress = next_progress
                tick = int(self.bridge.physics_steps) + 1
                if self.command_start_tick is None:self.command_start_tick=tick
                self._sample(tick, dt)
                if self.observed_progress>1e-6 and self.start_tick is None:self.start_tick=tick
                self.finished=self.observed_progress>=self.distance-1e-4
                if self.finished:self.done_tick=tick
                self.trace[-1]['done']=self.finished
                for callback in tuple(self.on_after_step):
                    callback(self)
            return result
        self._wrapper = wrapped
        self.world.step = wrapped
        return self

    def uninstall(self):
        if self._original_step is not None:
            if self.world.step is not self._wrapper:
                raise RuntimeError('world.step wrapper was replaced; refusing to overwrite it')
            self.world.step = self._original_step
            self._original_step = self._wrapper = None

    def start(self):
        if self._original_step is None or self.started:
            raise RuntimeError('Install before starting; motion can start only once')
        self.started = True

    def _sample(self, tick, dt):
        import carb
        from omni.physx import get_physx_scene_query_interface
        U = self._UsdGeom
        box = U.BBoxCache(0, [U.Tokens.default_, U.Tokens.render, U.Tokens.proxy, U.Tokens.guide], False, True).ComputeWorldBound(self.prim).ComputeAlignedRange()
        self.last_bbox = {'min': [float(v) for v in box.GetMin()], 'max': [float(v) for v in box.GetMax()]}
        transform = U.Xformable(self.prim).ComputeLocalToWorldTransform(0)
        world_position = [float(v) for v in transform.ExtractTranslation()]
        hits = []
        def collect(hit):
            if str(hit.collision) == PANEL:
                hits.append({'collision': str(hit.collision), 'position': [float(v) for v in hit.position], 'distance_m': float(hit.distance)})
            return True
        get_physx_scene_query_interface().raycast_all(carb.Float3(self.progress - .3, -1., 1.1), carb.Float3(1., 0., 0.), .6, collect)
        hits.sort(key=lambda h: h['distance_m'])
        if hits:
            actual_offset=hits[0]['position'][0]-getattr(self,'panel_reference_x',-.04)
            self.observed_progress=actual_offset
            correction=actual_offset-self.progress
            self.last_bbox['min'][0]+=correction;self.last_bbox['max'][0]+=correction
        robot_xy = [float(v) for v in self.rt.base.get_world_pose()[0][:2]]
        row = {'tick': tick, 'dt_s': dt, 'commanded_offset_m': self.progress,
               'world_position': world_position, 'bbox': self.last_bbox,
               'panel_ray_hits': hits, 'observed_offset_m':self.observed_progress,'robot_xy': robot_xy, 'done': self.finished,'render_for_physics_sync':True,'physics_bbox':self.last_bbox}
        if self.trace:
            previous = self.trace[-1]
            row['world_velocity_m_s'] = [(a-b)/dt for a,b in zip(world_position, previous['world_position'])]
            if hits and previous['panel_ray_hits']:
                row['panel_ray_velocity_m_s'] = [(a-b)/dt for a,b in zip(hits[0]['position'], previous['panel_ray_hits'][0]['position'])]
        self.trace.append(row)
