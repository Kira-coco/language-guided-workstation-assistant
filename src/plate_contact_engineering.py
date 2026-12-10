"""Single lower-stiffness loaded-plate contact engineering probe; no model."""
import argparse,json, sys, time, traceback,hashlib
from pathlib import Path

root = Path(__file__).resolve().parent
parser=argparse.ArgumentParser();parser.add_argument('--rim-y',type=float,default=1.695);parser.add_argument('--approach-z',type=float,default=.92);parser.add_argument('--grasp-z',type=float,default=.77037);parser.add_argument('--stiffness',type=float,default=1000.);parser.add_argument('--filter-fixed-mount',action='store_true');parser.add_argument('--center-loaded',action='store_true');parser.add_argument('--exact-relation',action='store_true');parser.add_argument('--loaded-x-offset',type=float,default=-.075);parser.add_argument('--smooth',action='store_true');parser.add_argument('--short-base-check',action='store_true');parser.add_argument('--arm-speed',type=float,default=.04);parser.add_argument('--angular-speed',type=float,default=.1);parser.add_argument('--approach-speed',type=float);args=parser.parse_args()
out = root / ('plate_contact_engineering_' + str(time.time_ns()))
out.mkdir()
start = time.monotonic()
deadline = start + 300
summary = {'evidence_type': 'truth_directed_one_contact_gain_engineering_trial',
           'formal_attempt': False, 'model_calls': 0, 'prepared_fixture': True,
           'requested_finger_stiffness': args.stiffness, 'steps': [], 'success': False,
           'prior_formal_attempt': 'C09_1794424441491015400'}
summary['truth_directed_contact_xyz']=[2.15,args.rim_y,args.grasp_z]
summary['truth_directed_approach_xyz']=[2.15,args.rim_y,args.approach_z]
summary['requested_cartesian_speed_m_s']=args.arm_speed
summary['requested_cartesian_angular_speed_rad_s']=args.angular_speed
summary['physics_dt_s']=1/60
summary['parameters']=vars(args)
for source_name in ['plate_contact_engineering.py','isaac_scene_bridge.py']:
    data=(root/source_name).read_bytes();(out/source_name).write_bytes(data)
    summary.setdefault('source_sha256',{})[source_name]=hashlib.sha256(data).hexdigest()
app = rt = bridge = writer = evaluator = contacts = monitor = None
samples = []
try:
    sys.path[:0] = [str(root / 'pydeps'), str(root / 'show_harness_runtime')]
    from isaacsim import SimulationApp
    app = SimulationApp({'headless': True, 'renderer': 'RayTracedLighting', 'width': 640, 'height': 480})
    import numpy as np, cv2
    from pxr import UsdPhysics
    from isaacsim.core.prims import SingleRigidPrim
    from scene_runtime import SceneRuntime
    from isaac_scene_bridge import IsaacSceneBridge
    from mobile_object_evaluator import MobileObjectEvaluator
    from contact_diagnostics import ContactRecorder,PlateBaseContactMonitor
    from banana_plate_geometry import BananaCollisionGeometry

    rt = SceneRuntime(app, root.parent / '工位语音取物场景_IsaacSim51' / 'scene_with_cameras.usda',
                      dock=(2.3, 1.12), plated_initial=True,contact_reports=True,filter_fixed_mount_overlap=args.filter_fixed_mount,preplated_centered=args.center_loaded,preplated_x_offset_m=args.loaded_x_offset)
    rt.deadline = deadline
    if time.monotonic() >= deadline: raise TimeoutError('Deadline exceeded during scene setup')
    drives = []
    for prim in rt.stage.Traverse():
        path = str(prim.GetPath())
        if path.startswith('/World/OfficialRobot/') and 'finger' in path and prim.IsA(UsdPhysics.Joint):
            drive = UsdPhysics.DriveAPI.Get(prim, 'linear')
            if drive:
                before = {'stiffness': drive.GetStiffnessAttr().Get(), 'damping': drive.GetDampingAttr().Get(),
                          'max_force': drive.GetMaxForceAttr().Get()}
                drive.CreateStiffnessAttr(args.stiffness); drive.CreateDampingAttr(100.); drive.CreateMaxForceAttr(40.)
                after = {'stiffness': drive.GetStiffnessAttr().Get(), 'damping': drive.GetDampingAttr().Get(),
                         'max_force': drive.GetMaxForceAttr().Get()}
                drives.append({'path': path, 'before': before, 'after': after})
    summary['drive_authored_readback'] = drives
    controller=rt.robot.get_articulation_controller()
    kps,kds=controller.get_gains();kps=np.array(kps,copy=True);kds=np.array(kds,copy=True)
    finger_indices=[rt.robot.dof_names.index('panda_finger_joint'+str(i)) for i in (1,2)]
    kps[finger_indices]=args.stiffness;kds[finger_indices]=100.
    controller.set_gains(kps=kps,kds=kds)
    actual_kps,actual_kds=controller.get_gains()
    summary['live_articulation_gain_readback']={'stiffness':np.asarray(actual_kps)[finger_indices].tolist(),'damping':np.asarray(actual_kds)[finger_indices].tolist()}
    if not np.allclose(np.asarray(actual_kps)[finger_indices],args.stiffness) or not np.allclose(np.asarray(actual_kds)[finger_indices],100.):raise RuntimeError('Live articulation gains do not match the requested contact setting')
    summary['drive_readback_scope'] = 'USD attributes plus native articulation-controller gain setter and physics-view gain readback'
    if len(drives) != 2 or any(x['after'] != {'stiffness': args.stiffness, 'damping': 100., 'max_force': 40.} for x in drives):
        raise RuntimeError('Expected two authored finger drives with requested values')
    for _ in range(12):
        if time.monotonic() >= deadline: raise TimeoutError('Deadline exceeded applying drive settings')
        rt.world.step(render=False)
    summary['adaptations'] = rt.adaptations
    home = rt.move_world([2.3, 1.42, .95], np.array([0., 0., 1., 0.]))
    summary['home'] = home
    if not home.get('ik') or home.get('error_m', 1) > .008: raise RuntimeError('Home unreachable')
    rt.calibrate_wrist()
    bridge = IsaacSceneBridge(rt.world, rt.robot, rt.solver, rt.front, rt.wrist, deadline)
    bridge.cartesian_time_profile='quintic' if args.smooth else 'linear'
    bridge.cartesian_speed_limit_m_s=args.arm_speed
    bridge.cartesian_angular_speed_limit_rad_s=args.angular_speed
    summary['cartesian_time_profile']=bridge.cartesian_time_profile
    writer = cv2.VideoWriter(str(out / 'simulation_raw.mp4'), cv2.VideoWriter_fourcc(*'mp4v'), 10, (640, 480))
    if not writer.isOpened(): raise RuntimeError('Cannot open engineering video')
    bridge.video_writer = writer
    if args.exact_relation:monitor=PlateBaseContactMonitor(rt.stage,lambda:bridge.physics_steps+1)
    evaluator = MobileObjectEvaluator(rt, bridge, 'PlateBlue', assembly_delivery=True, preplated_initial=True,exact_collision_relation=args.exact_relation,contact_monitor=monitor)
    bridge.evaluation_hook = evaluator.sample
    if not args.exact_relation:evaluator.sample()
    bodies = []
    for name in ('PlateBlue', 'Banana'):
        body = SingleRigidPrim('/World/Props/' + name, name='contact_probe_' + name)
        body.initialize(); bodies.append((name, body))
    baseline = {name: np.asarray(body.get_world_pose()[0], dtype=float).copy() for name, body in bodies}
    summary['initial_origins'] = {name: p.tolist() for name, p in baseline.items()}
    body_map=dict(bodies);geometry=BananaCollisionGeometry(rt.stage,*body_map['Banana'].get_world_pose())
    (out/'exact_collision_spheres_initial.json').write_text(json.dumps(geometry.spheres,ensure_ascii=False,indent=2),'utf8')
    original_tick = bridge._tick
    def record_state():
        record = {'tick': bridge.physics_steps,
                  'joint_positions_m': np.asarray(rt.robot.get_joint_positions()[bridge.fingers]).tolist(),
                  'arm_joint_positions_rad':np.asarray(rt.robot.get_joint_positions()[bridge.arm_joints]).tolist(),
                  'arm_api_joint_velocities_rad_s':np.asarray(rt.robot.get_joint_velocities()[bridge.arm_joints]).tolist()}
        tcp, rotation = bridge._ee_world(); record['tcp_world_m'] = np.asarray(tcp).tolist();record['tcp_world_quaternion_xyzw']=rotation.as_quat().tolist()
        basep,baseq=rt.base.get_world_pose();record['base_world_m']=np.asarray(basep).tolist();record['base_world_quaternion_wxyz']=np.asarray(baseq).tolist()
        record['tcp_base_pose_xyzw']=bridge.get_robot_state().ee_pose.tolist()
        for name, body in bodies:
            p, q = body.get_world_pose()
            record[name] = {'origin': np.asarray(p).tolist(), 'quaternion_wxyz': np.asarray(q).tolist(),
                            'lift_m': float(p[2] - baseline[name][2])}
        projection=geometry.evaluate((record['Banana']['origin'],record['Banana']['quaternion_wxyz']),(record['PlateBlue']['origin'],record['PlateBlue']['quaternion_wxyz']))
        record['exact_collision_projection']={k:v for k,v in projection.items() if k!='colliders'}
        samples.append(record)
    def tick(*args, **kwargs):
        original_tick(*args, **kwargs)
        record_state()
    bridge._tick = tick

    def grip(close):
        try:
            fb = bridge.execute_gripper(bridge.completed_id + 1, close)
            summary['steps'].append({'kind': 'close' if close else 'open', 'status': fb.status,
                                     'detail': fb.detail, 'width_m': fb.state.gripper_width})
            if fb.status != 'completed': raise RuntimeError('Gripper not acknowledged: ' + fb.detail)
        finally:
            (out / ('close_qtrace.json' if close else 'open_qtrace.json')).write_text(
                json.dumps(getattr(bridge, 'last_gripper_samples', []), ensure_ascii=False, indent=2), 'utf8')

    def pose(target):
        bridge.cartesian_speed_limit_m_s=args.approach_speed if args.approach_speed is not None and not any(x['kind']=='pose' for x in summary['steps']) else args.arm_speed
        pose_started=time.monotonic();pose_tick=bridge.physics_steps
        bp, br = bridge._base_pose(); pose7 = bridge.get_robot_state().ee_pose.copy()
        pose7[:3] = br.inv().apply(np.asarray(target, dtype=float) - bp)
        fb = bridge.execute_pose(bridge.completed_id + 1, pose7)
        summary['steps'].append({'kind': 'pose', 'target_world': target, 'status': fb.status, 'detail': fb.detail,'start_tick':pose_tick,'end_tick':bridge.physics_steps,'simulation_s':(bridge.physics_steps-pose_tick)*rt.world.get_physics_dt(),'wall_clock_s':time.monotonic()-pose_started,'set_speed_m_s':bridge.cartesian_speed_limit_m_s})
        if fb.status != 'completed': raise RuntimeError('Pose not completed: ' + fb.detail)

    if args.exact_relation:
        for _ in range(6):bridge._tick()
        if not evaluator.initial_relation_valid:raise RuntimeError('Prepared load is not verified before robot commands')
    grip(False)
    pose([2.15, args.rim_y, args.approach_z])
    summary['contact_recording_start_tick']=bridge.physics_steps+1
    summary['contact_report_paths']=rt.contact_report_paths
    contacts=ContactRecorder(rt.stage,lambda:bridge.physics_steps+1,max_records=20000,max_points=100000)
    pose([2.15, args.rim_y, args.grasp_z])
    grip(True)
    pose([2.15, args.rim_y, .86])
    for _ in range(126): bridge._tick()
    if args.short_base_check:
        from planar_navigation import PlanarNavigator
        bp,_=rt.base.get_world_pose();pose([float(bp[0]),float(bp[1])+.3,.98])
        def frame():
            pixels=rt.front.get_rgba()
            if pixels is not None and len(pixels):writer.write(np.asarray(pixels,dtype=np.uint8)[:,:,:3][:,:,::-1].copy())
        nav=PlanarNavigator(rt,deadline=deadline,frame_sink=frame,time_profile='quintic',target_acceleration_limit=.15)
        def nav_tick():
            bridge.physics_steps+=1
            if bridge.physics_steps%6==0:evaluator.sample()
            record_state()
        nav.physics_hook=nav_tick
        try:
            summary['short_base_map']=nav.build_map(['PlateBlue','Banana'])
            summary['short_base_move']=nav.move_to([float(bp[0]),float(bp[1])-.20],speed=.25,check_map=True)
        finally:
            (out/'short_base_trajectory.json').write_text(json.dumps(nav.trajectory,ensure_ascii=False,indent=2),'utf8');nav.stop()
        for _ in range(126):bridge._tick()
    summary.update(status='probe_completed', success=True,
                   success_scope='engineering sequence completed; optional base move is only 20cm at source, not D delivery or model-task success')
except Exception as exc:
    summary.update(status='timeout' if isinstance(exc, TimeoutError) else 'error', error=str(exc),
                   traceback=traceback.format_exc())
    print(summary['traceback'], flush=True)
finally:
    summary['elapsed_s'] = time.monotonic() - start
    if monitor is not None:
        (out/'plate_base_contact_monitor.json').write_text(json.dumps(monitor.snapshot(),ensure_ascii=False,indent=2),'utf8');monitor.close()
    if contacts is not None:
        contact_data=contacts.snapshot();contacts.close()
        (out/'contacts.json').write_text(json.dumps(contact_data,ensure_ascii=False,indent=2),'utf8')
        summary['contact_report_quality']={k:v for k,v in contact_data.items() if k!='records'}
    if samples:
        summary['max_lift_m'] = {name: max(x[name]['lift_m'] for x in samples) for name in ('PlateBlue', 'Banana')}
        (out / 'physics_every_tick.json').write_text(json.dumps(samples, ensure_ascii=False, indent=2), 'utf8')
    if evaluator is not None:
        summary['physics_evaluation'] = evaluator.result()
        (out / 'support_samples.json').write_text(json.dumps(evaluator.samples, ensure_ascii=False, indent=2), 'utf8')
    if bridge is not None:
        try: bridge.stop()
        except Exception as exc: summary['stop_error'] = str(exc)
    if writer is not None: writer.release()
    (out / 'result.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), 'utf8')
    print('PLATE_CONTACT_ENGINEERING', str(out), summary.get('status'), flush=True)
    if app is not None: app.close()
