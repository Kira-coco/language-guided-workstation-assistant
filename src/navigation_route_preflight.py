"""Unloaded S-to-D native-joint route check, not a C04 model episode."""
import json,time,traceback
from pathlib import Path
from isaacsim import SimulationApp
app=SimulationApp({'headless':True,'renderer':'RayTracedLighting','width':960,'height':540})
root=Path(__file__).resolve().parent;out=root/('navigation_route_preflight_'+str(time.time_ns()));out.mkdir()
result={'evidence_type':'engineering_mapped_planar_navigation_without_model_or_payload','steps':[]};writer=None;nav=None
try:
    import numpy as np,cv2
    from scene_runtime import SceneRuntime
    from planar_navigation import PlanarNavigator
    from timestamped_camera import TimestampedCamera
    rt=SceneRuntime(app,root.parent/'工位语音取物场景_IsaacSim51'/'scene_with_cameras.usda')
    overview=TimestampedCamera(prim_path='/World/Cameras/Overview',name='navigation_overview',resolution=(960,540),frame_clock=rt.frame_clock)
    overview.initialize()
    p,_=rt.base.get_world_pose()
    fold=rt.move_world([float(p[0]),float(p[1])+.3,.95],np.array([0.,0.,1.,0.]));result['fold']=fold
    if not fold.get('ik') or fold.get('error_m',1)>.008:raise RuntimeError('Cannot reach stable folded-arm pose')
    for _ in range(20):rt.world.step(render=True)
    writer=cv2.VideoWriter(str(out/'simulation_raw.mp4'),cv2.VideoWriter_fourcc(*'mp4v'),10,(960,540))
    if not writer.isOpened():raise RuntimeError('Overview video unavailable')
    def frame_sink():
        pixels=overview.get_rgba()
        if pixels is not None and len(pixels):writer.write(np.asarray(pixels,dtype=np.uint8)[:,:,:3][:,:,::-1].copy())
    started=time.monotonic();nav=PlanarNavigator(rt,deadline=started+180,frame_sink=frame_sink)
    result['initial_panda_base_xy']=nav.xy().tolist();result['native_joint_world_axes']=nav.axes.tolist()
    result['map']=nav.build_map()
    result['steps'].append(nav.move_to([2.3,.80],speed=.25,check_map=True))
    route=nav.plan([-2.,.80]);result['planned_route']=route
    if route is None:raise RuntimeError('No collision-free mapped path found in L02')
    result['steps'].extend(nav.follow(route,speed=.30))
    result['wall_elapsed_s']=time.monotonic()-started;result['trajectory']=nav.trajectory
    result['final_panda_base_xy']=nav.xy().tolist();result['success']=bool(np.linalg.norm(nav.xy()-[-2.,.8])<.015)
except Exception as exc:
    result.update(success=False,error=str(exc),traceback=traceback.format_exc());print(result['traceback'],flush=True)
    if nav:result['trajectory']=nav.trajectory;result['map']=nav.map_metadata
finally:
    if nav:nav.stop()
    if writer:writer.release()
    (out/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf8')
    print('NAV_ROUTE_RESULT',str(out),'success',result.get('success'),'error',result.get('error'),flush=True)
    app.close()
