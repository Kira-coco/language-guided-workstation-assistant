"""One truth-directed PenPink grip/lift engineering probe; not a model episode."""
import json
import sys
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / ('gripper_feedback_check_' + str(time.time_ns()))
OUT.mkdir()
START = time.monotonic()
DEADLINE = START + 180
result = {'evidence_type': 'engineering_truth_directed_gripper_probe',
          'formal_attempt': False, 'model_calls': 0, 'object': 'PenPink',
          'steps': [], 'success': False}
app = rt = bridge = writer = None

try:
    sys.path.insert(0, str(ROOT / 'pydeps'))
    sys.path.insert(0, str(ROOT / 'show_harness_runtime'))
    from isaacsim import SimulationApp
    app = SimulationApp({'headless': True, 'renderer': 'RayTracedLighting', 'width': 640, 'height': 480})
    import numpy as np
    import cv2
    from pxr import UsdGeom
    from isaacsim.core.prims import SingleRigidPrim
    from scene_runtime import SceneRuntime
    from isaac_scene_bridge import IsaacSceneBridge

    rt = SceneRuntime(app, ROOT.parent / '工位语音取物场景_IsaacSim51' / 'scene_with_cameras.usda', dock=(2.3, 1.12))
    rt.deadline = DEADLINE
    if time.monotonic() >= DEADLINE:
        raise TimeoutError('Engineering probe deadline exceeded during setup')
    result['adaptations'] = rt.adaptations
    result['home'] = rt.move_world([2.3, 1.42, .95], np.array([0., 0., 1., 0.]))
    if not result['home'].get('ik') or result['home'].get('error_m', 1) > .008:
        raise RuntimeError('Home pose unavailable')
    rt.calibrate_wrist()
    bridge = IsaacSceneBridge(rt.world, rt.robot, rt.solver, rt.front, rt.wrist, DEADLINE)
    writer = cv2.VideoWriter(str(OUT / 'simulation_raw.mp4'), cv2.VideoWriter_fourcc(*'mp4v'), 10, (640, 480))
    if not writer.isOpened():
        raise RuntimeError('Cannot open engineering video')
    bridge.video_writer = writer
    body = SingleRigidPrim('/World/Props/PenPink', name='feedback_probe_pen')
    body.initialize()
    initial, _ = body.get_world_pose()
    initial = np.asarray(initial, dtype=float)
    samples = []
    def measure():
        p, q = body.get_world_pose()
        samples.append({'tick': bridge.physics_steps, 'origin': np.asarray(p).tolist(),
                        'quaternion_wxyz': np.asarray(q).tolist(), 'lift_m': float(p[2] - initial[2])})
    bridge.evaluation_hook = measure
    measure()
    bound = UsdGeom.BBoxCache(0, [UsdGeom.Tokens.default_, UsdGeom.Tokens.render]).ComputeWorldBound(rt.stage.GetPrimAtPath('/World/Props/PenPink')).ComputeAlignedRange()
    lo, hi = np.asarray(bound.GetMin(), dtype=float), np.asarray(bound.GetMax(), dtype=float)
    center = (lo + hi) / 2
    result['object_initial_origin'] = initial.tolist()
    result['truth_bbox'] = {'min': lo.tolist(), 'max': hi.tolist()}

    def gripper(close):
        try:
            fb = bridge.execute_gripper(bridge.completed_id + 1, close)
            result['steps'].append({'kind': 'close' if close else 'open', 'status': fb.status,
                                    'detail': fb.detail, 'width_m': fb.state.gripper_width})
            if fb.status != 'completed':
                raise RuntimeError('Gripper feedback did not acknowledge: ' + fb.detail)
        finally:
            (OUT / ('close_qtrace.json' if close else 'open_qtrace.json')).write_text(
                json.dumps(getattr(bridge, 'last_gripper_samples', []), ensure_ascii=False, indent=2), 'utf8')

    def pose(target):
        bp, br = bridge._base_pose()
        pose7 = bridge.get_robot_state().ee_pose.copy()
        pose7[:3] = br.inv().apply(np.asarray(target, dtype=float) - bp)
        fb = bridge.execute_pose(bridge.completed_id + 1, pose7)
        result['steps'].append({'kind': 'pose', 'target_world': list(map(float, target)),
                                'status': fb.status, 'detail': fb.detail})
        if fb.status != 'completed':
            raise RuntimeError('Bridge pose not completed: ' + fb.detail)

    gripper(False)
    pose([center[0], center[1], .92])
    pose([center[0], center[1], center[2] - .006])
    gripper(True)
    pose([center[0], center[1], .92])
    for _ in range(36):
        bridge._tick()
    result['success'] = True  # Engineering procedure completed; this is not a grasp score.
    result['status'] = 'probe_completed'
    result['success_scope'] = 'probe execution only; measured lift reported separately'
except Exception as exc:
    result.update(status='timeout' if isinstance(exc, TimeoutError) else 'error', error=str(exc),
                  traceback=traceback.format_exc())
    print(result['traceback'], flush=True)
finally:
    result['elapsed_s'] = time.monotonic() - START
    if 'samples' in locals():
        result['max_measured_lift_m'] = max((x['lift_m'] for x in samples), default=0.)
        (OUT / 'physics_samples.json').write_text(json.dumps(samples, ensure_ascii=False, indent=2), 'utf8')
    if bridge is not None:
        try:
            bridge.stop()
        except Exception as exc:
            result['stop_error'] = str(exc)
    if writer is not None:
        writer.release()
    (OUT / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), 'utf8')
    print('GRIPPER_FEEDBACK_CHECK', str(OUT), result.get('status'), flush=True)
    if app is not None:
        app.close()
