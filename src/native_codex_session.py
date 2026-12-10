"""Reuse one supported local Codex app-server for independent VLM turns.

Protocol fields are taken from locally generated installed-version JSON schema.
Ephemeral threads preserve each original independent prompt without stale images.
"""
import json,queue,subprocess,threading,time
from pathlib import Path

class NativeCodexSession:
    def __init__(self,exe,cwd,log_dir):
        self.cwd=str(Path(cwd).resolve());self.log_dir=Path(log_dir);self.log_dir.mkdir(parents=True,exist_ok=True)
        self.err=(self.log_dir/'app_server_stderr.log').open('w',encoding='utf8')
        self.process=subprocess.Popen([str(exe),'app-server','--stdio'],cwd=self.cwd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=self.err,text=True,encoding='utf8',errors='replace',bufsize=1)
        self.queue=queue.Queue();self.counter=0
        def receive():
            for line in self.process.stdout:
                try:self.queue.put(json.loads(line))
                except json.JSONDecodeError:pass
            self.queue.put({'transport_closed':True})
        self.reader=threading.Thread(target=receive,daemon=True);self.reader.start()
        self.rpc('initialize',{'clientInfo':{'name':'robotics_local_vlm','version':'0.1.0'}},time.monotonic()+30)
        self.send({'method':'initialized','params':{}})

    def send(self,message):
        self.process.stdin.write(json.dumps(message,ensure_ascii=False)+'\n');self.process.stdin.flush()

    def next_event(self,deadline):
        remaining=deadline-time.monotonic()
        if remaining<=0:raise TimeoutError('Codex inference exceeded task deadline')
        try:event=self.queue.get(timeout=remaining)
        except queue.Empty:raise TimeoutError('Codex inference exceeded task deadline')
        if event.get('transport_closed'):raise RuntimeError('Codex app-server terminated')
        if event.get('method') and 'id' in event:
            self.send({'id':event['id'],'error':{'code':-32601,'message':'Interactive requests are disabled in robot VLM transport'}})
        return event

    def rpc(self,method,params,deadline):
        self.counter+=1;rid=self.counter;self.send({'id':rid,'method':method,'params':params})
        while True:
            event=self.next_event(deadline)
            if event.get('id')==rid:
                if 'error' in event:raise RuntimeError(method+': '+str(event['error']))
                return event.get('result',{})

    def complete(self,prompt,images,deadline,event_file,base_instructions=None,config_overrides=None):
        params={'model':'gpt-6-astra','cwd':self.cwd,'approvalPolicy':'never','sandbox':'read-only','ephemeral':True,'config':{'model_reasoning_effort':'medium'}}
        if config_overrides:params['config'].update(config_overrides)
        if base_instructions is not None:params['baseInstructions']=base_instructions
        thread=self.rpc('thread/start',params,deadline)
        tid=thread['thread']['id']
        inputs=[{'type':'localImage','path':str(Path(p).resolve())} for p in images]
        inputs.append({'type':'text','text':prompt,'text_elements':[]})
        started=self.rpc('turn/start',{'threadId':tid,'model':'gpt-6-astra','effort':'medium','input':inputs},deadline)
        answer='';usage=None;events=[]
        try:
            while True:
                event=self.next_event(deadline)
                params=event.get('params',{})
                if params.get('threadId')!=tid:continue
                method=event.get('method','')
                if method in ('item/completed','turn/completed','thread/tokenUsage/updated','error'):events.append(event)
                if method=='item/completed':
                    item=params.get('item',{})
                    if item.get('type')=='agentMessage':answer=item.get('text','')
                elif method=='thread/tokenUsage/updated':usage=params.get('tokenUsage')
                elif method=='turn/completed':
                    turn=params.get('turn',{})
                    if turn.get('status')!='completed':raise RuntimeError('Codex turn failed: '+str(turn.get('error')))
                    for item in turn.get('items',[]):
                        if item.get('type')=='agentMessage':answer=item.get('text',answer)
                    break
        except TimeoutError:
            try:self.send({'id':-1,'method':'turn/interrupt','params':{'threadId':tid,'turnId':started['turn']['id']}})
            except Exception:pass
            self.close();raise
        finally:
            Path(event_file).write_text('\n'.join(json.dumps(e,ensure_ascii=False) for e in events),'utf8')
        if not answer.strip():raise RuntimeError('Codex returned no agent answer')
        return answer.strip(),usage,{'thread_id':tid,'model':thread.get('model'),'reasoning_effort':thread.get('reasoningEffort')}

    def close(self):
        if self.process.poll() is None:
            self.process.terminate()
            try:self.process.wait(timeout=3)
            except subprocess.TimeoutExpired:self.process.kill();self.process.wait(timeout=3)
        if not self.err.closed:self.err.close()
