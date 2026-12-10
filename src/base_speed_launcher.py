"""Run one bounded base engineering trial, all outputs and temp files on D."""
import argparse,json,os,time
from pathlib import Path
from process_deadline import run_owned
ROOT=Path(__file__).resolve().parent
BASE=Path(r'D:\Robotics_CA3_IsaacSim')
p=argparse.ArgumentParser();p.add_argument('--batch',type=Path,required=True);p.add_argument('--mode',choices=['empty','cup','plate'],required=True);p.add_argument('--layout',default='L02');p.add_argument('--speed',type=float,required=True);p.add_argument('--acceleration',type=float,required=True);p.add_argument('--profile',default='continuous');p.add_argument('--reverse',action='store_true');a=p.parse_args()
batch=a.batch.resolve();batch.mkdir(parents=True,exist_ok=True)
out=batch/(a.mode+'_'+a.layout+'_'+a.profile+'_v'+str(a.speed)+'_a'+str(a.acceleration)+'_'+str(time.time_ns()))
temp=batch/'temp';temp.mkdir(exist_ok=True)
env=os.environ.copy();env.update(TEMP=str(temp),TMP=str(temp),OMNI_KIT_ACCEPT_EULA='YES',PYTHONUTF8='1')
deadline=time.monotonic()+300
cmd=[str(BASE/'venv/Scripts/python.exe'),'-X','utf8',str(ROOT/'base_speed_trials.py'),'--out',str(out),'--mode',a.mode,'--layout',a.layout,'--speed',str(a.speed),'--acceleration',str(a.acceleration),'--profile',a.profile,'--process-deadline',repr(deadline)]
if a.reverse:cmd+=['--reverse']
log=batch/(out.name+'.log')
with log.open('w',encoding='utf8') as f:watch=run_owned(cmd,deadline,stdout=f,stderr=f,env=env)
if out.exists():(out/'watchdog.json').write_text(json.dumps(watch,indent=2),'utf8')
print(json.dumps({'out':str(out),'log':str(log),'watchdog':watch},ensure_ascii=False))
