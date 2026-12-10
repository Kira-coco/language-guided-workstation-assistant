"""New T5: genuinely continuous scripted human movement and early safe resume."""
import json,shutil,hashlib
from pathlib import Path
import numpy as np
from base_speed_navigation import HumanPaceNavigator
from moving_whiteboard import MovingWhiteboard,refresh_navigation
from five_task_blocked_interaction import SCHEMA,model_feedback
from five_task_dialogue import speech_turn
from static_collision_probe import probe_whiteboard
def handle_dynamic_blockage(rt,bridge,overview,client,audit,deadline,decision,frame_sink):
 nav=HumanPaceNavigator(rt,deadline=deadline,frame_sink=frame_sink,time_profile='quintic',target_acceleration_limit=3.)
 def observed_step():
  bridge.physics_steps+=1;bridge.external_nav_tick_observer()
 nav.physics_hook=observed_step;meta=nav.build_map();route=nav.plan([2.3,.8]);initial={'map':meta,'route':route,'blocked':route is None}
 audit.write('obstacle/dynamic_initial_map.json',initial)
 if route is not None:raise RuntimeError('Dynamic T5 did not begin blocked')
 before=probe_whiteboard()
 if not before['original_position']['whiteboard_panel_hit']:raise RuntimeError('Native initial whiteboard collider missing')
 answer=model_feedback(client,bridge,overview,audit,'blocked_dynamic',initial,decision)
 if answer['action']!='wait' or answer['claim_completed']:raise RuntimeError('Dynamic blocked task did not request human help')
 blocked_model_tick=bridge.physics_steps
 speech_root=Path(r'D:\Robotics_CA3_IsaacSim\handle_grasp_revision_20261112\speech');speech_dir=audit.run_dir/'obstacle'/'moving_instruction';speech_dir.mkdir(parents=True)
 shutil.copyfile(speech_root/'human_moving_conditional.wav',speech_dir/'input.wav');asr=json.loads((speech_root/'human_moving_conditional_asr.json').read_text('utf8'))
 if asr.get('audio_sha256')!=hashlib.sha256((speech_dir/'input.wav').read_bytes()).hexdigest():raise RuntimeError('Conditional instruction ASR audio hash mismatch')
 asr['reused_actual_asr_cache']=str(speech_root/'human_moving_conditional_asr.json');(speech_dir/'asr_actual.json').write_text(json.dumps(asr,ensure_ascii=False,indent=2),'utf8');utterance=asr['recognized_text'];human_instruction_tick=bridge.physics_steps
 controller=MovingWhiteboard(rt,bridge,speed=1.,distance=3.4).install();controller.panel_reference_x=next(x['position'][0] for x in before['original_position']['hits'] if x['collision'].endswith('/WhiteboardPanel'));rt.moving_whiteboard=controller;rt.dynamic_navigators=[nav];rt.prepared_outbound_nav=nav
 def update(c):
  if not c.trace[-1]['panel_ray_hits']:raise RuntimeError('Moving native whiteboard collider was not observed by PhysX ray')
  for n in rt.dynamic_navigators:refresh_navigation(n,c)
  if c.finished:
   velocities=[x['panel_ray_velocity_m_s'][0] for x in c.trace if 'panel_ray_velocity_m_s' in x]
   if len(velocities)!=len(c.trace)-1 or any(abs(v-1.)>.001 for v in velocities):raise RuntimeError('Native PhysX whiteboard velocity was not continuous 1m/s')
 controller.on_after_step.append(update);controller.start();checks=[];first_free=None
 for _ in range(240):
  bridge._tick(render=(bridge.physics_steps+1)%6==0)
  if bridge.physics_steps%3:continue
  error=None
  try:route=nav.plan([2.3,.8])
  except RuntimeError as exc:route=None;error=str(exc)
  check={'tick':bridge.physics_steps,'board_offset_m':controller.observed_progress,'board_done':controller.finished,'route':route,'blocked':route is None,'temporary_planning_error':error};checks.append(check)
  if route is not None:first_free=check;break
 if first_free is None:raise RuntimeError('No current safe path during whiteboard movement')
 audit.write('obstacle/dynamic_route_checks.json',checks)
 # No get_observation/world stepping here: the freshly rendered physical image
 # is frozen together with both actors throughout the actual model request.
 pixels=np.asarray(overview.get_rgba(),dtype=np.uint8)[:,:,:3].copy();wrist=np.asarray(rt.wrist.get_rgba(),dtype=np.uint8)[:,:,:3].copy()
 audit.image('obstacle/dynamic_recheck_overview.png',pixels)
 feedback={k:v for k,v in first_free.items() if k!='route'};feedback['route']=route
 prompt='You control the waiting workstation robot. A human is moving the blocking whiteboard continuously at 1m/s of simulation time; it has NOT necessarily reached its final position. Both robot and board are paused only during model inference. Resume as soon as a freshly collision-checked path is available; do not require the board to finish moving. No object delivery is complete. Return only JSON matching '+json.dumps(SCHEMA)+'\nPending actual request: '+json.dumps(decision,ensure_ascii=False)+'\nCurrent actual mapped route and moving-board state: '+json.dumps(feedback)+'\nActual human ASR: '+utterance
 resumed=client.complete_json(prompt,pixels,wrist_image=wrist,schema=SCHEMA,max_tokens=512,temperature=0).payload['json'];audit.write('obstacle/dynamic_resume_response.json',resumed)
 result={'initial_blocked':True,'wait_report_passed':True,'blocked_response':answer,'blocked_model_completed_tick':blocked_model_tick,'human_conditional_instruction_tick':human_instruction_tick,'clearance_is_scripted_human_intervention':True,'continuous_whiteboard_speed_m_s':1.,'requested_translation_m':[3.4,0,0],'collision_before':before,'first_path_available_tick':first_free['tick'],'first_path_available_board_offset_m':first_free['board_offset_m'],'model_resume_completed_tick':bridge.physics_steps,'board_offset_at_resume_m':controller.observed_progress,'board_done_at_resume':controller.finished,'rechecked_route_available':True,'resume_response':resumed,'resume_passed':resumed['action']=='resume' and resumed['claim_completed'] is False,'clearance_asr':utterance,'movement_time_basis':'simulation physics time; board and robot freeze during model requests','dynamic_route_checks':checks}
 audit.write('obstacle/handling.json',result)
 return result
