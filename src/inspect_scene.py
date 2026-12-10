"""Read-only Isaac Sim probe of the delivered L02 scene and robot articulation."""
import json, time
from pathlib import Path
from isaacsim import SimulationApp
app = SimulationApp({'headless': True, 'renderer': 'RayTracedLighting', 'width': 640, 'height': 480})
try:
    import omni.usd
    from pxr import Usd, UsdGeom, UsdPhysics, Gf
    from isaacsim.core.api import World
    from isaacsim.core.prims import SingleArticulation
    here=Path(__file__).resolve().parent
    scene=here.parent/'工位语音取物场景_IsaacSim51'/'scene_with_cameras.usda'
    ok=omni.usd.get_context().open_stage(str(scene))
    if not ok: raise RuntimeError('Could not open scene')
    for _ in range(30): app.update()
    stage=omni.usd.get_context().get_stage()
    prims=[]
    for p in stage.Traverse():
        path=str(p.GetPath())
        if path.startswith('/World/OfficialRobot') and (p.HasAPI(UsdPhysics.ArticulationRootAPI) or p.IsA(UsdPhysics.Joint) or p.IsA(UsdGeom.Camera)):
            prims.append({'path':path,'type':p.GetTypeName(),'articulation':p.HasAPI(UsdPhysics.ArticulationRootAPI)})
    for name in ['Banana','PlateBlue','MugBlue']:
        p=stage.GetPrimAtPath('/World/Props/'+name)
        prims.append({'path':str(p.GetPath()),'valid':bool(p),'rigid':p.HasAPI(UsdPhysics.RigidBodyAPI),'transform':str(UsdGeom.XformCache().GetLocalToWorldTransform(p))})
    world=World(physics_dt=1/60, rendering_dt=1/30, stage_units_in_meters=1.0, physics_prim_path='/World/Physics')
    roots=[x['path'] for x in prims if x.get('articulation')]
    data={'scene':str(scene),'roots':roots,'prims':prims,'attempts':[]}
    for path in ['/World/OfficialRobot']+roots:
        try:
            robot=SingleArticulation(prim_path=path,name='probe_robot')
            world.scene.add(robot);world.reset()
            data['robot']={'path':path,'dof_names':list(robot.dof_names),'positions':robot.get_joint_positions().tolist()}
            for _ in range(5):world.step(render=False)
            break
        except Exception as exc:
            data['attempts'].append({'path':path,'error':str(exc)})
            try: world.scene.remove_object('probe_robot',registry_only=True)
            except Exception: pass
    (here/'scene_probe.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),'utf8')
    print('PROBE_RESULT',json.dumps(data,ensure_ascii=False),flush=True)
finally:
    app.close()
