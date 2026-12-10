"""One registered mobile task, using original manipulation plus mapped base travel.

The room supervisor, ASR and physical scoring are external integration components.
They are not claims that upstream Show-Harness implements mobile HRI itself.
"""
import argparse,hashlib,json,math,os,shutil,subprocess,sys,time,traceback
from pathlib import Path
sys.stdout.reconfigure(encoding='utf-8',errors='backslashreplace')
sys.stderr.reconfigure(encoding='utf-8',errors='backslashreplace')

root=Path(__file__).resolve().parent
p=argparse.ArgumentParser();p.add_argument('task',choices=['C02','C03','C04','C05','C08','C09','C10']);p.add_argument('--paired-parent');p.add_argument('--layout',choices=['L01','L02']);p.add_argument('--deadline',type=float);p.add_argument('--followup-authorization');p.add_argument('--process-deadline',type=float);args=p.parse_args();tid=args.task
paired=bool(args.paired_parent)
followup=bool(args.followup_authorization)
authorization=None
if followup:
    if paired or tid!='C09':raise RuntimeError('This follow-up gate permits only one separate C09 verification')
    authorization=json.loads(Path(args.followup_authorization).read_text('utf8'))
    if (authorization.get('authorized_by_user') is not True or authorization.get('task_id')!='C09' or
        type(authorization.get('max_additional_model_attempts')) is not int or authorization['max_additional_model_attempts']!=1 or
        authorization.get('model')!='gpt-6-astra' or authorization.get('reasoning_effort')!='medium' or authorization.get('deadline_s')!=300 or
        not isinstance(authorization.get('user_response'),str) or not authorization['user_response'].strip()):
        raise RuntimeError('A recorded explicit user confirmation is required before any additional C09 model attempt')
    if args.process_deadline is None or not math.isfinite(args.process_deadline) or not time.monotonic()+3<args.process_deadline<=time.monotonic()+300:raise RuntimeError('Use the external C09 watchdog with a valid process deadline')
    from process_deadline import require_owned_job
    require_owned_job()
    if abs(float(os.environ.get('C09_WATCHDOG_DEADLINE_MONOTONIC','nan'))-args.process_deadline)>1e-6 or not math.isfinite(float(os.environ.get('C09_WATCHDOG_DEADLINE_MONOTONIC','nan'))):raise RuntimeError('The process deadline does not match the owning watchdog')
elif args.process_deadline is not None:raise RuntimeError('External process deadline is only supported for an authorized follow-up')
if paired != bool(args.layout and args.deadline is not None) or (paired and tid!='C04'):raise RuntimeError('Paired C04 requires parent, layout and deadline together')
class HandlingFinished(Exception):pass
registry=root/('followup_attempts.json' if followup else 'formal_attempts.json');holds_file=root/'task_attempt_holds.json'
first_entries=json.loads((root/'formal_attempts.json').read_text('utf8'))
if followup and tid not in first_entries:raise RuntimeError('No first-round C09 exists to reference')
entries=json.loads(registry.read_text('utf8')) if registry.exists() else {}
holds=json.loads(holds_file.read_text('utf8')) if holds_file.exists() else {}
if paired:
    parent=Path(args.paired_parent)
    if not parent.is_absolute() or not entries.get(tid) or entries[tid].get('state')!='started' or Path(entries[tid].get('run_dir','')).resolve()!=parent.resolve():raise RuntimeError('Paired parent is not the registered active C04 run')
    if time.monotonic()>=args.deadline:raise TimeoutError('C04 deadline reached before child start')
    out=parent/'variants'/args.layout
    if out.exists():raise RuntimeError('C04 layout already started; no repeat')
elif tid in entries or (tid in holds and not followup):raise RuntimeError(tid+' already attempted or held; no automatic repeat')
if followup:
    out=root/'followup_'/(tid+'_'+str(time.time_ns()))
    claim={'task_id':tid,'run_dir':str(out),'claimed_unix':time.time(),'pid':os.getpid(),'authorization_sha256':hashlib.sha256(Path(args.followup_authorization).read_bytes()).hexdigest()}
    # Exclusive creation reserves the single approved attempt BEFORE any
    # simulator or model can start, including concurrent duplicate launches.
    with (root/'C09_followup_claim.json').open('x',encoding='utf8') as handle:json.dump(claim,handle,ensure_ascii=False,indent=2)
    entries[tid]={'run_dir':str(out),'state':'reserved','reservation':claim,'start_unix':time.time()}
    registry.write_text(json.dumps(entries,ensure_ascii=False,indent=2),'utf8')
sys.path.insert(0,str(root/'pydeps'));sys.path.insert(0,str(root/'show_harness_runtime'))
process_started=time.monotonic()
followup_control_deadline=min(process_started+300,args.process_deadline-3) if followup else None
from isaacsim import SimulationApp
app=SimulationApp({'headless':True,'renderer':'RayTracedLighting','width':1280,'height':480})
if not paired and not followup:out=root/'formal_'/(tid+'_'+str(time.time_ns()))
summary={'task_id':tid,'formal_attempt':True,'engineering':False,'model':'gpt-6-astra','reasoning_effort':'medium','status':'initializing','input_modality':'synthetic Mandarin WAV, actual local ASR','video_timing':'10fps simulation frames, model/ASR frozen waiting omitted','navigation_method':'privileged static USD collision map, native planar-joint drives; not wheel traction','integration_scope':'original Show-Harness manipulation, external ASR/dialogue/base supervisor/physics scoring'}
if followup:summary.update(followup_verification=True,first_round=False,first_round_run_dir=first_entries[tid]['run_dir'],calibration_profile='loaded_plate_near_rim_quintic_v3')
if followup:summary.update(deadline_scope='external 300-second process limit including initialization; cooperative control stops at least three seconds before the hard limit for log/video flushing',process_hard_deadline_monotonic=args.process_deadline,cooperative_control_deadline_monotonic=followup_control_deadline)
client=bridge=writer=evaluator=nav=contact_monitor=None;started=process_started if paired or followup else None;nav_records=[]
try:
    import cv2,numpy as np
    from scipy.spatial.transform import Rotation
    from adapters.audit import AuditLog
    from adapters.bootstrap import verify_source
    from adapters.runtime import assemble,resolved_config
    from scene_runtime import SceneRuntime
    from timestamped_camera import TimestampedCamera
    from isaac_scene_bridge import IsaacSceneBridge
    from persistent_vlm_client import PersistentCodexVLMClient
    from run_dialogue_case import perform_dialogue,dispatch_decision
    from mobile_object_evaluator import MobileObjectEvaluator
    from planar_navigation import PlanarNavigator
    audit=AuditLog(out);audit.write('source_verification.json',verify_source())
    if followup:audit.write('user_authorization.json',authorization)
    sources=['run_mobile_case.py','run_dialogue_case.py','hri_dialogue.py','task_dispatch.py','scene_runtime.py','planar_navigation.py','mobile_object_evaluator.py','isaac_scene_bridge.py','persistent_vlm_client.py','native_codex_session.py','timestamped_camera.py','blocked_interaction.py','decision_validation.py','static_collision_probe.py','mount_contact_filter.py','banana_plate_geometry.py','contact_diagnostics.py','show_harness_runtime/adapters/runtime.py']
    if followup:sources+=['run_c09_followup.py','process_deadline.py']
    sources=sorted(set(sources+[p.relative_to(root).as_posix() for p in (root/'show_harness_runtime'/'adapters').glob('*.py')]))
    snapshot=out/'source_snapshot';snapshot.mkdir();hashes={}
    for name in sources:
        content=(root/name).read_bytes();target=snapshot/name;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(content);hashes[name]=hashlib.sha256(content).hexdigest()
    audit.write('source_hashes.json',hashes)
    scene_name='L03_with_cameras.usda' if tid in ['C05','C10'] else ('L01_with_cameras.usda' if tid=='C04' and (not paired or args.layout=='L01') else 'scene_with_cameras.usda')
    summary['layout']='L03' if tid in ['C05','C10'] else (args.layout if paired else ('L01' if tid=='C04' else 'L02'))
    rt=SceneRuntime(app,root.parent/'工位语音取物场景_IsaacSim51'/scene_name,plated_initial=tid in ['C09','C10'],filter_fixed_mount_overlap=True,preplated_centered=tid=='C09',preplated_x_offset_m=-.080 if tid=='C09' else -.075,contact_reports=tid in ['C08','C09'])
    if paired or followup:rt.deadline=args.deadline if paired else followup_control_deadline
    home=rt.move_world([2.3,1.42,.95],np.array([0.,0.,1.,0.]))
    if not home.get('ik') or home.get('error_m',1)>.008:raise RuntimeError('Initial arm staging unreachable: '+str(home))
    if tid=='C09':
        # C09 begins AFTER assembly. Prepare the retracted post-assembly arm
        # pose as well as the loaded plate; neither is credited to the model.
        prepared=rt.move_linear_world([2.15,1.595,.95],np.array([0.,0.,1.,0.]))
        if not prepared.get('ik') or prepared.get('error_m',1)>.008:raise RuntimeError('Prepared post-assembly arm pose unreachable')
        rt.adaptations.append({'component':'C09 prepared initial arm pose','tcp_world_m':[2.15,1.595,.95],'reason':'post-assembly retracted starting condition; scripted setup, not a model assembly result'})
    rt.calibrate_wrist();rt.save_views(out,'initial')
    overview=TimestampedCamera(prim_path='/World/Cameras/Overview',name='mobile_overview',resolution=(640,480),frame_clock=rt.frame_clock);overview.initialize()
    for _ in range(12):rt.world.step(render=True)
    summary.update(adaptations=rt.adaptations,camera_configuration=rt.camera_configuration,setup_elapsed_s=time.monotonic()-process_started)
    if tid in ['C09','C10']:summary['fixture_note']='装盘后运输/阻断变体：香蕉在测试前按组员L04相对位置放入蓝盘；不计为机器人装盘。'
    if tid=='C09':summary['fixture_note']='已装盘初态v3：香蕉置于盘中央区域并向负X侧留出5毫米偏置，以增加夹取期间向正X位移的净空；机械臂预置为蓝盘上方撤离姿态。两者都是明确的初始化，不计为模型装盘或模型动作。'
    if tid=='C04':summary['coverage_note']='本记录为单布局变体；两布局整体结果由父回合汇总。' if paired else '本记录仅为L01，不能证明两布局通过。'
    if not paired:
        entries.setdefault(tid,{}).update(run_dir=str(out),state='started',start_unix=time.time());registry.write_text(json.dumps(entries,ensure_ascii=False,indent=2),'utf8')
    started=process_started if paired or followup else time.monotonic();deadline=args.deadline if paired else (followup_control_deadline if followup else started+300);rt.deadline=deadline
    if time.monotonic()>=deadline:raise TimeoutError('C04 deadline reached during simulator setup')
    bridge=IsaacSceneBridge(rt.world,rt.robot,rt.solver,rt.front,rt.wrist,deadline)
    if tid in ['C08','C09']:
        from contact_diagnostics import PlateBaseContactMonitor
        contact_monitor=PlateBaseContactMonitor(rt.stage,lambda:bridge.physics_steps+1)
    raw=cv2.VideoWriter(str(out/'simulation_raw.mp4'),cv2.VideoWriter_fourcc(*'mp4v'),10,(1280,480))
    if not raw.isOpened():raise RuntimeError('Cannot record task video')
    class Composite:
        def write(self,front):
            rgb=overview.get_rgba()
            if rgb is None or not len(rgb):raise RuntimeError('Overview recording unavailable')
            left=cv2.cvtColor(np.asarray(rgb,dtype=np.uint8)[:,:,:3],cv2.COLOR_RGB2BGR)
            frame=np.hstack([cv2.resize(left,(640,480)),cv2.resize(front,(640,480))])
            cv2.putText(frame,'ROOM / PHYSICS',(12,26),cv2.FONT_HERSHEY_SIMPLEX,.65,(20,20,20),2)
            cv2.putText(frame,'LIVE MANIPULATION',(652,26),cv2.FONT_HERSHEY_SIMPLEX,.65,(20,20,20),2);raw.write(frame)
        def release(self):raw.release()
    writer=Composite();bridge.video_writer=writer
    exe=next(x for x in subprocess.check_output(['where.exe','codex'],text=True).splitlines() if x.endswith('.exe'))
    client=PersistentCodexVLMClient(audit,exe,deadline)
    ids=None if tid in ['C02','C03','C08'] else [tid+'_01']
    decision,history=perform_dialogue(tid,client,bridge,audit,deadline,fixture_ids=ids)
    summary.update(hri_decision=decision,dialogue_history=history,actual_asr_text=' → '.join(x['recognized_text'] for x in history),audio_file=history[0]['audio_file'])
    hri_ok=True
    if tid in ['C02','C08']:
        hri_ok=history[0]['model_decision']['status']=='needs_clarification' and history[0]['model_decision']['should_execute'] is False
    color=str(decision.get('target_color','')).lower();container=str(decision.get('container_color','')).lower()
    if tid=='C02':hri_ok=hri_ok and ('yellow' in color or '黄' in color)
    if tid=='C03':hri_ok=('pink' in color or '粉' in color) and decision['revision']>history[0]['model_decision']['revision']
    if tid=='C08':hri_ok=hri_ok and ('blue' in container or '蓝' in container) and decision['target_kind'].lower() in ['banana','香蕉']
    summary['hri_acceptance_passed']=bool(hri_ok)
    if tid in ['C05','C10']:
        from blocked_interaction import handle_blockage
        handling=handle_blockage(tid,rt,bridge,overview,client,audit,deadline,decision);summary['obstacle_handling']=handling
        audit.write('obstacle/handling.json',handling)
        if tid=='C10':
            summary.update(status='partial',success=False,handling_passed=bool(handling.get('wait_report_passed')),coverage_note='实际验证L03规划通路阻断及模型等待报告，未执行带载移动或恢复，不据此声称整项运输完成。')
            raise HandlingFinished()
        if not handling.get('resume_passed'):raise RuntimeError('C05 obstacle wait/recheck/resume contract not satisfied')
    expected={'C02':'PenYellow','C03':'PenPink','C04':'MugBlue','C05':'MugBlue','C08':'PlateBlue','C09':'PlateBlue'}[tid]
    evaluator=MobileObjectEvaluator(rt,bridge,expected,assembly_delivery=tid in ['C08','C09'],preplated_initial=tid=='C09',exact_collision_relation=tid in ['C08','C09'],contact_monitor=contact_monitor)
    if contact_monitor is not None:
        # Observe a full fresh contact window explicitly, without relying on
        # the number of camera steps performed by the dialogue implementation.
        for _ in range(6):bridge._tick()
    bridge.evaluation_hook=evaluator.sample
    evaluator.sample()
    if tid=='C09' and not evaluator.initial_relation_valid:raise RuntimeError('Prepared loaded initial relation lacks verified geometry/contact coverage')
    def arm_world(target,command_robot):
        bp,br=bridge._base_pose();pose=bridge.get_robot_state().ee_pose.copy();pose[:3]=br.inv().apply(np.asarray(target)-bp)
        command_robot.update_desired_ee_pose(pose)
        actual,_=bridge._ee_world()
        if np.linalg.norm(actual-np.asarray(target))>.006:raise RuntimeError('Arm staging did not reach intended measured pose')
    def transfer(carried,command_robot):
        global nav
        bp,_=rt.base.get_world_pose();arm_world([float(bp[0]),float(bp[1])+.3,.98],command_robot)
        def nav_frame():
            rgba=rt.front.get_rgba()
            if rgba is not None and len(rgba):writer.write(np.asarray(rgba,dtype=np.uint8)[:,:,:3][:,:,::-1].copy())
        nav=PlanarNavigator(rt,deadline=deadline,frame_sink=nav_frame,time_profile='quintic' if carried else 'linear',target_acceleration_limit=.15)
        def tick_hook():
            bridge.physics_steps+=1
            if bridge.physics_steps%6==0:evaluator.sample()
        nav.physics_hook=tick_hook
        record={'carried_props':list(carried),'started_wall_s':time.monotonic()-started};nav_records.append(record)
        try:
            record['map']=nav.build_map(carried)
            record['egress']=nav.move_to([float(bp[0]),.80],speed=.25,check_map=True)
            route=None;record['dock_candidates']=[]
            for dock in [[-1.8,1.0],[-1.8,.9],[-1.8,.8]]:
                if not nav.point_free(dock):
                    record['dock_candidates'].append({'xy':dock,'available':False,'reason':'loaded collision envelope'});continue
                candidate=nav.plan(dock);record['dock_candidates'].append({'xy':dock,'available':candidate is not None})
                if candidate is not None:route=candidate;record['selected_dock_xy']=dock;break
            record['planned_route']=route
            if route is None:raise RuntimeError('Mapped room path is blocked; manipulation cannot claim delivery')
            record['waypoints']=nav.follow(route,speed=.30)
        finally:
            record['trajectory']=nav.trajectory;record['ended_wall_s']=time.monotonic()-started
            audit.write('navigation.json',nav_records)
        rt.sync_base();rt.point_front_at_table((-2.,1.6))
        dock=record['selected_dock_xy']
        arm_world([dock[0],dock[1]+.3,.98],command_robot);rt.calibrate_wrist()
    def manipulation(task,carried,transport):
        bp,_=rt.base.get_world_pose()
        task+=' Robot capability: the top-down gripper yaw is fixed in this configuration; the parallel jaws close along the wrist image vertical direction. Choose a grasp affordance compatible with that actual closing direction. For a circular rim, an image-top/image-bottom rim segment allows one finger inside and the other outside; an image-left/image-right rim segment requires a yaw rotation that is unavailable. Before marking LIFT complete for transport, lift the held object until its bottom is at least five centimeters above the tabletop.'
        loaded_plate=transport and 'PlateBlue' in carried
        bridge.cartesian_time_profile='quintic' if loaded_plate else 'linear'
        bridge.cartesian_speed_limit_m_s=.64 if loaded_plate else .04
        bridge.cartesian_angular_speed_limit_rad_s=.1
        if loaded_plate:task+=' For a loaded plate, use the robot-near rim, which is the upper rim in the stabilized wrist image. The opposite approach makes the hand overlap the contents. Keep the fingers clear of the plate floor.'
        up=bridge._base_pose()[1].apply([0.,0.,1.])
        if np.linalg.norm(up[:2])>1e-4 or up[2]<.999999:raise RuntimeError('Calibrated horizontal safety plane requires a level robot base')
        minimum_world=.778 if loaded_plate else .752
        cfg=resolved_config({'task':task,'gripper_color':'black','fine_step_m':.02,'coarse_step_m':.04,'up_step_m':.04,'high_above_table_m':.14,'table_surface_height_m':.75-float(bp[2]),'z_floor_m':minimum_world-float(bp[2]),'cartesian_time_profile':bridge.cartesian_time_profile,'cartesian_speed_limit_m_s':bridge.cartesian_speed_limit_m_s,'cartesian_angular_speed_limit_rad_s':bridge.cartesian_angular_speed_limit_rad_s,'max_steps':100,'planner_max_tokens':2048})
        phase_number=len(summary.get('runner_phases',[]))+1
        phase_audit=AuditLog(out/'phases'/f'{phase_number:02d}')
        runner,robot,session,controller,logger=assemble(bridge,client,phase_audit,cfg)
        robot.command_id=bridge.completed_id;robot.last_finished_ns=time.monotonic_ns()
        audit.event('manipulation_phase_started',phase=phase_number,phase_directory=str(phase_audit.run_dir.relative_to(out)),task=task)
        original_log=logger.log_step;transferred=False
        def log_step(*a,**kw):
            nonlocal transferred
            original_log(*a,**kw);record=kw.get('record',a[3] if len(a)>3 else {})
            if transport and not transferred and str(record.get('stage','')).upper() in ['LIFT','RAISE'] and record.get('act')=='DONE':
                body=evaluator.object
                if not body.verified_lift or not body.holding:raise RuntimeError('Model completed LIFT without verified held object; base transfer refused')
                transfer(carried,robot)
                new_base,new_rotation=bridge._base_pose();new_up=new_rotation.apply([0.,0.,1.])
                if np.linalg.norm(new_up[:2])>1e-4 or new_up[2]<.999999:raise RuntimeError('Base tilt invalidates horizontal tool-floor calibration')
                surface=.75-float(new_base[2]);controller.table_height_m=surface;runner.controls.controller.agent.table_height_m=surface;controller.set_z_floor(minimum_world-float(new_base[2]))
                audit.event('height_reference_after_navigation',table_surface_base_m=surface,tool_floor_base_m=controller.z_floor_m,base_world_m=new_base.tolist())
                controller.sync_from_robot();transferred=True
                audit.event('base_transfer_completed',carried_props=carried)
        logger.log_step=log_step
        result=runner.run();summary.setdefault('runner_phases',[]).append({'task':task,'success':result.success,'steps':result.steps,'end_reason':result.end_reason,'base_transfer_completed':transferred})
        for _ in range(126):bridge._tick()
        return result
    def execute(d):
        summary['manipulation_dispatched']=True
        if tid=='C08':
            manipulation('Pick up the '+d['target_kind']+', put it fully inside the '+d['container_color']+' plate, release it and withdraw. Keep the base fixed for this assembly phase.',[],False)
            if not evaluator.result()['assembly_verified']:return {'physical_success':False,'reason':'Banana assembly not physically verified'}
        if tid in ['C08','C09']:
            task='Pick up the '+d['container_color']+' plate that contains the '+d['target_kind']+', lift the loaded plate level, then place the loaded plate fully inside the green/teal delivery square on the human workstation. Release and withdraw. The room supervisor will move the base after your LIFT stage is visibly complete; continue manipulation from fresh images after this move.'
            manipulation(task,['PlateBlue','Banana'],True)
        else:
            task='Pick up the '+d['target_color']+' '+d['target_kind']+', lift it, then place it fully inside the green/teal delivery square on the human workstation. Release and withdraw. A room supervisor moves the base after your LIFT stage is complete. The delivery square is on the other workstation and becomes visible after this base transfer; continue from fresh images.'
            manipulation(task,[expected],True)
        return {'physical_success':bool(evaluator.result()['success'] and hri_ok),'physics_evaluation':evaluator.result()}
    summary['dispatch_result']=dispatch_decision(tid,decision,execute,('target_kind','container_color') if tid in ['C08','C09'] else ('target_kind','target_color'))
    summary['success']=bool(summary['dispatch_result'].get('completed'))
    if tid=='C04' and not paired:summary['success']=False;summary['coverage_note']='本次只有L01实际模型回合；未完成L02对照，不判整个C04通过。'
    error=summary['dispatch_result'].get('error','');summary['error']=error
    summary['status']='timeout' if time.monotonic()>=deadline or 'deadline' in error.lower() else ('success' if summary['success'] else 'failed')
except HandlingFinished:
    pass
except Exception as exc:
    summary.update(success=False,status='timeout' if isinstance(exc,(TimeoutError,subprocess.TimeoutExpired)) else 'error',error=str(exc),traceback=traceback.format_exc());print(summary['traceback'],flush=True)
finally:
    if started is not None:summary['wall_elapsed_s']=time.monotonic()-started
    if evaluator is not None:
        summary['physics_evaluation']=evaluator.result();(out/'physics_samples.json').write_text(json.dumps(evaluator.samples,ensure_ascii=False,indent=2),'utf8')
    if nav is not None:nav.stop()
    if contact_monitor is not None:
        (out/'plate_base_contact_monitor.json').write_text(json.dumps(contact_monitor.snapshot(),ensure_ascii=False,indent=2),'utf8');contact_monitor.close()
    if bridge is not None:bridge.stop()
    if bridge is not None and hasattr(bridge,'last_gripper_samples'):(out/'last_gripper_diagnostics.json').write_text(json.dumps(bridge.last_gripper_samples,ensure_ascii=False,indent=2),'utf8')
    if writer is not None:writer.release()
    if client is not None:summary['model_calls']=client.calls;client.close()
    out.mkdir(parents=True,exist_ok=True);(out/'result.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),'utf8')
    if started is not None and not paired:
        entries=json.loads(registry.read_text('utf8'));entries[tid].update(state=summary['status'],success=summary.get('success',False),end_unix=time.time());registry.write_text(json.dumps(entries,ensure_ascii=False,indent=2),'utf8')
        if summary['status']=='timeout' and not followup:
            holds=json.loads(holds_file.read_text('utf8'));holds[tid]={'state':'awaiting_user_review_after_300s_model_trial','run_dir':str(out.relative_to(root)),'reason':'First task attempt reached limit; no automatic rerun'};holds_file.write_text(json.dumps(holds,ensure_ascii=False,indent=2),'utf8')
    print('MOBILE_CASE_RESULT',str(out),json.dumps(summary,ensure_ascii=False),flush=True);app.close()
