"""Headless scene/arm/camera integration smoke test; does not modify source USD."""
import json, traceback, sys, time
from pathlib import Path
from isaacsim import SimulationApp
app=SimulationApp({'headless':True,'renderer':'RayTracedLighting','width':640,'height':480})
out=Path(__file__).resolve().parent
result={}
try:
    import numpy as np
    import omni.usd
    from PIL import Image
    from isaacsim.core.api import World
    from isaacsim.core.prims import SingleArticulation, SingleXFormPrim
    from isaacsim.robot.manipulators.examples.franka.kinematics_solver import KinematicsSolver
    from isaacsim.sensors.camera import Camera
    sys.path.insert(0,str(out/'pydeps'))
    sys.path.insert(0,str(out/'show_harness_runtime'))
    from adapters.audit import AuditLog
    from adapters.runtime import assemble, resolved_config
    from isaac_scene_bridge import IsaacSceneBridge
    scene=out.parent/'工位语音取物场景_IsaacSim51'/'scene_with_cameras.usda'
    if not omni.usd.get_context().open_stage(str(scene)): raise RuntimeError('open_stage failed')
    for _ in range(20):app.update()
    world=World(physics_dt=1/60,rendering_dt=1/30,stage_units_in_meters=1.0,physics_prim_path='/World/Physics')
    robot=world.scene.add(SingleArticulation(prim_path='/World/OfficialRobot',name='robot'))
    front=Camera(prim_path='/World/Cameras/Objects',name='front',resolution=(640,480))
    wrist=Camera(prim_path='/World/OfficialRobot/panda_hand/integration_wrist_camera',name='wrist',resolution=(640,480))
    wrist.set_local_pose(translation=np.array([-0.18,0.,-0.14]),orientation=np.array([0.,1.,0.,0.]),camera_axes='usd')
    world.reset()
    if '--dock' in sys.argv:
        root_pos,root_quat=robot.get_world_pose()
        robot.set_world_pose(position=np.array([2.3,0.90,float(root_pos[2])]),orientation=root_quat)
        result['docking_note']='Manually initialized at source table; no navigation was performed.'
    # Mount a side-looking eye-in-hand camera; compute a USD optical pose that
    # points back towards the fingers instead of embedding it in the hand mesh.
    from scipy.spatial.transform import Rotation
    hand_pos,_=SingleXFormPrim('/World/OfficialRobot/panda_hand').get_world_pose()
    camera_pos=hand_pos+np.array([0.40,-0.40,0.50])
    target=hand_pos+np.array([0.,0.03,-0.08])
    z=(camera_pos-target); z=z/np.linalg.norm(z)
    x=np.cross(np.array([0.,0.,1.]),z); x=x/np.linalg.norm(x)
    y=np.cross(z,x)
    q=Rotation.from_matrix(np.column_stack([x,y,z])).as_quat()
    wrist.set_world_pose(position=camera_pos,orientation=q[[3,0,1,2]],camera_axes='usd')
    front.initialize();wrist.initialize()
    for _ in range(100):world.step(render=True)
    base=SingleXFormPrim('/World/OfficialRobot/panda_link0')
    basepos,basequat=base.get_world_pose()
    kin=KinematicsSolver(robot)
    kin.get_kinematics_solver().set_robot_base_pose(basepos,basequat)
    pos,rot=kin.compute_end_effector_pose()
    goal=pos+np.array([0.,0.,0.02])
    action,solved=kin.compute_inverse_kinematics(goal,position_tolerance=0.005)
    result.update(base_world=basepos.tolist(),initial_ee_world=pos.tolist(),target_ee_world=goal.tolist(),ik_solved=bool(solved),dofs=list(robot.dof_names))
    if solved:
        bridge=IsaacSceneBridge(world,robot,kin,front,wrist)
        import cv2
        writer=cv2.VideoWriter(str(out/'controller_smoke_test.mp4'),cv2.VideoWriter_fourcc(*'mp4v'),10,(640,480))
        if not writer.isOpened(): raise RuntimeError('could not create smoke-test video')
        bridge.video_writer=writer
        audit=AuditLog(out/('original_controller_probe_'+str(time.time_ns())))
        runner, robot_adapter, session, controller, logger=assemble(bridge,None,audit,resolved_config({'up_step_m':0.01}))
        before=bridge.get_robot_state().ee_pose.copy()
        action_result=controller.step('MV_UP')
        writer.release();bridge.video_writer=None
        after=bridge.get_robot_state().ee_pose.copy()
        result.update(original_controller_token='MV_UP',base_ee_before=before.tolist(),base_ee_after=after.tolist(),original_controller_delta_m=(after[:3]-before[:3]).tolist(), original_step=str(action_result))
        for _ in range(30):world.step(render=True)
        actual,_=kin.compute_end_effector_pose()
        result.update(actual_ee_world=actual.tolist(),move_distance_m=float(np.linalg.norm(actual-pos)))
        try:
            observation=session.get_observation()
            result['bridge_observation']='accepted by original BridgeSession'
            result['bridge_observation_shapes']={k:list(observation[k].shape) for k in ('agentview','wrist')}
        except Exception as exc:
            result['bridge_observation_error']=str(exc)
            result['camera_frame_metadata']={name:{k:str(v)[:500] for k,v in cam.get_current_frame().items() if k in ('rendering_frame','rendering_time')} for name,cam in [('front',front),('wrist',wrist)]}
    for label,cam in [('front',front),('wrist',wrist)]:
        cp,cq=cam.get_world_pose(camera_axes='usd')
        result[label+'_camera_world_pose']=[cp.tolist(),cq.tolist()]
        image=cam.get_rgba()
        if image is None or not len(image):
            result[label+'_error']='camera returned no frame'
            continue
        Image.fromarray(np.asarray(image,dtype=np.uint8)[:,:,:3]).save(out/(label+'_initial.png'))
        result[label+'_image_shape']=list(image.shape)
    print('PHYSICAL_PROBE',json.dumps(result,ensure_ascii=False),flush=True)
except Exception as exc:
    result['error']=str(exc);result['traceback']=traceback.format_exc()
    print(result['traceback'],flush=True)
finally:
    (out/'physical_probe.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf8')
    app.close()
