"""Run only the three remaining revised mug cases, with one GPU owner."""
import json,subprocess,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parent;batch=Path(r'D:\Robotics_CA3_IsaacSim\handle_grasp_revision_20261112');prior=Path(r'D:\Robotics_CA3_IsaacSim\remaining_tasks_completion_20261112')
cases=[('T4','L01','T4_L01_model_1794453239549097100',False),('T4','L02','T4_L02_model_1794453348105275800',False),('T5','L02','T5_L02_model_1794453468545297700',True)]
for task,layout,source,dynamic in cases:
 before={p.name for p in batch.glob(task+'_'+layout+'_model_*')};cmd=[sys.executable,str(ROOT/'remaining_completion_launcher.py'),'--task',task,'--layout',layout,'--model','--handle-grasp','--batch',str(batch),'--resume-hri-from',str(prior/source)]
 if dynamic:cmd+=['--moving-whiteboard']
 print('HANDLE_CASE_START',task,layout,flush=True);completed=subprocess.run(cmd)
 new=sorted(p for p in batch.glob(task+'_'+layout+'_model_*') if p.is_dir() and p.name not in before);data=json.loads((new[-1]/'result.json').read_text('utf8')) if new and (new[-1]/'result.json').exists() else {}
 print('HANDLE_CASE_END',task,layout,data.get('success'),data.get('status'),str(new[-1]) if new else '',flush=True)
 if completed.returncode or data.get('success') is not True:break
