"""Actual unchanged Show-Harness runner + native scene + Codex VLM transport.

--engineering is excluded from formal first-attempt counts. Without it, create a
write-once task registry entry before the task begins. Every outcome keeps media.
"""
import argparse,json,time,sys,traceback,subprocess
from pathlib import Path
parser=argparse.ArgumentParser();parser.add_argument('--task-id',default='C07');parser.add_argument('--engineering',action='store_true');args=parser.parse_args()
root=Path(__file__).resolve().parent
holds=root/'task_attempt_holds.json'
if holds.exists() and args.task_id in json.loads(holds.read_text('utf8')):
    raise RuntimeError('This task is held after a timed-out actual model trial; wait for user review before another model run: '+args.task_id)
sys.path.insert(0,str(root/'pydeps'));sys.path.insert(0,str(root/'show_harness_runtime'))
from isaacsim import SimulationApp
app=SimulationApp({'headless':True,'renderer':'RayTracedLighting','width':640,'height':480})
run_dir=root/('model_engineering_' if args.engineering else 'formal_')/(args.task_id+'_'+str(time.time_ns()))
summary={'task_id':args.task_id,'engineering':args.engineering,'formal_attempt':not args.engineering,'model':'gpt-6-astra','reasoning_effort':'medium','status':'initializing'}
writer=None;bridge=None;client=None
try:
    import numpy as np,cv2
    from pxr import UsdGeom
    from isaacsim.core.prims import SingleXFormPrim
    from adapters.audit import AuditLog
    from adapters.bootstrap import verify_source
    from adapters.service import run_local_task
    from isaac_scene_bridge import IsaacSceneBridge
    from persistent_vlm_client import PersistentCodexVLMClient as CodexVLMClient
    from physical_evaluator import BananaPlateEvaluator
    from scene_runtime import SceneRuntime
    audit=AuditLog(run_dir)
    audit.write('source_verification.json',verify_source())
    rt=SceneRuntime(app,root.parent/'工位语音取物场景_IsaacSim51'/'scene_with_cameras.usda')
    summary['adaptations']=rt.adaptations
    home=rt.move_world([2.45,1.55,.90],np.array([0.,0.,1.,0.]))
    if not home.get('ik') or home.get('error_m',1)>.006:raise RuntimeError('Home pose could not be reached: '+str(home))
    rt.calibrate_wrist();rt.save_views(run_dir,'initial')
    summary['camera_configuration']=rt.camera_configuration
    banana=SingleXFormPrim('/World/Props/Banana');plate=SingleXFormPrim('/World/Props/PlateBlue')
    initial_banana,_=banana.get_world_pose();initial_plate,_=plate.get_world_pose()
    summary['initial_banana_origin']=initial_banana.tolist();summary['initial_plate_origin']=initial_plate.tolist()
    task='Pick up the yellow banana, put it inside the blue plate, release it and retreat. Keep the blue plate on this table. Do not use the white plate.'
    if args.task_id!='C07':raise ValueError('Only C07 physical episode is wired; other task adapters must be implemented before testing')
    if not args.engineering:
        registry=root/'formal_attempts.json'
        existing=json.loads(registry.read_text('utf8')) if registry.exists() else {}
        if args.task_id in existing:raise RuntimeError('A formal first attempt already exists; user permission is required for another attempt')
        existing[args.task_id]={'run_dir':str(run_dir),'state':'started','start_unix':time.time()}
        registry.write_text(json.dumps(existing,ensure_ascii=False,indent=2),'utf8')
    started=time.monotonic();deadline=started+300
    writer=cv2.VideoWriter(str(run_dir/'simulation_raw.mp4'),cv2.VideoWriter_fourcc(*'mp4v'),10,(640,480))
    if not writer.isOpened():raise RuntimeError('Cannot create video')
    bridge=IsaacSceneBridge(rt.world,rt.robot,rt.solver,rt.front,rt.wrist,deadline=deadline)
    bridge.video_writer=writer
    evaluator=BananaPlateEvaluator(rt,bridge)
    bridge.evaluation_hook=evaluator.sample
    codex_paths=subprocess.check_output(['where.exe','codex'],text=True).splitlines()
    exe=next((p for p in codex_paths if p.endswith('.exe')),None)
    if not exe:raise RuntimeError('Native Codex executable unavailable')
    client=CodexVLMClient(audit,exe,deadline)
    base_pos,_=rt.base.get_world_pose()
    overrides={'z_floor_m':.75-float(base_pos[2])+.002,'gripper_color':'white','max_steps':80,'planner_max_tokens':2048}
    summary['task']=task;summary['wall_clock_limit_s']=300
    audit.write('episode_setup.json',summary)
    try:
        result=run_local_task(bridge=bridge,client=client,run_dir=run_dir,task=task,overrides=overrides,audit=audit)
        summary['runner']=result;summary['status']='runner_finished'
    except TimeoutError as exc:
        summary['status']='timeout';summary['error']=str(exc)
    except Exception as exc:
        summary['status']='error';summary['error']=str(exc);summary['traceback']=traceback.format_exc()
    summary['wall_elapsed_s']=time.monotonic()-started;summary['model_calls']=client.calls
    # Evaluation-only simulator truth: this data never enters model prompts.
    for i in range(120):
        rt.world.step(render=i%6==0);bridge.physics_steps+=1
        if i%6==5:evaluator.sample()
        if i%6==0:
            frame=rt.front.get_rgba()
            if frame is not None and len(frame):writer.write(np.asarray(frame,dtype=np.uint8)[:,:,:3][:,:,::-1].copy())
    rt.save_views(run_dir,'final')
    cache=UsdGeom.BBoxCache(0,[UsdGeom.Tokens.default_,UsdGeom.Tokens.render])
    bb=cache.ComputeWorldBound(rt.stage.GetPrimAtPath('/World/Props/Banana')).ComputeAlignedRange()
    lo=np.array(bb.GetMin());hi=np.array(bb.GetMax());pp,_=plate.get_world_pose()
    corners=np.array([[x,y] for x in [lo[0],hi[0]] for y in [lo[1],hi[1]]])
    radial=float(np.max(np.linalg.norm(corners-pp[:2],axis=1)))
    state=bridge.get_robot_state();eepos,_=rt.solver.compute_end_effector_pose()
    in_plate=radial<=.12 and .749<=float(lo[2])<=.79
    withdrawn=float(eepos[2]-hi[2])>=.06
    summary['physics_evaluation']=evaluator.result()
    summary['success']=bool(summary['physics_evaluation']['success'] and summary['status']=='runner_finished' and summary['wall_elapsed_s']<=300)
    audit.write('physics_samples.json',evaluator.samples)
    if not args.engineering:
        existing=json.loads(registry.read_text('utf8'));existing[args.task_id].update(state=summary['status'],end_unix=time.time(),success=summary['physics_evaluation']['success']);registry.write_text(json.dumps(existing,ensure_ascii=False,indent=2),'utf8')
except Exception as exc:
    summary.update(status='setup_error',error=str(exc),traceback=traceback.format_exc());print(summary['traceback'],flush=True)
finally:
    if client is not None:client.close()
    if writer is not None:writer.release()
    run_dir.mkdir(parents=True,exist_ok=True)
    if not args.engineering:
        registry=root/'formal_attempts.json'
        if registry.exists():
            entries=json.loads(registry.read_text('utf8'))
            if args.task_id in entries and entries[args.task_id].get('run_dir')==str(run_dir):
                entries[args.task_id].update(state=summary['status'],end_unix=time.time(),success=summary.get('success',False))
                registry.write_text(json.dumps(entries,ensure_ascii=False,indent=2),'utf8')
    (run_dir/'result.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),'utf8')
    print('EPISODE_RESULT',str(run_dir),json.dumps(summary,ensure_ascii=False),flush=True)
    app.close()
