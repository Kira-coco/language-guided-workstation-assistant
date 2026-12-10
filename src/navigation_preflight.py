"""Native planar-drive engineering calibration; no model/benchmark reruns."""
import json,time,traceback
from pathlib import Path
from isaacsim import SimulationApp
app=SimulationApp({'headless':True,'renderer':'RayTracedLighting','width':640,'height':480})
root=Path(__file__).resolve().parent;out=root/('navigation_preflight_'+str(time.time_ns()));out.mkdir()
data={'evidence_type':'engineering_base_joint_calibration_not_model_task','samples':[]}
try:
    import numpy as np
    from pxr import UsdGeom,UsdPhysics
    from isaacsim.core.utils.types import ArticulationAction
    from isaacsim.core.prims import SingleRigidPrim
    from scene_runtime import SceneRuntime
    rt=SceneRuntime(app,root.parent/'工位语音取物场景_IsaacSim51'/'scene_with_cameras.usda')
    p,q=rt.base.get_world_pose();data['base_initial']=p.tolist();data['base_initial_quaternion_wxyz']=q.tolist()
    data['dofs']=list(rt.robot.dof_names);data['joints_initial']=rt.robot.get_joint_positions().tolist()
    fold=rt.move_world([float(p[0]),float(p[1])+.3,.95],np.array([0.,0.,1.,0.]))
    data['fold_result']=fold
    cache=UsdGeom.BBoxCache(0,[UsdGeom.Tokens.default_,UsdGeom.Tokens.render])
    data['obstacle_bounds']={}
    for name in ['ObstacleCart','ObstacleChair','ObstacleBlocker','Furniture','Room']:
        prim=rt.stage.GetPrimAtPath('/World/'+name)
        if prim and prim.IsActive():
            bb=cache.ComputeWorldBound(prim).ComputeAlignedRange()
            data['obstacle_bounds'][name]={'min':list(bb.GetMin()),'max':list(bb.GetMax())}
    data['base_links']=[]
    data['joint_specs']=[]
    bodies={}
    for prim in rt.stage.Traverse():
        path=str(prim.GetPath())
        if path.startswith('/World/OfficialRobot') and prim.HasAPI(UsdPhysics.RigidBodyAPI) and ('base' in prim.GetName() or 'chassis' in prim.GetName()):
            bb=cache.ComputeWorldBound(prim).ComputeAlignedRange()
            data['base_links'].append({'path':path,'min':list(bb.GetMin()),'max':list(bb.GetMax())})
            body=SingleRigidPrim(path,name='nav_probe_'+prim.GetName());body.initialize();bodies[path]=body
        if path.startswith('/World/OfficialRobot') and prim.IsA(UsdPhysics.Joint) and ('dummy' in path or prim.IsA(UsdPhysics.FixedJoint)):
            data['joint_specs'].append({'path':path,'type':prim.GetTypeName(),'body0':[str(p) for p in prim.GetRelationship('physics:body0').GetTargets()],'body1':[str(p) for p in prim.GetRelationship('physics:body1').GetTargets()],'attrs':{a.GetName():str(a.Get()) for a in prim.GetAttributes() if a.GetName().startswith(('physics:','physxJoint:'))}})
    data['initial_body_poses']={path:body.get_world_pose()[0].tolist() for path,body in bodies.items()}
    if not fold.get('ik') or fold.get('error_m',1)>.01:raise RuntimeError('Cannot fold arm into navigation clearance pose')
    names=['dummy_base_prismatic_x_joint','dummy_base_prismatic_y_joint']
    indices=np.array([rt.robot.dof_names.index(n) for n in names],dtype=np.int32)
    initial=rt.robot.get_joint_positions()[indices].copy()
    data['axis_joint_names']=names;data['axis_calibration']=[]
    for axis in range(2):
        target=initial.copy();target[axis]+=.02
        before=rt.base.get_world_pose()[0].copy()
        rt.robot.apply_action(ArticulationAction(joint_positions=target,joint_indices=indices))
        for _ in range(120):rt.world.step(render=False)
        actual=rt.base.get_world_pose()[0].copy()
        data['axis_calibration'].append({'axis':names[axis],'commanded_joint_delta_m':.02,'world_delta':(actual-before).tolist(),'measured_joint_positions':rt.robot.get_joint_positions()[indices].tolist()})
        for _ in range(3):rt.world.step(render=True)
        data['axis_calibration'][-1]['body_poses']={path:body.get_world_pose()[0].tolist() for path,body in bodies.items()}
        rt.robot.apply_action(ArticulationAction(joint_positions=initial,joint_indices=indices))
        for _ in range(120):rt.world.step(render=False)
    jacobian=np.column_stack([np.array(x['world_delta'])[:2]/.02 for x in data['axis_calibration']])
    data['world_xy_per_joint_xy']=jacobian.tolist();data['condition_number']=float(np.linalg.cond(jacobian))
    rt.save_views(out,'after_calibration')
    data['base_final']=rt.base.get_world_pose()[0].tolist()
except Exception as exc:
    data.update(error=str(exc),traceback=traceback.format_exc());print(data['traceback'],flush=True)
finally:
    (out/'result.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),'utf8')
    print('NAV_PREFLIGHT_RESULT',str(out),json.dumps(data,ensure_ascii=False),flush=True)
    app.close()
