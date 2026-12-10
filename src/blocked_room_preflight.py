"""L03 mapped-room engineering preflight, not a model task or formal attempt."""
import json
import sys
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent
START = time.monotonic()
DEADLINE = START + 180.0
OUT = ROOT / ('blocked_room_preflight_' + str(time.time_ns()))
OUT.mkdir()
RESULT = {'evidence_type': 'engineering_layout_scan_without_model_or_payload',
          'formal_attempt': False, 'layout': 'L03', 'deadline_s': 180,
          'navigation_method': 'static USD collision map and native planar joints; not wheel traction'}
app = writer = nav = rt = None


def check_deadline():
    if time.monotonic() >= DEADLINE:
        raise TimeoutError('Engineering preflight exceeded 180 seconds')


try:
    sys.path.insert(0, str(ROOT / 'pydeps'))
    sys.path.insert(0, str(ROOT / 'show_harness_runtime'))
    from isaacsim import SimulationApp
    app = SimulationApp({'headless': True, 'renderer': 'RayTracedLighting', 'width': 960, 'height': 540})
    check_deadline()
    import numpy as np
    import cv2
    from pxr import Gf, UsdGeom, UsdPhysics
    from scene_runtime import SceneRuntime
    from planar_navigation import PlanarNavigator
    from timestamped_camera import TimestampedCamera

    rt = SceneRuntime(app, ROOT.parent / '工位语音取物场景_IsaacSim51' / 'L03_with_cameras.usda', dock=(2.3, 1.12))
    rt.deadline = DEADLINE
    check_deadline()
    RESULT['adaptations'] = rt.adaptations
    fold = rt.move_world([2.3, 1.42, .95], np.array([0., 0., 1., 0.]))
    RESULT['fold'] = fold
    if not fold.get('ik') or fold.get('error_m', 1) > .008:
        raise RuntimeError('Cannot reach the requested folded arm pose')
    overview = TimestampedCamera(prim_path='/World/Cameras/Overview', name='blocked_room_overview',
                                 resolution=(960, 540), frame_clock=rt.frame_clock)
    overview.initialize()
    for _ in range(12):rt.world.step(render=True)
    writer = cv2.VideoWriter(str(OUT / 'simulation_raw.mp4'), cv2.VideoWriter_fourcc(*'mp4v'), 10, (960, 540))
    if not writer.isOpened():
        raise RuntimeError('Overview video unavailable')

    def capture(name=None, step=True):
        check_deadline()
        if step:
            rt.world.step(render=True)
        pixels = overview.get_rgba()
        if pixels is None or not len(pixels):
            raise RuntimeError('Overview camera unavailable')
        frame = np.asarray(pixels, dtype=np.uint8)[:, :, :3][:, :, ::-1].copy()
        writer.write(frame)
        if name is not None:
            from PIL import Image
            Image.fromarray(frame[:,:,::-1]).save(OUT/name)

    for _ in range(12):
        capture()
    capture('before.png')
    nav = PlanarNavigator(rt, deadline=DEADLINE, frame_sink=lambda: capture(step=False))
    RESULT['initial_panda_base_xy'] = nav.xy().tolist()
    RESULT['initial_map'] = nav.build_map()
    retreat = [2.3, .80]
    retreat_free = bool(nav.line_free(nav.xy(), retreat))
    RESULT['retreat_line_free'] = retreat_free
    if retreat_free:
        RESULT['retreat'] = nav.move_to(retreat, speed=.25, check_map=True)
    else:
        RESULT['retreat'] = {'performed': False, 'reason': 'initial retreat segment is not collision-free'}

    def plan_actual():
        check_deadline()
        try:
            route = nav.plan([-1.8, 1.0])
            return {'route': route, 'route_available': route is not None,
                    'basis': 'mapped collision geometry'}
        except RuntimeError as exc:
            text = str(exc)
            if any(s in text for s in ('Navigation start overlaps', 'Navigation goal overlaps', 'Grid start/goal blocked')):
                return {'route': None, 'route_available': False, 'reason': text,
                        'basis': 'mapped collision geometry'}
            raise

    RESULT['before'] = plan_actual()
    from static_collision_probe import probe_whiteboard,verify_relocation
    RESULT['collision_before']=probe_whiteboard()
    RESULT['before']['base_xy'] = nav.xy().tolist()
    if RESULT['before']['route_available']:
        RESULT['fixture_change'] = 'none: original L03 had a mapped route'
        RESULT['status'] = 'original_route_available'
        RESULT['old_path_blocked'] = False
        RESULT['new_route_free'] = None
    else:
        blocker = rt.stage.GetPrimAtPath('/World/ObstacleBlocker')
        if not blocker or not blocker.IsValid():
            raise RuntimeError('Original /World/ObstacleBlocker is missing')
        colliders = [p for p in rt.stage.Traverse()
                     if str(p.GetPath()).startswith('/World/ObstacleBlocker/') and p.HasAPI(UsdPhysics.CollisionAPI)]
        if not colliders or any(p.GetAttribute('physics:collisionEnabled').Get() is False for p in colliders):
            raise RuntimeError('Blocker collision geometry is missing or disabled')
        def blocker_bounds():
            cache = UsdGeom.BBoxCache(0, [UsdGeom.Tokens.default_, UsdGeom.Tokens.render])
            bounds = cache.ComputeWorldBound(blocker).ComputeAlignedRange()
            return np.asarray(bounds.GetMin(), dtype=float), np.asarray(bounds.GetMax(), dtype=float)
        old_lo, old_hi = blocker_bounds()
        transform = UsdGeom.Xformable(blocker)
        if transform.GetOrderedXformOps():
            raise RuntimeError('Unexpected blocker root transform; cannot apply the scripted fixture move safely')
        transform.AddTranslateOp().Set(Gf.Vec3d(3.4, 0, 0))
        RESULT['fixture_change'] = {'kind': 'scripted human fixture relocation, not a model action',
                                    'prim': '/World/ObstacleBlocker', 'translation_m': [3.4, 0, 0],
                                    'collision_geometry_preserved': True}
        for _ in range(12):
            capture()
        capture('after.png')
        new_lo, new_hi = blocker_bounds()
        if not np.allclose(new_lo - old_lo, [3.4, 0, 0], atol=.005) or not np.allclose(new_hi - old_hi, [3.4, 0, 0], atol=.005):
            raise RuntimeError('Blocker world bounds did not follow the authored fixture move')
        if any(p.GetAttribute('physics:collisionEnabled').Get() is False for p in colliders):
            raise RuntimeError('Blocker collision geometry was disabled')
        RESULT['fixture_change'].update(before_bounds=[old_lo.tolist(), old_hi.tolist()],
                                        after_bounds=[new_lo.tolist(), new_hi.tolist()])
        RESULT['after_map'] = nav.build_map()
        RESULT['collision_after']=probe_whiteboard()
        RESULT['actual_physx_collider_relocated']=verify_relocation(RESULT['collision_before'],RESULT['collision_after'])
        if not RESULT['actual_physx_collider_relocated']:raise RuntimeError('USD relocation not confirmed by actual PhysX collision rays')
        RESULT['after'] = plan_actual()
        RESULT['after']['base_xy'] = nav.xy().tolist()
        RESULT['old_path_blocked'] = True
        RESULT['new_route_free'] = RESULT['after']['route_available']
        RESULT['status'] = 'route_opened' if RESULT['new_route_free'] else 'still_blocked'
    RESULT['success'] = RESULT['status'] in ('original_route_available', 'route_opened')
except Exception as exc:
    RESULT.update(success=False, status='timeout' if isinstance(exc, TimeoutError) else 'error',
                  error=str(exc), traceback=traceback.format_exc())
    print(RESULT['traceback'], flush=True)
finally:
    RESULT['elapsed_s'] = time.monotonic() - START
    if nav is not None:
        RESULT['trajectory'] = nav.trajectory
        try:
            nav.stop()
        except Exception as exc:
            RESULT['stop_error'] = str(exc)
    if writer is not None:
        writer.release()
    (OUT / 'result.json').write_text(json.dumps(RESULT, ensure_ascii=False, indent=2), 'utf8')
    print('BLOCKED_ROOM_PREFLIGHT', str(OUT), RESULT.get('status'), flush=True)
    if app is not None:
        app.close()
