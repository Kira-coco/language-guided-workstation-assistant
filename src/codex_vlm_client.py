"""Experimental Codex CLI transport for Show-Harness; no API key required.

Each call starts a Codex process, so startup context and latency can be high.
This changes the model transport and is not an unchanged paper reproduction.
"""
import base64, json, subprocess, time, re
from pathlib import Path
from adapters.bootstrap import activate
activate()
from core.vlm.vlm_client import VLMClient

class CodexVLMClient(VLMClient):
    def __init__(self, audit, codex_exe, deadline_monotonic):
        super().__init__(base_url='https://unused.invalid',model='gpt-6-astra',api_key='unused',timeout_s=60,max_tokens=1024,temperature=1,provider='openai',reasoning_effort='medium',max_retries=0)
        self.audit=audit; self.codex_exe=str(codex_exe); self.deadline=deadline_monotonic; self.calls=0

    def _post_chat(self,payload):
        remaining=self.deadline-time.monotonic()
        if remaining<=0: raise TimeoutError('Task exceeded the 300-second wall-clock limit')
        self.calls+=1; call_dir=Path(self.audit.run_dir)/'codex_calls'/f'{self.calls:03d}'
        call_dir.mkdir(parents=True,exist_ok=False)
        prompt=[]; images=[]
        for msg in payload.get('messages',[]):
            prompt.append('ROLE: '+msg.get('role','user'))
            contents=msg.get('content','')
            if isinstance(contents,str): prompt.append(contents); continue
            for part in contents:
                if part.get('type')=='text': prompt.append(part.get('text',''))
                elif part.get('type')=='image_url':
                    url=part.get('image_url',{}).get('url','')
                    if not url.startswith('data:image/') or ';base64,' not in url: raise ValueError('Only inline camera images are supported')
                    header,encoded=url.split(';base64,',1)
                    ext='.png' if 'png' in header else '.jpg'
                    path=call_dir/f'image_{len(images)+1}{ext}'
                    path.write_bytes(base64.b64decode(encoded,validate=True));images.append(path)
        text='\n'.join(prompt)+'\nReturn only the answer requested above. Do not use tools.\n'
        (call_dir/'prompt.txt').write_text(text,encoding='utf-8')
        out=call_dir/'answer.txt'
        cmd=[self.codex_exe,'exec','-m','gpt-6-astra','-c','model_reasoning_effort="medium"','--skip-git-repo-check','--ephemeral','--json','--sandbox','read-only','-o',str(out)]
        for path in images:cmd.extend(['-i',str(path)])
        cmd.append('-')
        start=time.monotonic()
        print('MODEL_CALL',self.calls,'remaining_s',round(remaining,1),flush=True)
        try:
            proc=subprocess.run(cmd,input=text,encoding='utf-8',errors='replace',capture_output=True,timeout=max(0.1,remaining),check=False)
        except subprocess.TimeoutExpired:
            self.audit.event('codex_timeout',call_id=self.calls,elapsed_s=time.monotonic()-start)
            raise TimeoutError('Task exceeded the 300-second wall-clock limit')
        (call_dir/'stderr.log').write_text(proc.stderr,encoding='utf-8')
        (call_dir/'events.jsonl').write_text(proc.stdout,encoding='utf-8')
        if proc.returncode or not out.exists(): raise RuntimeError(f'Codex inference failed (exit {proc.returncode}); see {call_dir}')
        answer=out.read_text('utf-8').strip()
        if not answer:raise RuntimeError('Codex returned an empty answer')
        match=re.search(r'tokens used\s*\n([\d,]+)',proc.stderr)
        tokens=int(match.group(1).replace(',','')) if match else None
        usage=None
        for line in proc.stdout.splitlines():
            try:
                evt=json.loads(line)
                if evt.get('type')=='turn.completed':usage=evt.get('usage')
            except json.JSONDecodeError:pass
        self.audit.event('codex_model_response',call_id=self.calls,model='gpt-6-astra',reasoning='medium',elapsed_s=time.monotonic()-start,reported_tokens=tokens,usage=usage,answer_file=str(out))
        print('MODEL_RESPONSE',self.calls,answer[:220].replace('\n',' '),flush=True)
        return {'choices':[{'message':{'role':'assistant','content':answer}}]}
