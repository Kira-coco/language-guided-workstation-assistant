"""Sequential GPU ownership: stop immediately on any unfinished physical case."""
from pathlib import Path
import json,subprocess,sys,time
ROOT=Path(__file__).resolve().parent
batch=Path(r'D:\Robotics_CA3_IsaacSim\remaining_tasks_completion_20261112')
for case in sys.argv[1:]:
 task,layout=case.split(':');before={p.name for p in batch.glob(task+'_'+layout+'_model_*')}
 print('CASE_START',case,flush=True)
 result=subprocess.run([sys.executable,str(ROOT/'remaining_completion_launcher.py'),'--task',task,'--layout',layout,'--model'])
 new=sorted(p for p in batch.glob(task+'_'+layout+'_model_*') if p.is_dir() and p.name not in before)
 data=json.loads((new[-1]/'result.json').read_text('utf8')) if new and (new[-1]/'result.json').exists() else {}
 print('CASE_END',case,data.get('success'),data.get('status'),str(new[-1]) if new else '',flush=True)
 if result.returncode or data.get('success') is not True:break
