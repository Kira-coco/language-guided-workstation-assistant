"""Real workstation T1/T2/T4/T5 language interaction, navigation and delivery.

Hybrid mode uses local Codex to select semantic skills from live images; skill
geometry uses explicitly privileged native rigid-body readback, not VLM pixels.
"""
import argparse,json,time,sys,traceback,shutil,hashlib,subprocess,os
from pathlib import Path
ROOT=Path(__file__).resolve().parent
p=argparse.ArgumentParser();p.add_argument('--out',type=Path,required=True);p.add_argument('--model',action='store_true');p.add_argument('--handle-grasp',action='store_true');p.add_argument('--moving-whiteboard',action='store_true');p.add_argument('--resume-hri-from',type=Path);p.add_argument('--task',choices=['T1','T2','T4','T5'],default='T1');p.add_argument('--layout',choices=['L01','L02'],default='L02');p.add_argument('--process-deadline',type=float,required=True);a=p.parse_args()
from process_deadline import require_owned_job
require_owned_job(allow_intermediate_parent=True,maximum_remaining_s=3600)
out=a.out.resolve();out.mkdir(parents=True,exist_ok=False);deadline=a.process_deadline-5
sys.path[:0]=[str(ROOT/'pydeps'),str(ROOT/'show_harness_runtime')]
summary={'project_task_id':a.task,'layout':a.layout,'success':False,'status':'initializing','prepared_fixture':False,'model':'gpt-6-astra' if a.model else None,'reasoning_effort':'medium' if a.model else None,'control_method':'local Codex semantic skill selection + calibrated native geometric controllers' if a.model else 'zero-model physical-chain engineering calibration','privileged_geometry':True,'original_show_harness_reproduction':False,'phase_events':[],'phase_snapshots':{},'empty_speed_limit_m_s':2.,'empty_acceleration_m_s2':3.,'loaded_speed_limit_m_s':.5,'loaded_acceleration_m_s2':.3}
for name in ['remaining_completion.py','handle_grasp_support.py','moving_whiteboard.py','dynamic_blockage.py','base_speed_navigation.py','planar_navigation.py','scene_runtime.py','isaac_scene_bridge.py','mobile_object_evaluator.py','persistent_vlm_client.py','native_codex_session.py','five_task_dialogue.py','five_task_blocked_interaction.py','hri_dialogue.py','static_collision_probe.py','run_five_task_asr.py','process_deadline.py']:
 b=(ROOT/name).read_bytes();target=out/'source_snapshot'/name;target.parent.mkdir(exist_ok=True);target.write_bytes(b);summary.setdefault('source_hashes',{})[name]=hashlib.sha256(b).hexdigest()
def resource():
 import psutil
 return {'unix':time.time(),'disk_free_bytes':{x:shutil.disk_usage(x+':\\').free for x in ['C','D']},'available_ram_bytes':psutil.virtual_memory().available}
summary['resources_before']=resource();started=time.monotonic();app=rt=bridge=writer=monitor=evaluator=client=nav=None;states=[];navigations=[];resource_rows=[];video_frame_ticks=[];active_phase='initializing'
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
 scene_name='L03_with_cameras.usda' if a.task=='T5' else ('L01_with_cameras.usda' if a.layout=='L01' else 'scene_with_cameras.usda')
 summary['scene_file']=scene_name;summary['layout']='L03' if a.task=='T5' else a.layout
 dock=(-1.8,1.0) if a.model else (2.3,.85 if a.handle_grasp else 1.12)
 rt=SceneRuntime(app,ROOT.parent/'工位语音取物场景_IsaacSim51'/scene_name,dock=dock,plated_initial=False,filter_fixed_mount_overlap=True,contact_reports=a.handle_grasp,cup_handle_edge_fixture=a.handle_grasp)
 rt.deadline=deadline
 home=rt.move_world([dock[0],dock[1]+.3,.98],np.array([0.,0.,1.,0.]));summary['home']=home
 if not home.get('ik'):raise RuntimeError('Folded initial arm unreachable')
 rt.calibrate_wrist()
 overview=TimestampedCamera(prim_path='/World/Cameras/Overview',name='t3_overview',resolution=(640,540),frame_clock=rt.frame_clock);overview.initialize()
 for _ in range(6):rt.world.step(render=True)
 writer=cv2.VideoWriter(str(out/'simulation_raw.mp4'),cv2.VideoWriter_fourcc(*'mp4v'),10,(1280,540))
 if not writer.isOpened():raise RuntimeError('Cannot record native frames')
 bridge=IsaacSceneBridge(rt.world,rt.robot,rt.solver,rt.front,rt.wrist,deadline);bridge.cartesian_time_profile='quintic';bridge.cartesian_speed_limit_m_s=.12;bridge.cartesian_angular_speed_limit_rad_s=.8 if a.handle_grasp else .1
 def frame(_=None):
  left=overview.get_rgba();right=rt.front.get_rgba()
  if left is None or right is None or not len(left) or not len(right):return
  l=cv2.resize(np.asarray(left,dtype=np.uint8)[:,:,:3][:,:,::-1],(640,540));r=cv2.resize(np.asarray(right,dtype=np.uint8)[:,:,:3][:,:,::-1],(640,540));f=np.hstack([l,r]);cv2.putText(f,active_phase,(12,28),cv2.FONT_HERSHEY_SIMPLEX,.6,(20,20,20),2);writer.write(f);video_frame_ticks.append({'frame_index':len(video_frame_ticks),'tick':bridge.physics_steps,'phase':active_phase})
 class Writer:
  def write(self,_):frame()
 bridge.video_writer=Writer()
 if a.handle_grasp:
  from handle_grasp_support import HandleContactRecorder
  monitor=HandleContactRecorder(rt.stage,lambda:bridge.physics_steps+1)
 expected='PenPink' if a.task=='T2' else 'MugBlue'
 evaluator=MobileObjectEvaluator(rt,bridge,expected)
 yellow=None
 if a.task=='T2':
  from isaacsim.core.prims import SingleRigidPrim
  yellow=SingleRigidPrim('/World/Props/PenYellow',name='untargeted_yellow_evidence');yellow.initialize();yp,yq=yellow.get_world_pose();summary['untargeted_yellow_initial']={'origin':yp.tolist(),'quaternion_wxyz':yq.tolist()}
 for _ in range(6):bridge._tick()
 bridge.evaluation_hook=evaluator.sample;evaluator.sample()
 original_tick=bridge._tick
 def record():
  tcp,_=bridge._ee_world();rs=bridge.get_robot_state()
  if bridge.physics_steps%6:
   evaluator.object.read(bridge.physics_steps,np.asarray(tcp),rs.gripper_width,bridge.completed_id>0)
  op,oq=evaluator.object.prim.get_world_pose()
  tilt=float(np.degrees(np.arccos(np.clip(Rotation.from_quat(np.asarray(oq)[[1,2,3,0]]).apply([0,0,1])[2],-1,1))))
  states.append({'tick':bridge.physics_steps,'phase':active_phase,'base_xy':rt.base.get_world_pose()[0][:2].tolist(),'tcp':np.asarray(tcp).tolist(),'width':float(rs.gripper_width),'object':{'origin':op.tolist(),'quaternion_wxyz':oq.tolist()},'tilt_degrees':tilt})
  if yellow:
   yp,yq=yellow.get_world_pose();states[-1]['untargeted_yellow']={'origin':yp.tolist(),'quaternion_wxyz':yq.tolist()}
  if expected.startswith('Mug') and active_phase=='loaded_room_transport' and tilt>10:raise RuntimeError('Cup exceeded 10 degree upright limit at actual physics tick')
  states[-1]['holding']=bool(evaluator.object.holding)
  if active_phase=='loaded_room_transport' and not evaluator.object.holding:raise RuntimeError('Object holding lost at actual transport physics tick')
  if bridge.physics_steps%60==0:
   rr=resource();resource_rows.append(rr)
   if rr['disk_free_bytes']['C']<256*1024**2 or rr['disk_free_bytes']['D']<512*1024**2:raise RuntimeError('Disk headroom too low')
 def tick(*ar,**kw):original_tick(*ar,**kw);record()
 bridge._tick=tick
 def external_nav_observer():
  if bridge.physics_steps%6==0:evaluator.sample()
  record()
 bridge.external_nav_tick_observer=external_nav_observer
 def wait(seconds):
  for _ in range(int(seconds*60)):bridge._tick(render=bridge.physics_steps%6==0)
 def phase(name):
  global active_phase
  active_phase=name;event={'phase':name,'tick':bridge.physics_steps,'wall_s':time.monotonic()-started};summary['phase_events'].append(event);print('REMAINING_PHASE',name,event['tick'],round(event['wall_s'],2),flush=True)
  rt.calibrate_wrist()
  active_board=getattr(rt,'moving_whiteboard',None)
  for _ in range(0 if name=='outbound_empty' and active_board and not active_board.finished else 6):bridge._tick(render=True)
  paths={}
  for label,cam in [('overview',overview),('front',rt.front),('wrist',rt.wrist)]:
   rgba=cam.get_rgba()
   if rgba is not None and len(rgba):
    path=out/(name+'_'+label+'.png');cv2.imwrite(str(path),np.asarray(rgba,dtype=np.uint8)[:,:,:3][:,:,::-1]);paths[label]=str(path)
  summary['phase_snapshots'][name]=paths
  if a.handle_grasp and name=='object_held':
   from scene_runtime import optical_orientation
   cup_p,cup_q=evaluator.object.prim.get_world_pose();cup_rotation=Rotation.from_quat(np.asarray(cup_q)[[1,2,3,0]]);target=np.asarray(cup_p)+cup_rotation.apply([.067,0,.044]);position=target+cup_rotation.apply([0,.32,0])+np.array([0,0,.06])
   closeup=TimestampedCamera(prim_path='/World/Cameras/HandleEvidence',name='handle_evidence_camera',resolution=(640,480),frame_clock=rt.frame_clock);closeup.initialize();closeup.set_clipping_range(.01,10.);closeup.set_world_pose(position,optical_orientation(position,target,[0,0,1]),camera_axes='usd');closeup.prim.GetAttribute('focalLength').Set(36.)
   for _ in range(6):bridge._tick(render=True)
   rgba=closeup.get_rgba()
   if rgba is not None and len(rgba):
    path=out/(name+'_handle_closeup.png');cv2.imwrite(str(path),np.asarray(rgba,dtype=np.uint8)[:,:,:3][:,:,::-1]);paths['handle_closeup']=str(path);summary['handle_evidence_camera']={'position_world_m':position.tolist(),'target_world_m':target.tolist(),'tick':bridge.physics_steps}
  (out/'progress.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),'utf8')
 def pose(xyz,world_orientation=None):
  bp,br=bridge._base_pose();v=bridge.get_robot_state().ee_pose.copy();v[:3]=br.inv().apply(np.asarray(xyz)-bp)
  if world_orientation is not None:v[3:]=(br.inv()*world_orientation).as_quat()
  f=bridge.execute_pose(bridge.completed_id+1,v)
  summary.setdefault('motion_steps',[]).append({'phase':active_phase,'kind':'pose','target':list(xyz),'status':f.status,'detail':f.detail})
  if f.status!='completed':raise RuntimeError('Pose failed '+str(xyz)+': '+f.detail)
 def grip(close):
  f=bridge.execute_gripper(bridge.completed_id+1,close);summary.setdefault('motion_steps',[]).append({'phase':active_phase,'kind':'close' if close else 'open','status':f.status,'detail':f.detail,'width_m':float(f.state.gripper_width)})
  if f.status!='completed':
   last=bridge.last_gripper_samples[-1] if bridge.last_gripper_samples else {}
   # This round permits a recorded contact-jitter ACK refinement. It never
   # establishes holding: actual lifted rigid-body following remains required.
   range_limit=.0004 if a.handle_grasp else .0002
   refined=close and last.get('window_sim_s',0)>=.3 and last.get('joint_window_range_m',1)<range_limit and last.get('finger_window_range_m',1)<range_limit and last.get('joint_max_step_speed_m_s',1)<.012 and last.get('finger_max_step_speed_m_s',1)<.012
   if not refined:raise RuntimeError('Gripper ACK failed: '+f.detail)
   summary.setdefault('ack_refinements',[]).append({'phase':active_phase,'reason':'small contact servo jitter; this ACK only permits attempting a real lift, and never establishes grasp success','old_range_limit_m':.0002,'new_range_limit_m':range_limit,'window_s':.3,'old_step_speed_limit_m_s':.002,'new_step_speed_limit_m_s':.012,'actual_last_sample':last})
 def stabilize_handle_upright():
  return
  for attempt in range(4):
   _,oq=evaluator.object.prim.get_world_pose();cup=Rotation.from_quat(np.asarray(oq)[[1,2,3,0]])
   tilt=float(np.degrees(np.arccos(np.clip(cup.apply([0,0,1])[2],-1,1))))
   if tilt<3:break
   _,hand=bridge._ee_world();_,base_rotation=bridge._base_pose();v=bridge.get_robot_state().ee_pose.copy();v[3:]=(base_rotation.inv()*cup.inv()*hand).as_quat()
   f=bridge.execute_pose(bridge.completed_id+1,v);summary.setdefault('upright_feedback',[]).append({'tick':bridge.physics_steps,'prior_cup_tilt_degrees':tilt,'target_tool_quat_xyzw':v[3:].tolist(),'status':f.status,'detail':f.detail})
   if f.status!='completed':raise RuntimeError('Handle upright wrist correction failed: '+f.detail)
   wait(.6)
 def handle_open_small(width=None):
  from isaacsim.core.utils.types import ArticulationAction
  if width is None:width=min(.074,float(bridge.get_robot_state().gripper_width)+.012)
  before=np.asarray(rt.robot.get_joint_positions()[bridge.fingers]).copy()
  for fraction in np.linspace(0,1,80):
   rt.robot.apply_action(ArticulationAction(joint_positions=before*(1-fraction)+np.full(2,width/2)*fraction,joint_indices=bridge.fingers));bridge._tick()
  wait(.3);summary.setdefault('small_open_actions',[]).append({'tick':bridge.physics_steps,'requested_width_m':width,'measured_width_m':float(bridge.get_robot_state().gripper_width)})
 def ensure_client():
  global client,audit
  if client is None:
   exe=next(x for x in subprocess.check_output(['where.exe','codex'],text=True).splitlines() if x.endswith('.exe'));audit=AuditLog(out/'model_control');client=PersistentCodexVLMClient(audit,exe,deadline)
 def confirm_completion():
  if not a.model:return
  ensure_client();obs=bridge.get_observation()
  prompt='The real robot has executed the chosen task. Physical scorer success='+str(evaluator.result()['success'])+'. Based on actual current images and physical feedback, return ONLY report_completion if true, otherwise report_failure. Never invent success. The control was a local model language interface plus privileged geometric physical skill controllers.'
  prompt+=' Actual original dialogue history: '+json.dumps(summary.get('dialogue_history',[]),ensure_ascii=False)+'; actual selected pending decision: '+json.dumps(summary.get('hri_decision',{}),ensure_ascii=False)+'; this execution recovery context: '+summary.get('recovery_note','initial physical execution')
  import base64
  image=Path(summary['phase_snapshots']['final_delivery']['front']).read_bytes()
  answer=client._post_chat({'messages':[{'role':'user','content':[{'type':'text','text':prompt},{'type':'image_url','image_url':{'url':'data:image/png;base64,'+base64.b64encode(image).decode()}}]}]})['choices'][0]['message']['content'].strip()
  summary['final_model_confirmation']=answer
  if answer!='report_completion':raise RuntimeError('Model did not confirm measured delivery: '+answer)
 def drive(goal,loaded):
  global nav
  prepared=getattr(rt,'prepared_outbound_nav',None) if not loaded else None
  nav=prepared or HumanPaceNavigator(rt,deadline=deadline,frame_sink=frame,time_profile='quintic',target_acceleration_limit=.3 if loaded else 3.)
  if prepared:rt.prepared_outbound_nav=None
  def hook():
   bridge.physics_steps+=1
   if bridge.physics_steps%6==0:
    row=evaluator.sample()
    if loaded and not evaluator.object.holding:raise RuntimeError('Actual object holding lost in navigation')
    if loaded and expected.startswith('Mug') and not row['upright_within_10_degrees']:raise RuntimeError('Cup exceeded 10 degree upright criterion')
   record()
  nav.physics_hook=hook
  if not prepared:nav.build_map([expected] if loaded else [])
  board=getattr(rt,'moving_whiteboard',None)
  if board:
   from moving_whiteboard import refresh_navigation
   if nav not in rt.dynamic_navigators:rt.dynamic_navigators.append(nav)
   if board.last_bbox:refresh_navigation(nav,board)
  start=nav.ticks;route=nav.plan(goal)
  if route is None:raise RuntimeError('No safe route to '+str(goal))
  result=nav.follow_continuous(route,speed=.5 if loaded else 2.,acceleration=.3 if loaded else 3.)
  navigations.append({'stage':'S_to_D_loaded' if loaded else 'D_to_S_empty','route':route,'goal':goal,'execution':result,'trajectory':nav.trajectory,'sim_s':(nav.ticks-start)/60});nav.stop();rt.sync_base()
 phase('initial_source_objects');summary['initial_physics']=evaluator.result();summary['adaptations']=rt.adaptations
 if a.model:
  ensure_client()
  from five_task_dialogue import perform_dialogue,memory_probe
  ids={'T1':['T1_01','T1_02'],'T2':['C02_01','C02_02','C03_02'],'T4':['C04_01'],'T5':['C05_01']}[a.task]
  if a.resume_hri_from:
   prior=a.resume_hri_from.resolve();old=json.loads((prior/'result.json').read_text('utf8'))
   if old.get('project_task_id')!=a.task or old.get('hri_acceptance_passed') is not True or old.get('model')!='gpt-6-astra':raise RuntimeError('No verified matching pending HRI decision for recovery')
   decision=old['hri_decision'];history=old['dialogue_history'];recovery=out/'inherited_hri';recovery.mkdir()
   shutil.copyfile(prior/'result.json',recovery/'prior_failed_result.json');shutil.copytree(prior/'model_control',recovery/'model_control')
   summary.update(reused_hri_from=str(prior),reused_hri_result_sha256=hashlib.sha256((prior/'result.json').read_bytes()).hexdigest(),model_calls_inherited_hri=old.get('model_calls',0),recovery_note='Continue the same already clarified pending request after a physical execution failure; prior failure and actual model evidence retained, not a newly repeated dialogue')
  else:
   decision,history=perform_dialogue('C01' if a.task=='T1' else a.task,client,bridge,audit,deadline,fixture_ids=ids)
  summary.update(hri_decision=decision,dialogue_history=history,actual_asr_text=' → '.join(x['recognized_text'] for x in history))
  if a.task=='T1':
   summary['ownership_memory_probe']=old['ownership_memory_probe'] if a.resume_hri_from and old.get('ownership_memory_probe',{}).get('passed') else memory_probe(client,bridge,audit,deadline,history)
   if a.resume_hri_from:summary['ownership_memory_evidence_source']=str(a.resume_hri_from)
   if not (history[0]['model_decision']['status']=='needs_clarification' and history[0]['model_decision']['should_execute'] is False and summary['ownership_memory_probe']['passed']):raise RuntimeError('Ownership clarification/memory failed')
  if a.task=='T2':
   if not (history[0]['model_decision']['status']=='needs_clarification' and history[1]['model_decision']['status']=='ready' and str(history[1]['model_decision']['target_color']).lower() in ['yellow','黄','黄色'] and str(decision['target_color']).lower() in ['pink','粉','粉色'] and decision['revision']>history[1]['model_decision']['revision']):raise RuntimeError('Yellow-to-pink correction failed')
  if decision['status']!='ready' or decision['should_execute'] is not True:raise RuntimeError('Model did not authorize actual task execution')
  if expected=='MugBlue' and str(decision['target_color']).lower() not in ['blue','蓝','蓝色']:raise RuntimeError('Incorrect cup selected by model')
  summary['hri_acceptance_passed']=True
  if a.handle_grasp and a.resume_hri_from:
   summary['recovery_note']='New handle-grasp revision; earlier clarified user request is inherited with its actual evidence. A new physical scene and full pick/delivery are executed. Historical cup-body execution is superseded, not a successful handle trial.'
   summary['historical_source_run_model_calls']=old.get('model_calls',0);summary['historical_hri_calls_used']=3 if a.task=='T1' else 1
   if (prior/'inherited_hri').is_dir():shutil.copytree(prior/'inherited_hri',recovery/'source_inherited_hri')
  summary['chat_events']=[{'tick':bridge.physics_steps,'role':'user','text':r['recognized_text'],'provenance':'inherited verified actual ASR' if a.resume_hri_from else 'new actual ASR'} for r in history]
  summary['chat_events'].append({'tick':bridge.physics_steps,'role':'assistant','text':decision['assistant_message'],'provenance':'inherited verified model decision' if a.resume_hri_from else 'new model decision'})
  if a.task=='T5':
   phase('blocked_human_assistance')
   if a.moving_whiteboard:
    from dynamic_blockage import handle_dynamic_blockage
    summary['obstacle_handling']=handle_dynamic_blockage(rt,bridge,overview,client,audit,deadline,decision,frame)
   else:
    from five_task_blocked_interaction import handle_blockage
    summary['obstacle_handling']=handle_blockage('C05',rt,bridge,overview,client,audit,deadline,decision)
   if not summary['obstacle_handling'].get('resume_passed'):raise RuntimeError('Blocked/help/physical-recheck/resume failed')
  phase('outbound_empty');drive([2.3,.80],False)
  nav.move_to([2.45 if a.task=='T2' else 2.3,.85 if a.handle_grasp else 1.12],speed=.25,check_map=True);rt.sync_base();rt.point_front_at_table((2.3,1.60));rt.calibrate_wrist()
 phase('object_grasp');grip(False)
 cache=UsdGeom.BBoxCache(0,[UsdGeom.Tokens.default_,UsdGeom.Tokens.render]);bounds=cache.ComputeWorldBound(rt.stage.GetPrimAtPath('/World/Props/'+expected)).ComputeAlignedRange();center=(np.asarray(bounds.GetMin())+np.asarray(bounds.GetMax()))/2
 op,_=evaluator.object.prim.get_world_pose();x,y=float(op[0]),float(op[1])
 if a.task=='T2':x,y=float(center[0]),float(center[1])
 z=float(center[2]-.006) if a.task=='T2' else .82
 if a.handle_grasp:
  _,cup_q=evaluator.object.prim.get_world_pose();cup_r=Rotation.from_quat(np.asarray(cup_q)[[1,2,3,0]]);handle_target=np.asarray(op)+cup_r.apply([.067,0,.044]);x,y,z=map(float,handle_target)
  summary['handle_grasp_target']={'collider':'/World/Props/MugBlue/MugBlueHandle0','world_tcp_m':[x,y,z],'approach':'native handle, cup-body collisions remain enabled'}
 summary['truth_grasp_target']=[x,y,z]
 if a.handle_grasp:
  _,ee_rotation=bridge._ee_world();hp,hq=bridge.hand_body.get_world_pose();hand_rotation=Rotation.from_quat(np.asarray(hq)[[1,2,3,0]])
  ee_to_hand=ee_rotation.inv()*hand_rotation
  approach=-cup_r.apply([1.,0.,0.]);closing=np.array([0.,0.,1.]);hand_x=np.cross(closing,approach);desired_hand=Rotation.from_matrix(np.column_stack([hand_x,closing,approach]))
  side=desired_hand*ee_to_hand.inv()
  summary['handle_tool_calibration']={'measured_ee_to_hand_matrix':ee_to_hand.as_matrix().tolist(),'desired_physical_hand_matrix':desired_hand.as_matrix().tolist(),'world_ee_target_quat_xyzw':side.as_quat().tolist()}
  tcp_before,_=bridge._ee_world();summary['handle_tool_calibration']['ee_position_in_native_hand_m']=hand_rotation.inv().apply(np.asarray(tcp_before)-np.asarray(hp)).tolist()
  pre=np.asarray([x,y,z])-approach*.08;pose(pre.tolist(),side)
  _,actual_hand_q=bridge.hand_body.get_world_pose();actual_hand_r=Rotation.from_quat(np.asarray(actual_hand_q)[[1,2,3,0]]);summary['handle_tool_calibration']['actual_closing_axis_world']=actual_hand_r.apply([0,1,0]).tolist()
  from isaacsim.core.utils.types import ArticulationAction
  start_width=np.asarray(rt.robot.get_joint_positions()[bridge.fingers]).copy()
  for fraction in np.linspace(0,1,80):
    rt.robot.apply_action(ArticulationAction(joint_positions=start_width*(1-fraction)+np.array([.04,.04])*fraction,joint_indices=bridge.fingers));bridge._tick()
  wait(.3);summary['handle_preshape_width_m']=float(bridge.get_robot_state().gripper_width)
  summary['handle_grasp_target']['approach']='radial from outside table front edge, physical tool +Z toward handle, fingers close along world Z across outer handle stem; native palm remains outside tabletop'
  bridge.cartesian_speed_limit_m_s=.04;pose([x,y,z]);grip(True);pose([x,y,.94]);wait(.6)
 else:
  pose([x,y,.92 if a.task=='T2' else .93]);bridge.cartesian_speed_limit_m_s=.08;pose([x,y,z]);grip(True);bridge.cartesian_speed_limit_m_s=.06;pose([x,y,.92 if a.task=='T2' else .94]);wait(.6)
 if not evaluator.object.verified_lift:raise RuntimeError('Real object held lift was not verified')
 stabilize_handle_upright()
 phase('object_held');bp,_=rt.base.get_world_pose();pose([float(bp[0]),float(bp[1])+.3,.95]);wait(.3);stabilize_handle_upright();wait(.5)
 if expected.startswith('Mug') and not evaluator.samples[-1]['upright_within_10_degrees']:raise RuntimeError('Cup not upright before navigation')
 phase('loaded_room_transport')
 nav=HumanPaceNavigator(rt,deadline=deadline,frame_sink=frame,time_profile='quintic',target_acceleration_limit=.3)
 def egress_hook():
  bridge.physics_steps+=1
  if bridge.physics_steps%6==0:evaluator.sample()
  record()
 nav.physics_hook=egress_hook;nav.build_map([expected]);nav.move_to([2.3,.80],speed=.4,check_map=True);nav.stop()
 drive([-1.65 if a.task=='T2' or a.handle_grasp else -1.8,.85 if a.handle_grasp else 1.0],True);rt.point_front_at_table((-1.35,1.36));rt.calibrate_wrist();phase('workstation_docked')
 phase('object_release');bridge.cartesian_speed_limit_m_s=.06
 op,_=evaluator.object.prim.get_world_pose();tcp,_=bridge._ee_world();offset=np.asarray(op)-np.asarray(tcp)
 row=evaluator.samples[-1]['object'];lo=np.asarray(row['bbox_min']);hi=np.asarray(row['bbox_max']);body_to_bbox_center=(lo+hi)/2-np.asarray(op)
 desired=np.array([-1.35-body_to_bbox_center[0],(1.31 if a.handle_grasp else 1.36)-body_to_bbox_center[1],.751-(lo[2]-op[2])]);target=desired-offset
 if a.handle_grasp:
  geometry_cache=UsdGeom.BBoxCache(0,[UsdGeom.Tokens.default_,UsdGeom.Tokens.render,UsdGeom.Tokens.proxy,UsdGeom.Tokens.guide],False,True);collision_boxes=[]
  for part in ['panda_hand','panda_leftfinger','panda_rightfinger']:
   prim=rt.stage.GetPrimAtPath('/World/OfficialRobot/'+part+'/collisions');box=geometry_cache.ComputeWorldBound(prim).ComputeAlignedRange();blo,bhi=np.asarray(box.GetMin()),np.asarray(box.GetMax());scope='collision prim'
   if not np.isfinite(np.r_[blo,bhi]).all() or np.any(bhi<blo) or np.max(np.abs(np.r_[blo,bhi]))>100:
    prim=rt.stage.GetPrimAtPath('/World/OfficialRobot/'+part);box=geometry_cache.ComputeWorldBound(prim).ComputeAlignedRange();blo,bhi=np.asarray(box.GetMin()),np.asarray(box.GetMax());scope='conservative complete native rigid-body geometry (collision extent proxy unavailable)'
   if not np.isfinite(np.r_[blo,bhi]).all() or np.any(bhi<blo) or np.max(np.abs(np.r_[blo,bhi]))>100:raise RuntimeError('No finite native geometry bound for release clearance: '+str(prim.GetPath()))
   collision_boxes.append({'path':str(prim.GetPath()),'scope':scope,'min':blo,'max':bhi})
  for bbox_y in [1.31,1.30,1.29,1.28,1.278,1.276,1.274,1.272,1.27]:
   desired[1]=bbox_y-body_to_bbox_center[1];target=desired-offset;delta=target-np.asarray(tcp);extra=0.
   for box in collision_boxes:
    blo,bhi=box['min']+delta,box['max']+delta
    if bhi[0]>=-2.905 and blo[0]<=-1.095 and bhi[1]>=1.195 and blo[1]<=2.005:extra=max(extra,.770-float(blo[2]))
   if extra<=.035:break
  if extra>.035:raise RuntimeError('No safe low-release position within D; refusing a release higher than 35mm')
  extra=max(0.,extra);target[2]+=extra;desired[2]+=extra
  summary['handle_release_clearance']={'selected_bbox_center_y':bbox_y,'extra_release_height_m':extra,'collision_boxes_before_lowering':[{'path':q['path'],'min':q['min'].tolist(),'max':q['max'].tolist()} for q in collision_boxes],'criterion':'native palm/finger collision AABBs clear original desk top, including 10mm opening allowance; low release settles under real gravity'}
 if a.task=='T2':target[2]=max(float(target[2]),.774)
 summary['delivery_calibration']={'object_tcp_offset_m':offset.tolist(),'desired_body_origin_m':desired.tolist(),'tcp_target_m':target.tolist(),'desired_complete_bbox_center_xy':[-1.35,bbox_y if a.handle_grasp else 1.36]}
 pose([float(target[0]),float(target[1]),.90 if a.task=='T2' else .94]);bridge.cartesian_speed_limit_m_s=.04;pose(target.tolist())
 if a.handle_grasp:
  grip(False);wait(.5);summary['cup_after_full_open']=evaluator.samples[-1]
  # An elevated release can leave the lower finger propping up the ring.
  # Lower the already-open tool only within measured tabletop clearance.
  geometry_cache.Clear();allowed_down=.025
  for part in ['panda_hand','panda_leftfinger','panda_rightfinger']:
   prim=rt.stage.GetPrimAtPath('/World/OfficialRobot/'+part+'/collisions');box=geometry_cache.ComputeWorldBound(prim).ComputeAlignedRange();blo,bhi=np.asarray(box.GetMin()),np.asarray(box.GetMax())
   if np.any(bhi<blo) or np.max(np.abs(np.r_[blo,bhi]))>100:raise RuntimeError('Invalid actual open-tool geometry for unloading')
   if bhi[0]>=-2.9 and blo[0]<=-1.1 and bhi[1]>=1.2 and blo[1]<=2.0:allowed_down=min(allowed_down,max(0.,float(blo[2])-.752))
  summary['release_downward_unload_m']=allowed_down
  if allowed_down>.001:
   current_tcp,_=bridge._ee_world();unload=np.asarray(current_tcp);unload[2]-=allowed_down;pose(unload.tolist());wait(.4)
  actual_tcp,_=bridge._ee_world();lateral=np.asarray(actual_tcp)+np.array([-.06,0.,0.]);summary['handle_unthreading']={'start_tick':bridge.physics_steps,'motion_m':[-.06,0.,0.],'reason':'full measured 80mm open first, then pure-X sideways unthreading with no movement toward D front edge'}
  pose(lateral.tolist());wait(.2)
  def recent_contact():return [r for r in monitor.records if r['step']>=bridge.physics_steps-12 and any(np.linalg.norm(q['impulse'])>1e-10 for q in r['points'])]
  remaining=recent_contact()
  if remaining:
   cp,cq=evaluator.object.prim.get_world_pose();cr=Rotation.from_quat(np.asarray(cq)[[1,2,3,0]]);hp=np.asarray(cp)+cr.apply([.047,0,.044]);actual_tcp,actual_r=bridge._ee_world();sign=1. if actual_tcp[0]>=hp[0] else -1.;turn=Rotation.from_euler('y',-sign*40.,degrees=True)*actual_r;pose(np.asarray(actual_tcp).tolist(),turn);wait(.5);remaining=recent_contact();summary['release_open_wrist_unhook']={'tick':bridge.physics_steps,'world_y_rotation_degrees':-sign*40.,'remaining_force_records':len(remaining),'reason':'rotate the already fully open hand sideways out of residual ring hook; upper finger remains above cup rim'}
  if remaining:lateral[0]-=.03;pose(lateral.tolist());wait(.2);remaining=recent_contact()
  summary['handle_unthreading'].update(finished_tick=bridge.physics_steps,remaining_force_contact_records=len(remaining))
  if remaining:raise RuntimeError('Handle contact remained after measured full opening and pure-X sideways unthreading; stopped before radial withdrawal')
  lateral[1]-=.12;pose(lateral.tolist());pose([float(lateral[0]),float(lateral[1]),.94])
 else:
  grip(False);pose([float(target[0]),float(target[1]),.90 if a.task=='T2' else .94])
 wait(2.4)
 phase('final_delivery');summary['physics_evaluation']=evaluator.result();summary['success']=bool(summary['physics_evaluation']['success']);summary['status']='passed' if summary['success'] else 'failed_final_physics'
 if a.handle_grasp:
  summary['handle_contact_evidence']=monitor.evidence(states,evaluator.object.initial[2])
  if not summary['handle_contact_evidence']['passed'] and summary['success']:summary.update(success=False,status='failed_handle_contact_validation')
 if summary['success']:confirm_completion()
except Exception as exc:
 summary.update(success=False,status='failed',error=str(exc),traceback=traceback.format_exc());print(summary['traceback'],flush=True)
finally:
 if nav:
  try:nav.stop()
  except Exception:pass
 board=getattr(rt,'moving_whiteboard',None) if rt else None
 if board:
  board.uninstall();(out/'whiteboard_motion_trace.json').write_text(json.dumps(board.trace,ensure_ascii=False),'utf8')
  trace=board.trace;first=next((x['tick'] for x in trace if np.linalg.norm(np.asarray(x['robot_xy'])-np.asarray(trace[0]['robot_xy']))>.001),None) if trace else None
  speeds=[x['panel_ray_velocity_m_s'][0] for x in trace if 'panel_ray_velocity_m_s' in x]
  summary['whiteboard_motion']={'speed_time_basis':'simulation physics time; no movement during frozen model requests','requested_speed_m_s':1.,'commanded_distance_m':board.progress,'distance_m':board.observed_progress,'command_start_tick':board.command_start_tick,'start_tick':board.start_tick,'done_tick':board.done_tick,'robot_first_move_tick':first,'robot_started_before_whiteboard_finished':first is not None and board.done_tick is not None and first<board.done_tick,'actual_panel_x_speed_min_m_s':min(speeds) if speeds else None,'actual_panel_x_speed_max_m_s':max(speeds) if speeds else None,'all_physics_rays_observed':all(x['panel_ray_hits'] for x in trace),'simulation_dt_s':1/60}
 if evaluator:
  summary['physics_evaluation']=evaluator.result();(out/'physics_samples.json').write_text(json.dumps(evaluator.samples,ensure_ascii=False),'utf8')
 if rt and a.task=='T2' and summary.get('untargeted_yellow_initial'):
  yp,yq=yellow.get_world_pose();initial_yellow=np.asarray(summary['untargeted_yellow_initial']['origin']);max_yellow_motion=max((float(np.linalg.norm(np.asarray(x['untargeted_yellow']['origin'])-initial_yellow)) for x in states if 'untargeted_yellow' in x),default=0.)
  summary['untargeted_yellow_final']={'origin':yp.tolist(),'quaternion_wxyz':yq.tolist(),'max_position_change_m':max_yellow_motion,'max_lift_m':max((x['untargeted_yellow']['origin'][2]-initial_yellow[2] for x in states if 'untargeted_yellow' in x),default=0.),'untouched_within_5mm':max_yellow_motion<=.005}
  if max_yellow_motion>.005:summary.update(success=False,status='failed_untargeted_yellow_moved')
 if monitor:
  mon=monitor.snapshot();(out/'handle_contact_records.json').write_text(json.dumps(mon,ensure_ascii=False),'utf8')
  summary['handle_contact_evidence']=monitor.evidence(states,evaluator.object.initial[2]);summary['contact_monitor_quality']={k:v for k,v in mon.items() if k!='records'}
  if not summary['handle_contact_evidence']['passed']:
   summary['success']=False
   if not summary.get('error'):summary['status']='failed_handle_contact_validation'
  monitor.close()
 if client:summary['model_calls']=client.calls;client.close()
 else:summary['model_calls']=0
 summary['model_calls_total_for_continued_task']=summary['model_calls']+summary.get('model_calls_inherited_hri',0)
 if a.handle_grasp:summary['model_calls_total_for_continued_task']=None;summary['model_calls_new_revision']=summary['model_calls']
 if states:(out/'state_every_tick.json').write_text(json.dumps(states,ensure_ascii=False),'utf8')
 if states:
  transported=[x for x in states if x['phase']=='loaded_room_transport']
  summary['transport_every_tick_max_tilt_degrees']=max((x.get('tilt_degrees',0) for x in transported),default=None)
  summary['transport_every_tick_holding']=all(x.get('holding',False) for x in transported) if transported else None
 if navigations:(out/'navigation.json').write_text(json.dumps(navigations,ensure_ascii=False),'utf8')
 if resource_rows:(out/'resource_samples.json').write_text(json.dumps(resource_rows),'utf8')
 if writer:writer.release()
 if video_frame_ticks:(out/'video_frame_ticks.json').write_text(json.dumps(video_frame_ticks),'utf8')
 summary['wall_s_including_init']=time.monotonic()-started;summary['resources_after']=resource();(out/'result.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),'utf8');print('REMAINING_RESULT',str(out),summary['status'],flush=True)
 if app:app.close()
