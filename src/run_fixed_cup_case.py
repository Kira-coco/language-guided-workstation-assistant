"""Single C01 blue-cup first attempt: actual ASR/HRI dispatch/original runner."""
import json,time,sys,subprocess,shutil,traceback,hashlib
from pathlib import Path
process_started=time.monotonic();root=Path(__file__).resolve().parent;tid='C01';registry=root/'formal_attempts.json'
entries=json.loads(registry.read_text('utf8')) if registry.exists() else {}
if tid in entries:raise RuntimeError('C01 already has a first attempt; no automatic reruns')
holds=json.loads((root/'task_attempt_holds.json').read_text('utf8'))
if tid in holds:raise RuntimeError('C01 is held for user review')
sys.path.insert(0,str(root/'pydeps'));sys.path.insert(0,str(root/'show_harness_runtime'))
from isaacsim import SimulationApp
app=SimulationApp({'headless':True,'renderer':'RayTracedLighting','width':640,'height':480})
out=root/'formal_'/(tid+'_'+str(time.time_ns()));summary={'task_id':tid,'case_variant':'blue cup, white distractor','engineering':False,'formal_attempt':True,'model':'gpt-6-astra','reasoning_effort':'medium','status':'initializing','input_modality':'pre-generated Mandarin synthetic WAV -> actual CPU ASR','video_timing':'10 fps simulation samples; inference/ASR frozen waiting omitted'}
client=None;bridge=None;writer=None;evaluator=None;started=None
try:
    import numpy as np,cv2
    from PIL import Image
    from adapters.audit import AuditLog
    from adapters.bootstrap import verify_source
    from adapters.runtime import assemble,resolved_config
    from scene_runtime import SceneRuntime
    from isaac_scene_bridge import IsaacSceneBridge
    from persistent_vlm_client import PersistentCodexVLMClient
    from hri_dialogue import resolve_turn
    from task_dispatch import TaskDispatcher
    from cup_evaluator import CupDeliveryEvaluator
    audit=AuditLog(out);audit.write('source_verification.json',verify_source())
    snapshots=out/'source_snapshot';snapshots.mkdir()
    hashes={}
    for name in ['scene_runtime.py','isaac_scene_bridge.py','timestamped_camera.py','persistent_vlm_client.py','native_codex_session.py','hri_dialogue.py','task_dispatch.py','cup_evaluator.py','run_fixed_cup_case.py']:
        content=(root/name).read_bytes();(snapshots/name).write_bytes(content);hashes[name]=hashlib.sha256(content).hexdigest()
    audit.write('source_hashes.json',hashes)
    rt=SceneRuntime(app,root.parent/'工位语音取物场景_IsaacSim51'/'scene_with_cameras.usda',dock=(-1.8,1.0),local_cup_fixture=True)
    home=rt.move_world([-1.8,1.30,.95],np.array([0.,0.,1.,0.]))
    if not home.get('ik') or home.get('error_m',1)>.006:raise RuntimeError('Home unreachable: '+str(home))
    rt.calibrate_wrist();rt.save_views(out,'initial')
    summary.update(adaptations=rt.adaptations,camera_configuration=rt.camera_configuration,setup_elapsed_s=time.monotonic()-process_started,fixture_note='C01 local fixed-base acceptance: cups placed on workstation; original D and human retained. No mobile navigation in this case.')
    entries[tid]={'run_dir':str(out),'state':'started','start_unix':time.time()};registry.write_text(json.dumps(entries,ensure_ascii=False,indent=2),'utf8')
    started=time.monotonic();deadline=started+300;rt.deadline=deadline
    bridge=IsaacSceneBridge(rt.world,rt.robot,rt.solver,rt.front,rt.wrist,deadline)
    evaluator=CupDeliveryEvaluator(rt,bridge,'MugBlue');bridge.evaluation_hook=evaluator.sample
    writer=cv2.VideoWriter(str(out/'simulation_raw.mp4'),cv2.VideoWriter_fourcc(*'mp4v'),10,(640,480))
    if not writer.isOpened():raise RuntimeError('Cannot record video')
    bridge.video_writer=writer
    shutil.copyfile(root/'speech_fixtures'/'C01_blue.wav',out/'input_audio.wav')
    asrfile=out/'asr_actual.json'
    proc=subprocess.run([r'E:\python\python.exe',str(root/'transcribe_speech_fixtures.py'),'--id','C01_blue','--output',str(asrfile)],capture_output=True,text=True,encoding='utf8',errors='replace',timeout=max(.1,deadline-time.monotonic()))
    (out/'asr_stderr.log').write_text(proc.stderr,'utf8')
    if proc.returncode:raise RuntimeError('ASR failed')
    asr=json.loads(asrfile.read_text('utf8'));text=asr['utterances'][0]['recognized_text'];summary['actual_asr_text']=text;summary['audio_file']='input_audio.wav'
    observation=bridge.get_observation();audit.image('model_input_front.png',observation.agentview);audit.image('model_input_wrist.png',observation.wrist)
    exe=next(p for p in subprocess.check_output(['where.exe','codex'],text=True).splitlines() if p.endswith('.exe'))
    client=PersistentCodexVLMClient(audit,exe,deadline)
    decision=resolve_turn(client,text,observation.agentview,observation.wrist,history=[]);summary['hri_decision']=decision;audit.write('hri_decision.json',decision)
    dispatcher=TaskDispatcher(('target_kind','target_color','destination'));dispatcher.submit(decision,tid,decision['revision'])
    def execute(d):
        task=f"Pick up the {d['target_color']} {d['target_kind']} and place it fully inside the green/teal square delivery zone on this workstation. Open the gripper to release it, then withdraw above it. The base stays fixed."
        basep,_=rt.base.get_world_pose();cfg=resolved_config({'task':task,'gripper_color':'white','fine_step_m':.01,'coarse_step_m':.04,'up_step_m':.04,'z_floor_m':.752-float(basep[2]),'max_steps':100,'planner_max_tokens':2048})
        runner,robot,session,controller,logger=assemble(bridge,client,audit,cfg)
        result=runner.run();summary['runner']={'success':result.success,'steps':result.steps,'end_reason':result.end_reason};summary['manipulation_dispatched']=True
        for _ in range(126):bridge._tick()
        audit.write('physics_samples.json',evaluator.samples)
        return {'physical_success':evaluator.result()['success'],'physics_evaluation':evaluator.result()}
    dispatch=dispatcher.dispatch(tid,decision['revision'],execute);summary['dispatch_result']=dispatch
    summary['wall_elapsed_s']=time.monotonic()-started;summary['model_calls']=client.calls;summary['physics_evaluation']=evaluator.result()
    error=dispatch.get('error','')
    summary['status']='timeout' if time.monotonic()>=deadline or 'deadline' in error or '300-second' in error else ('success' if dispatch['completed'] else 'failed')
    summary['success']=bool(dispatch['completed'] and summary['wall_elapsed_s']<=300)
    if error:summary['error']=error
except Exception as exc:
    summary.update(status='timeout' if isinstance(exc,(TimeoutError,subprocess.TimeoutExpired)) else 'error',success=False,error=str(exc),traceback=traceback.format_exc());print(summary['traceback'],flush=True)
finally:
    if started is not None:summary['wall_elapsed_s']=time.monotonic()-started
    if evaluator is not None:
        summary['physics_evaluation']=evaluator.result()
        if out.exists():(out/'physics_samples.json').write_text(json.dumps(evaluator.samples,ensure_ascii=False,indent=2),'utf8')
    if bridge is not None:bridge.stop()
    if writer is not None:writer.release()
    if client is not None:summary['model_calls']=client.calls;client.close()
    out.mkdir(parents=True,exist_ok=True);(out/'result.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),'utf8')
    entries=json.loads(registry.read_text('utf8')) if registry.exists() else {}
    if entries.get(tid,{}).get('run_dir')==str(out):
        entries[tid].update(state=summary['status'],success=summary.get('success',False),end_unix=time.time());registry.write_text(json.dumps(entries,ensure_ascii=False,indent=2),'utf8')
    if summary['status']=='timeout':
        holds=json.loads((root/'task_attempt_holds.json').read_text('utf8'));holds[tid]={'state':'awaiting_user_review_after_300s_model_trial','run_dir':str(out.relative_to(root)),'reason':'First C01 task attempt reached the time limit; no automatic rerun'};(root/'task_attempt_holds.json').write_text(json.dumps(holds,ensure_ascii=False,indent=2),'utf8')
    print('C01_RESULT',str(out),json.dumps(summary,ensure_ascii=False),flush=True);app.close()
