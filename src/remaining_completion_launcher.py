"""Own each long T3 child in an automatically cleaned Windows Job."""
import argparse,json,os,time
from pathlib import Path
from process_deadline import run_owned
ROOT=Path(__file__).resolve().parent
p=argparse.ArgumentParser();p.add_argument('--model',action='store_true');p.add_argument('--handle-grasp',action='store_true');p.add_argument('--moving-whiteboard',action='store_true');p.add_argument('--batch');p.add_argument('--resume-hri-from');p.add_argument('--task',default='T1');p.add_argument('--layout',default='L02');a=p.parse_args()
batch=Path(a.batch) if a.batch else Path(r'D:\Robotics_CA3_IsaacSim\remaining_tasks_completion_20261112');batch.mkdir(exist_ok=True);temp=batch/'temp';temp.mkdir(exist_ok=True)
out=batch/((a.task+'_'+a.layout+'_model_' if a.model else a.task+'_engineering_')+str(time.time_ns()));env=os.environ.copy();env.update(TEMP=str(temp),TMP=str(temp),OMNI_KIT_ACCEPT_EULA='YES',PYTHONUTF8='1',REMAINING_ASR_CACHE=str(batch/'asr_cache'))
deadline=time.monotonic()+3600;cmd=[r'D:\Robotics_CA3_IsaacSim\venv\Scripts\python.exe','-X','utf8',str(ROOT/'remaining_completion.py'),'--out',str(out),'--process-deadline',repr(deadline),'--task',a.task,'--layout',a.layout]
if a.model:cmd+=['--model']
if a.handle_grasp:cmd+=['--handle-grasp']
if a.moving_whiteboard:cmd+=['--moving-whiteboard']
if a.resume_hri_from:cmd+=['--resume-hri-from',a.resume_hri_from]
log=batch/(out.name+'.log');print('T3_START',out,flush=True)
with log.open('w',encoding='utf8') as f:watch=run_owned(cmd,deadline,stdout=f,stderr=f,env=env)
out.mkdir(exist_ok=True);(out/'watchdog.json').write_text(json.dumps(watch,indent=2),'utf8');print('T3_END',out,json.dumps(watch),flush=True)
