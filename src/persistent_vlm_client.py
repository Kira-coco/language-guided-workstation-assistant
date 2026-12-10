"""Original Show-Harness VLM surface backed by one local Codex app-server."""
import base64,time,json
from pathlib import Path
from codex_vlm_client import CodexVLMClient
from native_codex_session import NativeCodexSession

class PersistentCodexVLMClient(CodexVLMClient):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.native=NativeCodexSession(self.codex_exe,Path(__file__).resolve().parent,Path(self.audit.run_dir)/'native_server')

    def _post_chat(self,payload):
        if time.monotonic()>=self.deadline:raise TimeoutError('Task exceeded the 300-second wall-clock limit')
        self.calls+=1;folder=Path(self.audit.run_dir)/'codex_calls'/f'{self.calls:03d}';folder.mkdir(parents=True,exist_ok=False)
        lines=[];images=[]
        for msg in payload.get('messages',[]):
            lines.append('ROLE: '+msg.get('role','user'))
            content=msg.get('content','')
            if isinstance(content,str):lines.append(content);continue
            for part in content:
                if part.get('type')=='text':lines.append(part.get('text',''))
                elif part.get('type')=='image_url':
                    url=part.get('image_url',{}).get('url','')
                    if not url.startswith('data:image/') or ';base64,' not in url:raise ValueError('Expected inline camera pixels')
                    header,data=url.split(';base64,',1);ext='.png' if 'png' in header else '.jpg'
                    path=folder/f'image_{len(images)+1}{ext}';path.write_bytes(base64.b64decode(data,validate=True));images.append(path)
        text='\n'.join(lines)+'\nReturn only the requested answer. Do not use tools.\n'
        (folder/'prompt.txt').write_text(text,'utf8')
        print('MODEL_CALL',self.calls,'persistent_server','remaining_s',round(self.deadline-time.monotonic(),1),flush=True)
        start=time.monotonic()
        profile='You are a robot vision-language inference component. Use only the supplied current images, task, robot state and action vocabulary to answer the current request in its required format. Never invent completed actions. Physical execution and success are checked externally. Do not invoke tools or read files. Preserve safety constraints and indicate uncertainty when the request permits it.'
        (folder/'inference_profile.txt').write_text(profile,'utf8')
        # Limit the irrelevant skill catalog only for this inference component;
        # the controlling research agent retains its full skills and instructions.
        overrides={'skills.max_context_tokens':512}
        (folder/'transport_config.json').write_text(json.dumps(overrides),'utf8')
        answer,usage,effective=self.native.complete(text,images,self.deadline,folder/'events.jsonl',base_instructions=profile,config_overrides=overrides)
        if effective.get('model')!='gpt-6-astra' or effective.get('reasoning_effort')!='medium':
            raise RuntimeError('Codex effective model/effort does not match the requested configuration')
        (folder/'answer.txt').write_text(answer,'utf8')
        self.audit.event('codex_model_response',call_id=self.calls,model='gpt-6-astra',reasoning='medium',transport='persistent_local_app_server',elapsed_s=time.monotonic()-start,usage=usage,effective=effective,answer_file=str(folder/'answer.txt'))
        print('MODEL_RESPONSE',self.calls,answer[:220].replace('\n',' '),flush=True)
        return {'choices':[{'message':{'role':'assistant','content':answer}}]}

    def close(self):
        self.native.close();self.session.close()
