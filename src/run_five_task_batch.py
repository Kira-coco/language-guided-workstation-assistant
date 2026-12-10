"""One newly authorized five-task round, with one 300s owned process job per task."""
import argparse,hashlib,json,os,shutil,sys,time,traceback
from pathlib import Path
from process_deadline import run_owned
ROOT=Path(__file__).resolve().parent
SIMPY=r'D:\Robotics_CA3_IsaacSim\venv\Scripts\python.exe'
AUTH=ROOT/'五任务新一轮授权.json'

def save(path,value):Path(path).write_text(json.dumps(value,ensure_ascii=False,indent=2),'utf8')
def main():
    p=argparse.ArgumentParser();p.add_argument('--batch',type=Path);p.add_argument('--prepare-only',action='store_true');a=p.parse_args()
    auth=json.loads(AUTH.read_text('utf8'))
    if auth.get('authorized_by_user') is not True or auth.get('task_ids')!=['T1','T2','T3','T4','T5'] or auth.get('max_attempts_each')!=1 or auth.get('deadline_s_per_task')!=300:raise RuntimeError('New five-task authorization required')
    if auth.get('model')!='gpt-6-astra' or auth.get('reasoning_effort')!='medium':raise RuntimeError('Wrong model profile')
    if hashlib.sha256(Path(auth['source_word']).read_bytes()).hexdigest()!=auth['source_word_sha256']:raise RuntimeError('Authorized Word changed')
    claim=ROOT/'five_task_batch_authorization_claim.json'
    if a.batch:
        batch=a.batch.resolve();known=json.loads(claim.read_text('utf8'))
        if Path(known['batch_dir']).resolve()!=batch or batch.parent!=ROOT:raise RuntimeError('Batch does not match reserved authorization')
        manifest=json.loads((batch/'manifest.json').read_text('utf8'))
    else:
        batch=ROOT/('five_task_batch_'+str(time.time_ns()))
        with claim.open('x',encoding='utf8') as handle:json.dump({'batch_dir':str(batch),'authorization_sha256':hashlib.sha256(AUTH.read_bytes()).hexdigest(),'reserved_unix':time.time()},handle,ensure_ascii=False,indent=2)
        batch.mkdir();shutil.copyfile(AUTH,batch/'authorization.json');shutil.copyfile(auth['source_word'],batch/'task_description.docx')
        manifest={'batch_id':batch.name,'created_unix':time.time(),'source_word':auth['source_word'],'model':auth['model'],'reasoning_effort':auth['reasoning_effort'],'max_attempts_each':1,'deadline_s_per_task':300,'tasks':{tid:{'name':name,'run_dir':str(batch/tid),'state':'not_started'} for tid,name in zip(auth['task_ids'],auth['task_names'])}}
        save(batch/'manifest.json',manifest)
    print('FIVE_TASK_BATCH',batch,flush=True)
    if a.prepare_only:return
    for tid in auth['task_ids']:
        item=manifest['tasks'][tid]
        if item['state']!='not_started':continue
        if item.pop('bootstrap_failure_before_simulator_or_model',False):item['historical_bootstrap_failure_archived']=True
        with (batch/('task_claim_'+tid+'.json')).open('x',encoding='utf8') as handle:json.dump({'task_id':tid,'started_unix':time.time(),'max_attempts':1},handle)
        start=time.monotonic();hard=start+300;item.update(state='started',started_unix=time.time());save(batch/'manifest.json',manifest)
        layouts=['L01','L02'] if tid=='T4' else [None]
        variants=[]
        for layout in layouts:
            out=batch/tid/'variants'/layout if layout else batch/tid
            if hard-time.monotonic()<=4:
                out.mkdir(parents=True,exist_ok=True);res={'project_task_id':tid,'layout':layout,'status':'not_tested','success':False,'reason':'The shared 300-second parent deadline was exhausted by the previous layout','model_calls':0};save(out/'result.json',res);variants.append(res);continue
            cmd=[SIMPY,'-X','utf8',str(ROOT/'five_task_execution.py'),'--batch-dir',str(batch),'--project-task',tid,'--process-deadline',repr(hard)]
            if layout:cmd+=['--layout',layout]
            logfile=batch/(tid+('_'+layout if layout else '')+'.log')
            env=os.environ.copy();env.update(OMNI_KIT_ACCEPT_EULA='YES',PYTHONUTF8='1')
            print('FIVE_TASK_START',tid,layout or '',flush=True)
            try:
                with logfile.open('w',encoding='utf8') as log:watch=run_owned(cmd,hard,stdout=log,stderr=log,env=env)
            except Exception as exc:
                watch={'timed_out':False,'launch_error':repr(exc),'traceback':traceback.format_exc()}
            out.mkdir(parents=True,exist_ok=True);save(out/'process_watchdog.json',watch)
            if (out/'result.json').is_file():res=json.loads((out/'result.json').read_text('utf8'))
            else:
                calls=list((out/'codex_calls').glob('[0-9]*')) if (out/'codex_calls').is_dir() else []
                initialized=(out/'source_verification.json').is_file()
                state='timeout' if watch.get('timed_out') else ('runtime_crash' if initialized else 'initialization_error')
                res={'project_task_id':tid,'layout':layout,'status':state,'success':False,'error':'Child did not produce a final result; see watchdog and raw log','model_calls':len(calls) if initialized else None,'physical_evaluation_unavailable':True,'video_may_be_unflushed':True};save(out/'result.json',res)
            variants.append(res)
            print('FIVE_TASK_END',tid,layout or '',res.get('status'),res.get('model_calls'),flush=True)
        if tid=='T4':
            res={'project_task_id':tid,'task_id':'T4','status':'success' if all(x.get('success') is True for x in variants) else ('timeout' if any(x.get('status') in ['timeout','not_tested'] for x in variants) else 'failed'),'success':all(x.get('success') is True for x in variants),'wall_elapsed_s':time.monotonic()-start,'model_calls':sum(x.get('model_calls') or 0 for x in variants),'shared_deadline_s':300,'variants':{'L01':{'run_dir':str(batch/tid/'variants'/'L01'),'status':variants[0].get('status'),'success':variants[0].get('success')},'L02':{'run_dir':str(batch/tid/'variants'/'L02'),'status':variants[1].get('status'),'success':variants[1].get('success')}},'both_layouts_actually_tested':all(x.get('status')!='not_tested' and x.get('model_calls') is not None for x in variants),'both_layouts_delivered':all(x.get('success') is True for x in variants)}
            save(batch/tid/'result.json',res)
        item.update(state=res['status'],success=res.get('success',False),ended_unix=time.time(),parent_wall_elapsed_s=time.monotonic()-start)
        save(batch/'manifest.json',manifest)
    manifest['finished_unix']=time.time();save(batch/'manifest.json',manifest)
    print('FIVE_TASK_BATCH_FINISHED',batch,flush=True)
if __name__=='__main__':main()
