"""Own each long T3 child in an automatically cleaned Windows Job."""
import argparse,json,os,time
from pathlib import Path
from process_deadline import run_owned
ROOT=Path(__file__).resolve().parent
p=argparse.ArgumentParser();p.add_argument('--model',action='store_true');a=p.parse_args()
batch=Path(r'D:\Robotics_CA3_IsaacSim\t3_completion_20261112');batch.mkdir(exist_ok=True);temp=batch/'temp';temp.mkdir(exist_ok=True)
out=batch/(('model_' if a.model else 'engineering_')+str(time.time_ns()));env=os.environ.copy();env.update(TEMP=str(temp),TMP=str(temp),OMNI_KIT_ACCEPT_EULA='YES',PYTHONUTF8='1')
deadline=time.monotonic()+3600;cmd=[r'D:\Robotics_CA3_IsaacSim\venv\Scripts\python.exe','-X','utf8',str(ROOT/'t3_completion.py'),'--out',str(out),'--process-deadline',repr(deadline)]
if a.model:cmd+=['--model']
log=batch/(out.name+'.log');print('T3_START',out,flush=True)
with log.open('w',encoding='utf8') as f:watch=run_owned(cmd,deadline,stdout=f,stderr=f,env=env)
out.mkdir(exist_ok=True);(out/'watchdog.json').write_text(json.dumps(watch,indent=2),'utf8');print('T3_END',out,json.dumps(watch),flush=True)
