"""Engineering diagnostics using simulator truth; NOT a model benchmark episode."""
import json,traceback,time,sys
from pathlib import Path
from isaacsim import SimulationApp
app=SimulationApp({'headless':True,'renderer':'RayTracedLighting','width':640,'height':480})
root=Path(__file__).resolve().parent
output=root/('engineering_preflight_'+str(time.time_ns()));output.mkdir()
data={'evidence_type':'engineering_diagnostic_truth_targets_not_model_test','steps':[]}
try:
    import numpy as np
    from pxr import UsdGeom
    from isaacsim.core.prims import SingleXFormPrim
    from isaacsim.core.utils.types import ArticulationAction
    from scene_runtime import SceneRuntime
    rt=SceneRuntime(app,root.parent/'工位语音取物场景_IsaacSim51'/'scene_with_cameras.usda')
    data['scene_adaptations']=rt.adaptations
    cache=UsdGeom.BBoxCache(0,[UsdGeom.Tokens.default_,UsdGeom.Tokens.render])
    data['objects']={}
    for name in ['Banana','PlateBlue','MugBlue']:
        p=rt.stage.GetPrimAtPath('/World/Props/'+name)
        b=cache.ComputeWorldBound(p).ComputeAlignedRange()
        data['objects'][name]={'min':list(b.GetMin()),'max':list(b.GetMax())}
    for name in ['panda_link0','panda_hand','panda_leftfinger','panda_rightfinger']:
        try:
            p,q=SingleXFormPrim('/World/OfficialRobot/'+name).get_world_pose()
            data[name]={'p':p.tolist(),'q_wxyz':q.tolist()}
        except Exception as e:data[name]={'error':str(e)}
    q=np.array([0.,0.,1.,0.]) # grasp down; finger opening follows world Y
    from scipy.spatial.transform import Rotation
    data['ik_grid']=[]
    for xyz in [[2.3,1.50,.90],[2.45,1.55,.90],[2.65,1.60,.78],[2.65,1.775,.78],[2.15,1.60,.80]]:
        for yaw in [0,90,180,270]:
            qq=(Rotation.from_euler('z',yaw,degrees=True)*Rotation.from_euler('y',180,degrees=True)).as_quat()[[3,0,1,2]]
            act,ok=rt.solver.compute_inverse_kinematics(np.array(xyz),qq,position_tolerance=.005,orientation_tolerance=.1)
            data['ik_grid'].append({'xyz':xyz,'yaw':yaw,'solved':bool(ok)})
    data['steps'].append(rt.move_world([2.45,1.55,.90],q))
    rt.calibrate_wrist();rt.save_views(output,'home')
    banana=SingleXFormPrim('/World/Props/Banana')
    initial,_=banana.get_world_pose();data['banana_initial']=initial.tolist()
    center=(np.array(data['objects']['Banana']['min'])+np.array(data['objects']['Banana']['max']))/2
    data['banana_center_from_bbox']=center.tolist()
    fingers=np.array([rt.robot.dof_names.index('panda_finger_joint1'),rt.robot.dof_names.index('panda_finger_joint2')],dtype=np.int32)
    def grip(width):
        start=rt.robot.get_joint_positions()[fingers].copy()
        for frac in np.linspace(0,1,80):
            rt.robot.apply_action(ArticulationAction(joint_positions=start*(1-frac)+np.array([width/2,width/2])*frac,joint_indices=fingers))
            rt.world.step(render=False)
        for _ in range(120):rt.world.step(render=False)
        return rt.robot.get_joint_positions()[fingers].tolist()
    data['open']=grip(.08)
    for xyz in [[center[0],center[1],.90],[center[0],center[1],center[2]-.006]]:
        data['steps'].append(rt.move_world(xyz,q))
    rt.save_views(output,'before_close')
    p,_=banana.get_world_pose();data['banana_before_close']=p.tolist()
    for part in ['panda_hand','panda_leftfinger','panda_rightfinger']:
        pp,qq=SingleXFormPrim('/World/OfficialRobot/'+part).get_world_pose()
        data['before_close_'+part]={'p':pp.tolist(),'q_wxyz':qq.tolist()}
    data['closed']=grip(0)
    data['steps'].append(rt.move_world([center[0],center[1],.90],q))
    final,_=banana.get_world_pose();data['banana_after_lift']=final.tolist()
    data['measured_rigid_origin_lift_m']=float(final[2]-initial[2])
    rt.save_views(output,'after_lift')
    data['steps'].append(rt.move_world([2.15,1.595,.90],q))
    data['steps'].append(rt.move_world([2.15,1.595,.80],q))
    data['released']=grip(.08)
    data['steps'].append(rt.move_world([2.15,1.595,.90],q))
    for _ in range(120):rt.world.step(render=False)
    rt.save_views(output,'after_release')
    final,_=banana.get_world_pose();data['banana_after_release']=final.tolist()
    cache.Clear()
    for name in ['Banana','PlateBlue']:
        b=cache.ComputeWorldBound(rt.stage.GetPrimAtPath('/World/Props/'+name)).ComputeAlignedRange()
        data[name+'_final_bbox']={'min':list(b.GetMin()),'max':list(b.GetMax())}
except Exception as e:
    data['error']=str(e);data['traceback']=traceback.format_exc();print(data['traceback'],flush=True)
finally:
    (output/'result.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),'utf8')
    print('PREFLIGHT_RESULT',str(output),json.dumps(data,ensure_ascii=False),flush=True)
    app.close()
