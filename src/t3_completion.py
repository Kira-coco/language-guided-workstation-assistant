"""Actual T3: separated banana -> real assembly -> room carry -> released D delivery.

Hybrid mode uses local Codex to select semantic skills from live images; skill
geometry uses explicitly privileged native rigid-body readback, not VLM pixels.
"""
import argparse,json,time,sys,traceback,shutil,hashlib,subprocess,os
from pathlib import Path
ROOT=Path(__file__).resolve().parent
p=argparse.ArgumentParser();p.add_argument('--out',type=Path,required=True);p.add_argument('--model',action='store_true');p.add_argument('--process-deadline',type=float,required=True);a=p.parse_args()
from process_deadline import require_owned_job
require_owned_job(allow_intermediate_parent=True,maximum_remaining_s=3600)
out=a.out.resolve();out.mkdir(parents=True,exist_ok=False);deadline=a.process_deadline-5
sys.path[:0]=[str(ROOT/'pydeps'),str(ROOT/'show_harness_runtime')]
summary={'project_task_id':'T3','success':False,'status':'initializing','prepared_fixture':False,'model':'gpt-6-astra' if a.model else None,'reasoning_effort':'medium' if a.model else None,'control_method':'local Codex semantic skill selection + calibrated native geometric controllers' if a.model else 'zero-model physical-chain engineering calibration','privileged_geometry':True,'original_show_harness_reproduction':False,'phase_events':[],'phase_snapshots':{},'empty_speed_limit_m_s':2.,'empty_acceleration_m_s2':3.,'loaded_speed_limit_m_s':.5,'loaded_acceleration_m_s2':.3}
for name in ['t3_completion.py','base_speed_navigation.py','planar_navigation.py','scene_runtime.py','isaac_scene_bridge.py','mobile_object_evaluator.py','banana_plate_geometry.py','contact_diagnostics.py','persistent_vlm_client.py','native_codex_session.py','five_task_dialogue.py','run_five_task_asr.py','process_deadline.py']:
 b=(ROOT/name).read_bytes();target=out/'source_snapshot'/name;target.parent.mkdir(exist_ok=True);target.write_bytes(b);summary.setdefault('source_hashes',{})[name]=hashlib.sha256(b).hexdigest()
def resource():
 import psutil
 return {'unix':time.time(),'disk_free_bytes':{x:shutil.disk_usage(x+':\\').free for x in ['C','D']},'available_ram_bytes':psutil.virtual_memory().available}
summary['resources_before']=resource();started=time.monotonic();app=rt=bridge=writer=monitor=evaluator=client=nav=None;states=[];navigations=[];resource_rows=[];active_phase='initializing'
try:
 from isaacsim import SimulationApp
 app=SimulationApp({'headless':True,'renderer':'RayTracedLighting','width':1280,'height':540})
 import numpy as np,cv2
 from pxr import UsdGeom
 from scipy.spatial.transform import Rotation
 from scene_runtime import SceneRuntime
 from timestamped_camera import TimestampedCamera
 from isaac_scene_bridge import IsaacSceneBridge
 from mobile_object_evaluator import MobileObjectEvaluator
 from contact_diagnostics import PlateBaseContactMonitor
 from banana_plate_geometry import BananaCollisionGeometry
 from base_speed_navigation import HumanPaceNavigator
 from adapters.audit import AuditLog
 from persistent_vlm_client import PersistentCodexVLMClient
 rt=SceneRuntime(app,ROOT.parent/'工位语音取物场景_IsaacSim51'/'scene_with_cameras.usda',dock=(2.45,1.12),plated_initial=False,contact_reports=True,filter_fixed_mount_overlap=True)
 rt.deadline=deadline
 home=rt.move_world([2.45,1.42,.98],np.array([0.,0.,1.,0.]));summary['home']=home
 rt.adaptations.append({'component':'source-side initial docking','base_xy_m':[2.45,1.12],'reason':'15cm lateral docking correction keeps far-right banana away from arm workspace limit; no prop relocation'})
 if not home.get('ik'):raise RuntimeError('Folded initial arm unreachable')
 rt.calibrate_wrist()
 overview=TimestampedCamera(prim_path='/World/Cameras/Overview',name='t3_overview',resolution=(640,540),frame_clock=rt.frame_clock);overview.initialize()
 for _ in range(6):rt.world.step(render=True)
 writer=cv2.VideoWriter(str(out/'simulation_raw.mp4'),cv2.VideoWriter_fourcc(*'mp4v'),10,(1280,540))
 if not writer.isOpened():raise RuntimeError('Cannot record native frames')
 bridge=IsaacSceneBridge(rt.world,rt.robot,rt.solver,rt.front,rt.wrist,deadline);bridge.cartesian_time_profile='quintic';bridge.cartesian_speed_limit_m_s=.12;bridge.cartesian_angular_speed_limit_rad_s=.1
 def frame(_=None):
  left=overview.get_rgba();right=rt.front.get_rgba()
  if left is None or right is None or not len(left) or not len(right):return
  l=cv2.resize(np.asarray(left,dtype=np.uint8)[:,:,:3][:,:,::-1],(640,540));r=cv2.resize(np.asarray(right,dtype=np.uint8)[:,:,:3][:,:,::-1],(640,540));f=np.hstack([l,r]);cv2.putText(f,active_phase,(12,28),cv2.FONT_HERSHEY_SIMPLEX,.6,(20,20,20),2);writer.write(f)
 class Writer:
  def write(self,_):frame()
 bridge.video_writer=Writer();monitor=PlateBaseContactMonitor(rt.stage,lambda:bridge.physics_steps+1)
 evaluator=MobileObjectEvaluator(rt,bridge,'PlateBlue',assembly_delivery=True,preplated_initial=False,exact_collision_relation=True,contact_monitor=monitor)
 geometry=BananaCollisionGeometry(rt.stage,*evaluator.banana.prim.get_world_pose())
 for _ in range(6):bridge._tick()
 bridge.evaluation_hook=evaluator.sample;evaluator.sample()
 original_tick=bridge._tick
 def record():
  tcp,_=bridge._ee_world();rs=bridge.get_robot_state()
  if bridge.physics_steps%6:
   evaluator.object.read(bridge.physics_steps,np.asarray(tcp),rs.gripper_width,bridge.completed_id>0);evaluator.banana.read(bridge.physics_steps,np.asarray(tcp),rs.gripper_width,bridge.completed_id>0)
  op,oq=evaluator.object.prim.get_world_pose();bp,bq=evaluator.banana.prim.get_world_pose();proj=geometry.evaluate((bp,bq),(op,oq))
  states.append({'tick':bridge.physics_steps,'phase':active_phase,'base_xy':rt.base.get_world_pose()[0][:2].tolist(),'tcp':np.asarray(tcp).tolist(),'width':float(rs.gripper_width),'object':{'origin':op.tolist(),'quaternion_wxyz':oq.tolist()},'banana':{'origin':bp.tolist(),'quaternion_wxyz':bq.tolist()},'radius_m':proj['max_radial_m']})
  if bridge.physics_steps%60==0:
   rr=resource();resource_rows.append(rr)
   if rr['disk_free_bytes']['C']<256*1024**2 or rr['disk_free_bytes']['D']<512*1024**2:raise RuntimeError('Disk headroom too low')
 def tick(*ar,**kw):original_tick(*ar,**kw);record()
 bridge._tick=tick
 def wait(seconds):
  for _ in range(int(seconds*60)):bridge._tick(render=bridge.physics_steps%6==0)
 def phase(name):
  global active_phase
  active_phase=name;event={'phase':name,'tick':bridge.physics_steps,'wall_s':time.monotonic()-started};summary['phase_events'].append(event);print('T3_PHASE',name,event['tick'],round(event['wall_s'],2),flush=True)
  rt.calibrate_wrist()
  for _ in range(6):bridge._tick(render=True)
  paths={}
  for label,cam in [('overview',overview),('front',rt.front),('wrist',rt.wrist)]:
   rgba=cam.get_rgba()
   if rgba is not None and len(rgba):
    path=out/(name+'_'+label+'.png');cv2.imwrite(str(path),np.asarray(rgba,dtype=np.uint8)[:,:,:3][:,:,::-1]);paths[label]=str(path)
  summary['phase_snapshots'][name]=paths
  (out/'progress.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),'utf8')
 def pose(xyz):
  bp,br=bridge._base_pose();v=bridge.get_robot_state().ee_pose.copy();v[:3]=br.inv().apply(np.asarray(xyz)-bp);f=bridge.execute_pose(bridge.completed_id+1,v)
  summary.setdefault('motion_steps',[]).append({'phase':active_phase,'kind':'pose','target':list(xyz),'status':f.status,'detail':f.detail})
  if f.status!='completed':raise RuntimeError('Pose failed '+str(xyz)+': '+f.detail)
 def grip(close):
  f=bridge.execute_gripper(bridge.completed_id+1,close);summary.setdefault('motion_steps',[]).append({'phase':active_phase,'kind':'close' if close else 'open','status':f.status,'detail':f.detail,'width_m':float(f.state.gripper_width)})
  if f.status!='completed':
   last=bridge.last_gripper_samples[-1] if bridge.last_gripper_samples else {}
   # This round permits a recorded contact-jitter ACK refinement. It never
   # establishes holding: actual lifted rigid-body following remains required.
   refined=close and last.get('window_sim_s',0)>=.3 and last.get('joint_window_range_m',1)<.0002 and last.get('finger_window_range_m',1)<.0002 and last.get('joint_max_step_speed_m_s',1)<.005 and last.get('finger_max_step_speed_m_s',1)<.005
   if not refined:raise RuntimeError('Gripper ACK failed: '+f.detail)
   summary.setdefault('ack_refinements',[]).append({'phase':active_phase,'reason':'small contact jitter with unchanged 0.2mm displacement and 0.3s window; real subsequent lift is checked separately','old_step_speed_limit_m_s':.002,'new_step_speed_limit_m_s':.005,'actual_last_sample':last})
 def select_skill(expected):
  if not a.model:return
  if expected in ['lift_plate','carry_to_workstation','place_plate']:
   if expected not in summary.get('model_selected_plan',[]):raise RuntimeError('Skill absent from actual model-selected plan')
   return
  global client
  if client is None:
   exe=next(x for x in subprocess.check_output(['where.exe','codex'],text=True).splitlines() if x.endswith('.exe'));client=PersistentCodexVLMClient(AuditLog(out/'model_control'),exe,deadline)
  import base64
  image_path=summary['phase_snapshots'][active_phase]['front'];encoded=base64.b64encode(Path(image_path).read_bytes()).decode()
  state=evaluator.result();text='You control an HRI mobile manipulator. User: put the banana in the blue plate and bring the loaded plate to the workstation, release and withdraw. Current phase='+active_phase+'. Current actual physical evidence='+json.dumps({k:state[k] for k in ['assembly_verified','verified_held_lift','holding','banana_inside_during_plate_transport','stable_released_in_original_D_for_two_sim_seconds','success']})+'. Available calibrated physical skills: assemble_banana, lift_plate, carry_to_workstation, place_plate, report_completion. Skill controllers use explicitly privileged simulator geometric readback. Choose ONLY the single next skill name based on task, image and evidence. Do not claim success before physical success is true.'
  text+=' Actual recognized Mandarin command: '+summary.get('actual_asr_text','not used in engineering calibration')
  if expected=='assemble_banana':text+=' For this initial planning call, override the single-skill output: return ONLY a JSON array of the ordered skill names needed to complete the whole physical task, excluding report_completion. Physical gates will check each selected skill before the next is permitted.'
  answer=client._post_chat({'messages':[{'role':'user','content':[{'type':'text','text':text},{'type':'image_url','image_url':{'url':'data:image/png;base64,'+encoded}}]}]})['choices'][0]['message']['content'].strip().strip('`').strip()
  summary.setdefault('model_skill_decisions',[]).append({'phase':active_phase,'expected':expected,'actual':answer,'tick':bridge.physics_steps})
  if expected=='assemble_banana':
   plan=json.loads(answer)
   if plan!=['assemble_banana','lift_plate','carry_to_workstation','place_plate']:raise RuntimeError('Model did not choose valid complete physical plan: '+answer)
   summary['model_selected_plan']=plan
  elif answer!=expected:raise RuntimeError('Model did not choose valid next skill: '+answer)
 def nav_to_D():
  global nav
  nav=HumanPaceNavigator(rt,deadline=deadline,frame_sink=frame,time_profile='quintic',target_acceleration_limit=.3)
  def hook():
   bridge.physics_steps+=1
   if bridge.physics_steps%6==0:
    row=evaluator.sample()
    if not row['banana_inside_supported'] or not evaluator.object.holding:raise RuntimeError('Load relation lost during full-room transport')
   record()
  nav.physics_hook=hook;nav.build_map(['PlateBlue','Banana']);start=nav.ticks
  egress=nav.move_to([2.3,.80],speed=.4,check_map=True)
  goal=None
  for candidate in [[-1.8,1.0],[-1.8,.9],[-1.8,.8]]:
   if nav.point_free(candidate):
    route=nav.plan(candidate)
    if route is not None:goal=candidate;break
  if goal is None:raise RuntimeError('No safe workstation route')
  result=nav.follow_continuous(route,speed=.5,acceleration=.3);navigations.append({'stage':'loaded_S_to_D','route':route,'goal':goal,'egress':egress,'execution':result,'trajectory':nav.trajectory,'sim_s':(nav.ticks-start)/60});nav.stop();rt.sync_base();rt.point_front_at_table((-1.35,1.36));rt.calibrate_wrist()
 phase('initial_separated');initial=evaluator.result();summary['initial_physics']=initial;summary['adaptations']=rt.adaptations
 if initial['last_state']['banana_inside_supported']:raise RuntimeError('Banana was not initially separated')
 if a.model:
  from five_task_dialogue import speech_turn
  summary['actual_asr_text']=speech_turn('C09_01',out/'speech',deadline)
  summary['speech_input_type']='existing synthetic Mandarin WAV played to real local faster-whisper-small CPU ASR; not live microphone'
 # Precheck inverse kinematics only; no object or robot teleporting.
 prechecks=[]
 for xyz in [[2.65,1.60,.77],[2.15,1.482,.778],[-1.35,1.247,.778],[-1.35,1.247,.90]]:
  # Destination IK is checked after navigation, with its actual base pose.
  if xyz[0]<0:continue
  _,ok=rt.solver.compute_inverse_kinematics(np.asarray(xyz),np.array([0.,0.,1.,0.]),position_tolerance=.005,orientation_tolerance=.1);prechecks.append({'target':xyz,'ik':bool(ok)})
 summary['initial_ik_prechecks']=prechecks
 select_skill('assemble_banana');phase('banana_grasp')
 grip(False)
 cache=UsdGeom.BBoxCache(0,[UsdGeom.Tokens.default_,UsdGeom.Tokens.render]);bounds=cache.ComputeWorldBound(rt.stage.GetPrimAtPath('/World/Props/Banana')).ComputeAlignedRange();center=(np.asarray(bounds.GetMin())+np.asarray(bounds.GetMax()))/2
 pose([float(center[0]),float(center[1]),.90]);pose([float(center[0]),float(center[1]),float(center[2]-.006)]);grip(True)
 bridge.cartesian_speed_limit_m_s=.06;pose([float(center[0]),float(center[1]),.93]);wait(.6)
 if not evaluator.banana.verified_lift:raise RuntimeError('Banana real grasp/lift not verified')
 phase('banana_place')
 pp,pq=evaluator.object.prim.get_world_pose();bp,bq=evaluator.banana.prim.get_world_pose();tcp,_=bridge._ee_world();offset=np.asarray(bp)-np.asarray(tcp)
 # Target origin offsets use observed banana orientation and exact collision spheres.
 desired=np.asarray(pp)+np.array([-.075,0.,.0205]);target=desired-offset;summary['banana_placement_calibration']={'observed_origin_tcp_offset_m':offset.tolist(),'desired_banana_origin_m':desired.tolist(),'tcp_target_m':target.tolist(),'reason':'center the exact 15-sphere footprint using observed grasp offset; no prop pose setter'}
 pose([float(target[0]),float(target[1]),.93]);bridge.cartesian_speed_limit_m_s=.04;pose(target.tolist());grip(False);pose([float(target[0]),float(target[1]),.92]);wait(2.2)
 phase('assembly_verified');summary['post_assembly_physics']=evaluator.result()
 if not evaluator.assembly_verified:raise RuntimeError('Released banana did not satisfy full inside/contact/stability/withdrawal assembly criteria')
 select_skill('lift_plate');phase('plate_grasp')
 pp,_=evaluator.object.prim.get_world_pose();rim=[float(pp[0]),float(pp[1]-.113),.778]
 pose([rim[0],rim[1],.86]);pose(rim);grip(True);pose([rim[0],rim[1],.86]);wait(.6)
 if not evaluator.object.verified_lift:raise RuntimeError('Loaded plate real grasp/lift not verified')
 bp,_=rt.base.get_world_pose();pose([float(bp[0]),float(bp[1])+.3,.98]);wait(.3)
 phase('loaded_ready');summary['pre_transport_physics']=evaluator.result()
 if evaluator.result()['banana_inside_during_plate_transport'] is not True:raise RuntimeError('Loaded relation failed before full route')
 select_skill('carry_to_workstation');phase('loaded_room_transport');nav_to_D();phase('workstation_docked')
 select_skill('place_plate');phase('plate_release')
 pp,_=evaluator.object.prim.get_world_pose();tcp,_=bridge._ee_world();offset=np.asarray(pp)-np.asarray(tcp)
 desired=np.array([-1.35,1.36,.756]);target=desired-offset;summary['plate_delivery_calibration']={'observed_origin_tcp_offset_m':offset.tolist(),'desired_plate_origin_m':desired.tolist(),'tcp_target_m':target.tolist()}
 pose([float(target[0]),float(target[1]),.90]);pose(target.tolist());grip(False);pose([float(target[0]),float(target[1]),.90]);wait(2.3)
 phase('final_delivery');summary['physics_evaluation']=evaluator.result();summary['success']=bool(summary['physics_evaluation']['success']);summary['status']='passed' if summary['success'] else 'failed_final_physics'
 if summary['success']:select_skill('report_completion')
except Exception as exc:
 summary.update(success=False,status='failed',error=str(exc),traceback=traceback.format_exc());print(summary['traceback'],flush=True)
finally:
 if nav:
  try:nav.stop()
  except Exception:pass
 if evaluator:
  summary['physics_evaluation']=evaluator.result();(out/'physics_samples.json').write_text(json.dumps(evaluator.samples,ensure_ascii=False),'utf8')
 if monitor:
  mon=monitor.snapshot();(out/'plate_base_contact_monitor.json').write_text(json.dumps(mon,ensure_ascii=False),'utf8');summary['contact_monitor_quality']={k:v for k,v in mon.items() if k!='steps'}
  ticks=[x['step'] for x in mon.get('steps',[])];summary['contact_complete']=not mon.get('overflow',True) and not mon.get('errors') and ticks==list(range(1,bridge.physics_steps+1))
  if not summary['contact_complete']:summary.update(success=False,status='failed_contact_coverage')
  monitor.close()
 if evaluator and states:
  held=[x for x in states if x['phase'] in ['plate_grasp','loaded_ready','loaded_room_transport','workstation_docked','plate_release'] and x['object']['origin'][2]-evaluator.object.initial[2]>.04]
  summary['loaded_every_tick_max_radius_m']=max((x['radius_m'] for x in held),default=None)
  transport=[x for x in held if x['phase'] in ['loaded_ready','loaded_room_transport','workstation_docked']]
  summary['transport_every_tick_max_radius_m']=max((x['radius_m'] for x in transport),default=None)
  summary['containment_scope']={'full_room_transport_radius_limit_m':.106,'grasp_and_lowering_external_envelope_m':.120,'diagnostic_inner_working_radius_m':.106,'reason':'contact-supported plate grasp can transiently cross the inner working circle; actual external plate envelope remains enforced; no dropped load is accepted'}
  if held and (summary['loaded_every_tick_max_radius_m']>.120 or (transport and summary['transport_every_tick_max_radius_m']>.106)):summary.update(success=False,status='failed_instantaneous_plate_containment')
 if client:summary['model_calls']=client.calls;client.close()
 else:summary['model_calls']=0
 if states:(out/'state_every_tick.json').write_text(json.dumps(states,ensure_ascii=False),'utf8')
 if navigations:(out/'navigation.json').write_text(json.dumps(navigations,ensure_ascii=False),'utf8')
 if resource_rows:(out/'resource_samples.json').write_text(json.dumps(resource_rows),'utf8')
 if writer:writer.release()
 summary['wall_s_including_init']=time.monotonic()-started;summary['resources_after']=resource();(out/'result.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),'utf8');print('T3_COMPLETION_RESULT',str(out),summary['status'],flush=True)
 if app:app.close()
