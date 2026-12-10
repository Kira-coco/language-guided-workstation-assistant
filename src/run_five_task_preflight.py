"""Zero-model engineering check of the new D start and outbound native route."""
import json,os,sys,time,traceback
from pathlib import Path
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'pydeps'));sys.path.insert(0,str(ROOT/'show_harness_runtime'))
out=ROOT/('five_task_preflight_'+str(time.time_ns()));out.mkdir()
deadline=min(time.monotonic()+180,float(os.environ.get('C09_WATCHDOG_DEADLINE_MONOTONIC',time.monotonic()+180))-3)
from isaacsim import SimulationApp
app=SimulationApp({'headless':True,'renderer':'RayTracedLighting','width':640,'height':480})
summary={'scope':'engineering only: no model or formal task attempt','model_calls':0,'success':False}
nav=None
try:
    import numpy as np
    from scene_runtime import SceneRuntime
    from planar_navigation import PlanarNavigator
    rt=SceneRuntime(app,ROOT.parent/'工位语音取物场景_IsaacSim51'/'scene_with_cameras.usda',dock=(-1.8,1.0),plated_initial=False,filter_fixed_mount_overlap=True)
    rt.deadline=deadline
    home=rt.move_world([-1.8,1.3,.98],np.array([0.,0.,1.,0.]));summary['home']=home
    if not home.get('ik') or home.get('error_m',1)>.008:raise RuntimeError('Initial home not reached')
    rt.save_views(out,'D_start')
    nav=PlanarNavigator(rt,deadline=deadline,time_profile='quintic',target_acceleration_limit=.3)
    summary['map']=nav.build_map();summary['start_free']=nav.point_free(nav.xy());summary['source_egress_free']=nav.point_free([2.3,.8]);summary['source_dock_free']=nav.point_free([2.3,1.12])
    route=nav.plan([2.3,.8]);summary['route']=route
    if route is None:raise RuntimeError('No D to S route')
    summary['motion']=nav.follow(route,speed=.4);summary['docking']=nav.move_to([2.3,1.12],speed=.25,check_map=True)
    summary['trajectory']=nav.trajectory;summary['success']=True
    rt.sync_base();rt.calibrate_wrist();rt.save_views(out,'S_arrival')
except Exception as exc:summary.update(error=str(exc),traceback=traceback.format_exc())
finally:
    if nav:nav.stop()
    (out/'result.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),'utf8')
    print('FIVE_TASK_PREFLIGHT',out,summary['success'],summary.get('error',''),flush=True)
    app.close()
