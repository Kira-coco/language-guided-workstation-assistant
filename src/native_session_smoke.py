import json,subprocess,time,sys
from pathlib import Path
from native_codex_session import NativeCodexSession
root=Path(__file__).resolve().parent;out=root/('native_session_check_'+str(time.time_ns()));out.mkdir()
exe=next(p for p in subprocess.check_output(['where.exe','codex'],text=True).splitlines() if p.endswith('.exe'))
profile='You are a robot vision-language inference component. Use only the supplied current images, task, robot state and action vocabulary to answer the current request in its required format. Never invent completed actions. Physical execution and success are checked externally. Do not invoke tools or read files. Preserve safety constraints and indicate uncertainty when the request permits it.' if '--robot-profile' in sys.argv else None
overrides={'skills.max_context_tokens':512} if '--small-catalog' in sys.argv else None
session=None;result={'calls':[],'custom_inference_base_instructions':profile}
try:
    start=time.monotonic();session=NativeCodexSession(exe,root,out);result['initialization_s']=time.monotonic()-start
    for word in ['STOP','HOLD']:
        start=time.monotonic();answer,usage,metadata=session.complete('Robot VLM transport engineering check only. Reply exactly '+word+'. Do not use tools.',[],time.monotonic()+60,out/(word+'_events.jsonl'),base_instructions=profile,config_overrides=overrides)
        result['calls'].append({'requested':word,'answer':answer,'elapsed_s':time.monotonic()-start,'usage':usage,'effective_config':metadata})
except Exception as e:result['error']=str(e)
finally:
    if session:session.close()
    (out/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf8');print(json.dumps(result,ensure_ascii=False),flush=True)
