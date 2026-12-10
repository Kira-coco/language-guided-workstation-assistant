"""C01 local workstation fixture engineering check; no model task counted."""
import json,time,traceback,sys
from pathlib import Path
from isaacsim import SimulationApp
app=SimulationApp({'headless':True,'renderer':'RayTracedLighting','width':640,'height':480})
root=Path(__file__).resolve().parent;out=root/('cup_preflight_'+str(time.time_ns()));out.mkdir()
data={'evidence_type':'engineering_cup_grasp_truth_targets_not_model_test','steps':[]}
try:
    import numpy as np
    from isaacsim.core.prims import SingleRigidPrim
    from isaacsim.core.utils.types import ArticulationAction
    from scene_runtime import SceneRuntime
    rt=SceneRuntime(app,root.parent/'工位语音取物场景_IsaacSim51'/'scene_with_cameras.usda',dock=(-1.8,1.0),local_cup_fixture=True)
    data['adaptations']=rt.adaptations
    cup=SingleRigidPrim('/World/Props/MugBlue',name='blue_cup_readback');cup.initialize()
    initial,_=cup.get_world_pose();data['initial_cup_origin']=initial.tolist()
    q=np.array([0.,0.,1.,0.])
    fingers=np.array([rt.robot.dof_names.index('panda_finger_joint1'),rt.robot.dof_names.index('panda_finger_joint2')],dtype=np.int32)
    def grip(width):
        before=rt.robot.get_joint_positions()[fingers].copy()
        for f in np.linspace(0,1,80):
            rt.robot.apply_action(ArticulationAction(joint_positions=before*(1-f)+width/2*f,joint_indices=fingers));rt.world.step(render=False)
        for _ in range(120):rt.world.step(render=False)
        return rt.robot.get_joint_positions()[fingers].tolist()
    data['opened']=grip(.08)
    for index,xyz in enumerate([[-1.8,1.25,.95],[initial[0],initial[1],.93],[initial[0],initial[1],.80]]):
        result=rt.move_world(xyz,q) if index==0 else rt.move_linear_world(xyz,q);data['steps'].append(result)
        if not result.get('ik') or result.get('error_m',1)>.01:raise RuntimeError('Cup fixture waypoint not reached: '+str(result))
    rt.calibrate_wrist();rt.save_views(out,'before_grasp')
    data['cup_before_close']=cup.get_world_pose()[0].tolist()
    data['closed']=grip(0)
    data['steps'].append(rt.move_linear_world([initial[0],initial[1],.94],q))
    lifted,_=cup.get_world_pose();data['lift_m']=float(lifted[2]-initial[2]);data['after_lift_origin']=lifted.tolist()
    rt.save_views(out,'lifted')
    for xyz in [[-1.35,1.36,.94],[-1.35,1.36,.80]]:
        result=rt.move_linear_world(xyz,q);data['steps'].append(result)
        if not result.get('ik') or result.get('error_m',1)>.01:raise RuntimeError('Delivery waypoint not reached: '+str(result))
    data['released']=grip(.08);data['steps'].append(rt.move_world([-1.35,1.36,.94],q))
    for _ in range(120):rt.world.step(render=False)
    final,_=cup.get_world_pose();data['final_cup_origin']=final.tolist()
    data['geometric_delivery_check']=bool(abs(final[0]+1.35)<.10 and abs(final[1]-1.36)<.10 and .74<final[2]<.80)
    rt.save_views(out,'released')
except Exception as exc:
    data.update(error=str(exc),traceback=traceback.format_exc());print(data['traceback'],flush=True)
finally:
    try:
        (out/'result.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),'utf8')
        print('CUP_PREFLIGHT_RESULT',str(out),json.dumps(data,ensure_ascii=False),flush=True)
    finally:app.close()
