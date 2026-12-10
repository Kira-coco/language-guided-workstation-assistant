"""Zero-model full-room native-base engineering speed trial."""
import argparse,ctypes,json,math,os,shutil,sys,time,traceback,hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parent
p=argparse.ArgumentParser();p.add_argument('--out',type=Path,required=True);p.add_argument('--mode',choices=['empty','cup','plate'],required=True);p.add_argument('--layout',choices=['L01','L02'],default='L02');p.add_argument('--speed',type=float,required=True);p.add_argument('--acceleration',type=float,required=True);p.add_argument('--profile',choices=['segmented','continuous'],default='continuous');p.add_argument('--reverse',action='store_true');p.add_argument('--cup-grasp-z',type=float,default=.82);p.add_argument('--process-deadline',type=float,required=True);a=p.parse_args()
from process_deadline import require_owned_job
require_owned_job(allow_intermediate_parent=True)
out=a.out.resolve();out.mkdir(parents=True,exist_ok=False);deadline=a.process_deadline-3
summary={'mode':a.mode,'layout':a.layout,'requested_speed_m_s':a.speed,'requested_acceleration_m_s2':a.acceleration,'profile':a.profile,'model_calls':0,'formal_attempt':False,'success':False,'status':'initializing','scope':'full-room base engineering; prepared truth-directed grip for payload modes; not model task or released D delivery','hardware_scope':'Ridgeback declared hardware maximum 1.1m/s; higher requests are ideal planar-joint simulation extension','reverse':a.reverse}
for n in ['base_speed_trials.py','base_speed_navigation.py','planar_navigation.py','scene_runtime.py','isaac_scene_bridge.py','mobile_object_evaluator.py','banana_plate_geometry.py','contact_diagnostics.py']:
 data=(ROOT/n).read_bytes();target=out/'source_snapshot'/n;target.parent.mkdir(exist_ok=True);target.write_bytes(data);summary.setdefault('source_hashes',{})[n]=hashlib.sha256(data).hexdigest()
def resource():
 import psutil
 class Perf(ctypes.Structure):
  _fields_=[('cb',ctypes.c_ulong)]+[(n,ctypes.c_size_t) for n in ['CommitTotal','CommitLimit','CommitPeak','PhysicalTotal','PhysicalAvailable','SystemCache','KernelTotal','KernelPaged','KernelNonpaged','PageSize']]+[(n,ctypes.c_ulong) for n in ['HandleCount','ProcessCount','ThreadCount']]
 perf=Perf();perf.cb=ctypes.sizeof(perf)
 api=ctypes.WinDLL('psapi',use_last_error=True);api.GetPerformanceInfo.argtypes=[ctypes.POINTER(Perf),ctypes.c_ulong];api.GetPerformanceInfo.restype=ctypes.c_int
 if not api.GetPerformanceInfo(ctypes.byref(perf),perf.cb):raise ctypes.WinError(ctypes.get_last_error())
 return {'unix':time.time(),'disk_free_bytes':{x:shutil.disk_usage(x+':\\').free for x in ['C','D']},'physical_available_bytes':psutil.virtual_memory().available,'pagefile':psutil.swap_memory()._asdict(),'commit_total_bytes':perf.CommitTotal*perf.PageSize,'commit_limit_bytes':perf.CommitLimit*perf.PageSize,'commit_headroom_bytes':(perf.CommitLimit-perf.CommitTotal)*perf.PageSize}
summary['resources_before']=resource();started=time.monotonic();app=rt=bridge=nav=writer=monitor=evaluator=None;states=[];resource_rows=[]
sys.path[:0]=[str(ROOT/'pydeps'),str(ROOT/'show_harness_runtime')]
try:
 from isaacsim import SimulationApp
 app=SimulationApp({'headless':True,'renderer':'RayTracedLighting','width':960,'height':540})
 import numpy as np,cv2
 from scipy.spatial.transform import Rotation
 from scene_runtime import SceneRuntime
 from timestamped_camera import TimestampedCamera
 from isaac_scene_bridge import IsaacSceneBridge
 from mobile_object_evaluator import MobileObjectEvaluator
 from contact_diagnostics import PlateBaseContactMonitor
 from base_speed_navigation import HumanPaceNavigator
 from banana_plate_geometry import BananaCollisionGeometry
 loaded=a.mode!='empty';dock=(2.3,1.12) if loaded or a.reverse else (-1.8,1.0)
 scene='L01_with_cameras.usda' if a.layout=='L01' else 'scene_with_cameras.usda'
 rt=SceneRuntime(app,ROOT.parent/'工位语音取物场景_IsaacSim51'/scene,dock=dock,plated_initial=a.mode=='plate',contact_reports=a.mode=='plate',filter_fixed_mount_overlap=True,preplated_centered=True,preplated_x_offset_m=-.080)
 rt.deadline=deadline;bp,_=rt.base.get_world_pose()
 home=rt.move_world([float(bp[0]),float(bp[1])+.3,.95],np.array([0.,0.,1.,0.]));summary['home']=home
 if not home.get('ik') or home.get('error_m',1)>.008:raise RuntimeError('Initial folded arm unreachable')
 rt.calibrate_wrist()
 overview=TimestampedCamera(prim_path='/World/Cameras/Overview',name='base_speed_overview',resolution=(960,540),frame_clock=rt.frame_clock);overview.initialize()
 for _ in range(6):rt.world.step(render=True)
 writer=cv2.VideoWriter(str(out/'simulation_raw.mp4'),cv2.VideoWriter_fourcc(*'mp4v'),10,(960,540))
 if not writer.isOpened():raise RuntimeError('Engineering video writer failed')
 def frame():
  rgba=overview.get_rgba()
  if rgba is not None and len(rgba):writer.write(np.asarray(rgba,dtype=np.uint8)[:,:,:3][:,:,::-1].copy())
 bridge=IsaacSceneBridge(rt.world,rt.robot,rt.solver,rt.front,rt.wrist,deadline);bridge.cartesian_time_profile='quintic';bridge.cartesian_speed_limit_m_s=.04 if a.mode=='plate' else .32;bridge.cartesian_angular_speed_limit_rad_s=.1
 summary['preparation_arm_speed_m_s']=bridge.cartesian_speed_limit_m_s
 class OverviewWriter:
  def write(self,_):frame()
 bridge.video_writer=OverviewWriter()
 if a.mode=='plate':monitor=PlateBaseContactMonitor(rt.stage,lambda:bridge.physics_steps+1)
 if loaded:
  evaluator=MobileObjectEvaluator(rt,bridge,'PlateBlue' if a.mode=='plate' else 'MugBlue',assembly_delivery=a.mode=='plate',preplated_initial=a.mode=='plate',exact_collision_relation=a.mode=='plate',contact_monitor=monitor)
  for _ in range(6):bridge._tick()
  bridge.evaluation_hook=evaluator.sample;evaluator.sample()
  if a.mode=='plate' and not evaluator.initial_relation_valid:raise RuntimeError('Prepared plate geometry/contact not verified')
  geometry=BananaCollisionGeometry(rt.stage,*evaluator.banana.prim.get_world_pose()) if a.mode=='plate' else None
 def record():
  row={'tick':bridge.physics_steps,'base_xy':rt.base.get_world_pose()[0][:2].tolist()}
  if loaded:
   rs=bridge.get_robot_state();tcp_live,_=bridge._ee_world();row['tcp_world_m']=np.asarray(tcp_live).tolist();row['gripper_width_m']=float(rs.gripper_width)
   # Preserve the original 8cm discontinuity guard, but observe it every real
   # physics tick so legitimate human-speed travel is not treated as teleport.
   if bridge.physics_steps%6:
    state=bridge.get_robot_state();tcp,_=bridge._ee_world();observed=bridge.completed_id>0
    evaluator.object.read(bridge.physics_steps,np.asarray(tcp),state.gripper_width,observed)
    if evaluator.banana:evaluator.banana.read(bridge.physics_steps,np.asarray(tcp),state.gripper_width,False)
   for key,body in [('object',evaluator.object),('banana',evaluator.banana)]:
    if body:
     pos,q=body.prim.get_world_pose();row[key]={'origin':pos.tolist(),'quaternion_wxyz':q.tolist()}
   if geometry:
    projection=geometry.evaluate((row['banana']['origin'],row['banana']['quaternion_wxyz']),(row['object']['origin'],row['object']['quaternion_wxyz']))
    row['radius_m']=projection['max_radial_m']
  states.append(row)
  if bridge.physics_steps%60==0:
   rr=resource();resource_rows.append(rr)
   if rr['disk_free_bytes']['C']<256*1024**2 or rr['disk_free_bytes']['D']<512*1024**2:raise RuntimeError('Disk headroom low; stopped before recording failure')
 original_tick=bridge._tick
 def tick(*args,**kwargs):original_tick(*args,**kwargs);record()
 bridge._tick=tick
 def pose(xyz):
  bp,br=bridge._base_pose();pose7=bridge.get_robot_state().ee_pose.copy();pose7[:3]=br.inv().apply(np.asarray(xyz)-bp)
  f=bridge.execute_pose(bridge.completed_id+1,pose7);summary.setdefault('grip_steps',[]).append({'kind':'pose','target':xyz,'status':f.status,'detail':f.detail})
  if f.status!='completed':raise RuntimeError('Prepared grasp motion failed: '+f.detail)
 def grip(close):
  f=bridge.execute_gripper(bridge.completed_id+1,close);summary.setdefault('grip_steps',[]).append({'kind':'close' if close else 'open','status':f.status,'detail':f.detail,'width_m':f.state.gripper_width})
  if f.status!='completed':raise RuntimeError('Prepared gripper did not settle: '+f.detail)
 if loaded:
  grip(False)
  if a.mode=='plate':
   pose([2.15,1.482,.86]);pose([2.15,1.482,.778]);grip(True);pose([2.15,1.482,.86])
  else:
   cp=evaluator.object.prim.get_world_pose()[0];x,y=float(cp[0]),float(cp[1]);summary['truth_grasp_position']=[x,y,a.cup_grasp_z]
   pose([x,y,.93]);pose([x,y,a.cup_grasp_z]);grip(True);pose([x,y,.94])
  for _ in range(126):bridge._tick()
  if not evaluator.object.verified_lift:raise RuntimeError('Payload not physically held/lifted; base speed was not tested')
  pose([float(bp[0]),float(bp[1])+.3,.98])
  for _ in range(18):bridge._tick()
  summary['pre_navigation_physics']=evaluator.result()
  if a.mode=='plate' and not (summary['pre_navigation_physics']['banana_inside_during_plate_transport'] is True and summary['pre_navigation_physics']['relation_observations_valid'] is True):raise RuntimeError('Prepared load relation failed before base navigation; speed not tested')
 nav=HumanPaceNavigator(rt,deadline=deadline,frame_sink=frame,time_profile='quintic',target_acceleration_limit=a.acceleration)
 def hook():
  bridge.physics_steps+=1
  if evaluator and bridge.physics_steps%6==0:
   row=evaluator.sample()
   record()
   if not evaluator.object.holding:raise RuntimeError('Payload holding lost during navigation')
   if a.mode=='plate' and not row['banana_inside_supported']:raise RuntimeError('Banana no longer supported inside plate')
   if a.mode=='cup' and not row['upright_within_10_degrees']:raise RuntimeError('Cup tilt exceeded original 10-degree limit')
  else:record()
 nav.physics_hook=hook
 summary['map']=nav.build_map(['PlateBlue','Banana'] if a.mode=='plate' else (['MugBlue'] if a.mode=='cup' else []))
 start_tick=nav.ticks;summary['navigation_metric_start_tick']=start_tick;nav_start=time.monotonic();summary['navigation_initial_xy']=nav.xy().tolist()
 if loaded or a.reverse:
  summary['egress']=nav.move_to([2.3,.80],speed=.4,check_map=True)
  goal=None
  for candidate in [[-1.8,1.0],[-1.8,.9],[-1.8,.8]]:
   if nav.point_free(candidate):
    rr=nav.plan(candidate)
    if rr is not None:goal=candidate;route=rr;break
  if goal is None:raise RuntimeError('No verified free destination dock')
 else:
  goal=[2.3,.8];route=nav.plan(goal)
  if route is None:raise RuntimeError('No source route')
 summary['route']=route;summary['selected_goal']=goal
 if a.profile=='continuous':summary['route_execution']=nav.follow_continuous(route,speed=a.speed,acceleration=a.acceleration)
 else:summary['route_execution']=nav.follow(route,speed=a.speed)
 if not loaded and not a.reverse:summary['final_docking']=nav.move_to([2.3,1.12],speed=.25,check_map=True)
 summary['navigation_wall_s']=time.monotonic()-nav_start;summary['navigation_sim_s']=(nav.ticks-start_tick)/60
 summary['navigation_final_xy']=nav.xy().tolist();summary['navigation_completed']=True
 settle_started=bridge.physics_steps
 for _ in range(360 if loaded else 126):
  bridge._tick()
  if loaded and bridge.physics_steps%6==0 and bridge.physics_steps-settle_started>=120:
   rr=evaluator.samples;end=rr[-1]['tick'];tt=[x for x in rr if x['tick']>=end-120]
   good=len(tt)>1 and end-tt[0]['tick']>=120
   for name in ['object']+(['banana'] if a.mode=='plate' else []):
    xyz=np.asarray([x[name]['origin'] for x in tt]);qq=np.asarray([x[name]['quaternion_wxyz'] for x in tt]);qq/=np.linalg.norm(qq,axis=1)[:,None]
    good=good and np.linalg.norm(xyz-xyz[-1],axis=1).max()<=.005 and (2*np.arccos(np.clip(np.abs(qq@qq[-1]),0,1))).max()<=.05
   if good:break
 summary['final_stability_wait_sim_s']=(bridge.physics_steps-settle_started)/60
 summary['route_dock_and_stability_sim_s']=summary['navigation_sim_s']+summary['final_stability_wait_sim_s']
 payload_ok=True
 if loaded:
  ev=evaluator.result();summary['physics_evaluation']=ev
  rows=evaluator.samples;end=rows[-1]['tick'];tail=[x for x in rows if x['tick']>=end-120]
  stable=len(tail)>1 and end-tail[0]['tick']>=120
  metrics={}
  for name in ['object']+(['banana'] if a.mode=='plate' else []):
   xyz=np.asarray([x[name]['origin'] for x in tail]);qs=np.asarray([x[name]['quaternion_wxyz'] for x in tail]);qs/=np.linalg.norm(qs,axis=1)[:,None]
   metrics[name]={'position_change_m':float(np.linalg.norm(xyz-xyz[-1],axis=1).max()),'orientation_change_rad':float((2*np.arccos(np.clip(np.abs(qs@qs[-1]),0,1))).max())}
  stable=stable and all(m['position_change_m']<=.005 and m['orientation_change_rad']<=.05 for m in metrics.values())
  summary['final_2s_stability']=metrics;summary['final_2s_stable']=stable
  summary['final_stability_window_ticks']=[tail[0]['tick'],tail[-1]['tick']] if tail else None
  payload_ok=ev['verified_held_lift'] and evaluator.object.holding and stable and not evaluator.object.discontinuous
  if a.mode=='plate':payload_ok=payload_ok and ev['banana_inside_during_plate_transport'] is True and ev['relation_observations_valid'] is True
  if a.mode=='plate':
   held=[x for x in states if x.get('object',{}).get('origin',[0,0,0])[2]-evaluator.object.initial[2]>.04]
   summary['held_every_tick_max_radius_m']=max((x['radius_m'] for x in held),default=None)
   mon=monitor.snapshot();ticks=[x['step'] for x in mon.get('steps',[])]
   complete=(not mon.get('overflow',True) and not mon.get('errors') and len(ticks)==bridge.physics_steps and ticks==list(range(1,bridge.physics_steps+1)))
   summary['dedicated_contact_complete']=complete
   payload_ok=payload_ok and bool(held) and summary['held_every_tick_max_radius_m']<=.106 and complete
 summary.update(success=bool(payload_ok),status='passed' if payload_ok else 'failed_payload_validation')
except Exception as exc:
 summary.update(status='timeout' if isinstance(exc,TimeoutError) else 'failed',error=str(exc),traceback=traceback.format_exc());print(summary['traceback'],flush=True)
finally:
 if nav:
  summary['navigation_trajectory']=nav.trajectory
  if len(nav.trajectory)>2:
   import numpy as np
   measured_rows=[x for x in nav.trajectory if x['tick']>=summary.get('navigation_metric_start_tick',0)]
   xy=np.asarray([x['xy'] for x in measured_rows]);v=np.diff(xy,axis=0)*60;acc=np.diff(v,axis=0)*60
   summary['measured_base']={'peak_speed_m_s':float(np.linalg.norm(v,axis=1).max()),'raw_peak_acceleration_m_s2':float(np.linalg.norm(acc,axis=1).max()),'path_m':float(np.linalg.norm(np.diff(xy,axis=0),axis=1).sum()),'sample_dt_s':1/60,'average_speed_m_s':float(np.linalg.norm(np.diff(xy,axis=0),axis=1).sum()/(len(v)/60))}
  try:nav.stop()
  except Exception as ex:summary['nav_stop_error']=repr(ex)
 if monitor:
  mon=monitor.snapshot();(out/'plate_base_contact_monitor.json').write_text(json.dumps(mon,ensure_ascii=False),'utf8');summary['contact_monitor_quality']={k:v for k,v in mon.items() if k!='steps'};monitor.close()
 if evaluator:
  (out/'physics_samples.json').write_text(json.dumps(evaluator.samples,ensure_ascii=False),'utf8')
 if states:(out/'state_every_tick.json').write_text(json.dumps(states,ensure_ascii=False),'utf8')
 if resource_rows:(out/'resource_samples.json').write_text(json.dumps(resource_rows),'utf8')
 if writer:writer.release()
 summary['wall_s_including_init']=time.monotonic()-started;summary['resources_after']=resource()
 (out/'result.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),'utf8')
 print('BASE_SPEED_RESULT',str(out),summary['status'],flush=True)
 if app:app.close()
