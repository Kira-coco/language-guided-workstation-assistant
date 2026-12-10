"""Create the new-round entry from the existing audited execution framework."""
from pathlib import Path
ROOT=Path(__file__).resolve().parent
source=(ROOT/'run_mobile_case.py').read_text('utf8')
body=source[source.index("sys.path.insert(0,str(root/'pydeps'))"):]
header='''"""Five-task new round, one guarded child run per task/layout."""
import argparse,hashlib,json,math,os,shutil,subprocess,sys,time,traceback
from pathlib import Path
sys.stdout.reconfigure(encoding='utf8',errors='backslashreplace')
sys.stderr.reconfigure(encoding='utf8',errors='backslashreplace')
root=Path(__file__).resolve().parent
p=argparse.ArgumentParser();p.add_argument('--batch-dir',required=True);p.add_argument('--project-task',choices=['T1','T2','T3','T4','T5'],required=True);p.add_argument('--layout',choices=['L01','L02']);p.add_argument('--process-deadline',type=float,required=True);args=p.parse_args()
from process_deadline import require_owned_job
require_owned_job(allow_intermediate_parent=True)
batch=Path(args.batch_dir).resolve();project_tid=args.project_task
if batch.parent!=root or not batch.name.startswith('five_task_batch_'):raise RuntimeError('Invalid new batch directory')
authorization=json.loads((batch/'authorization.json').read_text('utf8'))
if authorization.get('authorized_by_user') is not True or authorization.get('max_attempts_each')!=1 or project_tid not in authorization.get('task_ids',[]) or authorization.get('model')!='gpt-6-astra' or authorization.get('reasoning_effort')!='medium':raise RuntimeError('Current five-task authorization missing')
if hashlib.sha256(Path(authorization['source_word']).read_bytes()).hexdigest()!=authorization['source_word_sha256']:raise RuntimeError('Task Word changed after authorization')
if not math.isfinite(args.process_deadline) or not time.monotonic()+3<args.process_deadline<=time.monotonic()+300:raise RuntimeError('Invalid shared deadline')
tid={'T1':'C01','T2':'C03','T3':'C08','T4':'C04','T5':'C05'}[project_tid]
paired=project_tid=='T4';followup=False
if paired != bool(args.layout):raise RuntimeError('Only T4 has layout variants')
out=batch/project_tid/('variants/'+args.layout) if paired else batch/project_tid
with (batch/('child_claim_'+project_tid+('_'+args.layout if paired else '')+'.json')).open('x',encoding='utf8') as handle:json.dump({'pid':os.getpid(),'run_dir':str(out),'claimed_unix':time.time()},handle)
class HandlingFinished(Exception):pass
'''
body=body.replace('followup_control_deadline=min(process_started+300,args.process_deadline-3) if followup else None','followup_control_deadline=args.process_deadline-3')
body=body.replace("if not paired and not followup:out=root/'formal_'/(tid+'_'+str(time.time_ns()))",'')
body=body.replace("if followup:summary.update(followup_verification=True,first_round=False,first_round_run_dir=first_entries[tid]['run_dir'],calibration_profile='loaded_plate_near_rim_quintic_v3')", "summary.update(project_task_id=project_tid,new_round=True,first_round=False,user_authorization_file=str(batch/'authorization.json'),start_location='human workstation D; outbound native-base motion is part of this trial')")
body=body.replace("if followup:summary.update(deadline_scope=", "summary.update(deadline_scope=")
body=body.replace("started=process_started if paired or followup else None",'started=process_started')
body=body.replace('from run_dialogue_case import perform_dialogue,dispatch_decision','from five_task_dialogue import perform_dialogue,memory_probe\n    from run_dialogue_case import dispatch_decision')
body=body.replace("if followup:audit.write('user_authorization.json',authorization)","audit.write('user_authorization.json',authorization)")
body=body.replace("if followup:sources+=['run_c09_followup.py','process_deadline.py']", "sources+=['five_task_execution.py','five_task_dialogue.py','run_five_task_asr.py','run_five_task_batch.py','five_task_blocked_interaction.py','process_deadline.py']")
old="rt=SceneRuntime(app,root.parent/'工位语音取物场景_IsaacSim51'/scene_name,plated_initial=tid in ['C09','C10'],filter_fixed_mount_overlap=True,preplated_centered=tid=='C09',preplated_x_offset_m=-.080 if tid=='C09' else -.075,contact_reports=tid in ['C08','C09'])"
new="rt=SceneRuntime(app,root.parent/'工位语音取物场景_IsaacSim51'/scene_name,dock=(-1.8,1.0),plated_initial=False,filter_fixed_mount_overlap=True,contact_reports=tid=='C08')"
assert old in body;body=body.replace(old,new)
body=body.replace('if paired or followup:rt.deadline=args.deadline if paired else followup_control_deadline','rt.deadline=followup_control_deadline')
body=body.replace('home=rt.move_world([2.3,1.42,.95]','home=rt.move_world([-1.8,1.3,.98]')
old="""    if not paired:
        entries.setdefault(tid,{}).update(run_dir=str(out),state='started',start_unix=time.time());registry.write_text(json.dumps(entries,ensure_ascii=False,indent=2),'utf8')
    started=process_started if paired or followup else time.monotonic();deadline=args.deadline if paired else (followup_control_deadline if followup else started+300);rt.deadline=deadline"""
assert old in body;body=body.replace(old,'    started=process_started;deadline=followup_control_deadline;rt.deadline=deadline')
old="    ids=None if tid in ['C02','C03','C08'] else [tid+'_01']"
body=body.replace(old,"    ids={'T1':['T1_01','T1_02'],'T2':['C02_01','C02_02','C03_02'],'T3':['C09_01'],'T4':['C04_01'],'T5':['C05_01']}[project_tid]")
old="""    if tid in ['C02','C08']:
        hri_ok=history[0]['model_decision']['status']=='needs_clarification' and history[0]['model_decision']['should_execute'] is False"""
body=body.replace(old,"""    if project_tid in ['T1','T2']:
        hri_ok=history[0]['model_decision']['status']=='needs_clarification' and history[0]['model_decision']['should_execute'] is False
    if project_tid=='T1':
        memory=memory_probe(client,bridge,audit,deadline,history);summary['ownership_memory_probe']=memory
        hri_ok=hri_ok and memory['passed'] and str(decision.get('target_color','')).lower() in ['blue','蓝','蓝色']""")
body=body.replace("if tid=='C03':hri_ok=('pink' in color or '粉' in color) and decision['revision']>history[0]['model_decision']['revision']","if tid=='C03':hri_ok=hri_ok and history[1]['model_decision']['status']=='ready' and history[1]['model_decision']['should_execute'] is True and str(history[1]['model_decision'].get('target_color','')).lower() in ['yellow','黄','黄色'] and ('pink' in color or '粉' in color) and decision['revision']>history[1]['model_decision']['revision']")
body=body.replace("from blocked_interaction import handle_blockage", "from five_task_blocked_interaction import handle_blockage")
body=body.replace("expected={'C02':'PenYellow'", "expected={'C01':'MugBlue','C02':'PenYellow'")
# Record real outbound travel before physical scoring/manipulation.
needle="    evaluator=MobileObjectEvaluator(rt,bridge,expected,"
idx=body.index(needle)
outbound='''    def outbound_frame():
        pixels=rt.front.get_rgba()
        if pixels is not None and len(pixels):writer.write(np.asarray(pixels,dtype=np.uint8)[:,:,:3][:,:,::-1].copy())
    outbound=PlanarNavigator(rt,deadline=deadline,frame_sink=outbound_frame,time_profile='quintic',target_acceleration_limit=.3)
    def outbound_tick():bridge.physics_steps+=1
    outbound.physics_hook=outbound_tick
    outbound_record={'stage':'D_to_S','started_wall_s':time.monotonic()-started,'initial_base_xy':outbound.xy().tolist()}
    summary['outbound_navigation']=outbound_record
    try:
        outbound_record['map']=outbound.build_map()
        route=outbound.plan([2.3,.80]);outbound_record['route']=route
        if route is None:raise RuntimeError('No safe outbound route after any requested human clearance')
        outbound_record['waypoints']=outbound.follow(route,speed=.4)
        outbound_record['docking']=outbound.move_to([2.3,1.12],speed=.25,check_map=True)
        outbound_record['completed']=True
    finally:
        outbound_record['trajectory']=outbound.trajectory;outbound_record['ended_wall_s']=time.monotonic()-started
        audit.write('outbound_navigation.json',outbound_record);outbound.stop()
    rt.sync_base();rt.point_front_at_table((2.3,1.6));rt.calibrate_wrist()
    for _ in range(6):bridge._tick(render=True)
'''
body=body[:idx]+outbound+body[idx:]
body=body.replace("summary['success']=bool(summary['dispatch_result'].get('completed'))", "summary['success']=bool(summary['dispatch_result'].get('completed') and summary.get('outbound_navigation',{}).get('completed'))")
body=body.replace("        loaded_plate=transport and 'PlateBlue' in carried", """        loaded_plate=transport and 'PlateBlue' in carried
        if project_tid=='T5':
            task=task.replace('For a circular rim, an image-top/image-bottom rim segment allows one finger inside and the other outside; an image-left/image-right rim segment requires a yaw rotation that is unavailable. ','')
            task+=' For this cup, grasp the cup BODY below its rim and avoid its handle; do not grip the rim. Use the current camera images to select the actual body grasp.'
            summary['cup_grasp_prompt_clarification']='T5 only: grasp cup body below rim and avoid handle; removed generic circular-rim guidance. Same controller and physical criteria.'""")
start=body.index('    if started is not None and not paired:\n')
end=body.index("    print('MOBILE_CASE_RESULT'",start)
body=body[:start]+body[end:]
body=body.replace("print('MOBILE_CASE_RESULT'", "print('FIVE_TASK_CHILD_RESULT'")
(ROOT/'five_task_execution.py').write_text(header+body,'utf8')
blocked=(ROOT/'blocked_interaction.py').read_text('utf8').replace("nav.plan([-1.8,1.0])","nav.plan([2.3,.80])")
(ROOT/'five_task_blocked_interaction.py').write_text(blocked,'utf8')
print('Generated guarded five-task execution and outbound blockage module')
