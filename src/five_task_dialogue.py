"""New-round test speech inputs; original history-aware HRI decision component."""
import json,subprocess,shutil,time,os,hashlib
from pathlib import Path
from hri_dialogue import resolve_turn
ROOT=Path(__file__).resolve().parent

def speech_turn(fixture_id,folder,deadline):
    folder=Path(folder);folder.mkdir(parents=True,exist_ok=True)
    new=fixture_id.startswith('T1_')
    manifest=json.loads((ROOT/('five_task_speech_manifest.json' if new else 'speech_fixture_manifest.json')).read_text('utf8'))
    if fixture_id not in {x['id'] for x in manifest['utterances']}:raise ValueError('Unregistered test WAV')
    source=ROOT/('five_task_speech' if new else 'speech_fixtures')/(fixture_id+'.wav')
    audio=folder/'input.wav';shutil.copyfile(source,audio)
    output=folder/'asr_actual.json'
    cache_root=os.environ.get('REMAINING_ASR_CACHE')
    cached=Path(cache_root)/(fixture_id+'.json') if cache_root else None
    if cached and cached.is_file():
        data=json.loads(cached.read_text('utf8'))
        if data.get('audio_sha256')==hashlib.sha256(audio.read_bytes()).hexdigest() and data.get('recognized_text','').strip():
            data['reused_actual_asr_cache']=str(cached);output.write_text(json.dumps(data,ensure_ascii=False,indent=2),'utf8')
            return data['recognized_text']
    proc=subprocess.run([r'E:\python\python.exe',str(ROOT/'run_five_task_asr.py'),'--audio',str(audio),'--id',fixture_id,'--output',str(output)],capture_output=True,text=True,encoding='utf8',errors='replace',timeout=max(.1,deadline-time.monotonic()))
    (folder/'asr_stdout.log').write_text(proc.stdout,'utf8');(folder/'asr_stderr.log').write_text(proc.stderr,'utf8')
    if proc.returncode or not output.is_file():raise RuntimeError('Actual ASR failed: '+fixture_id)
    data=json.loads(output.read_text('utf8'));text=data['recognized_text']
    if not text.strip():raise RuntimeError('Empty actual ASR')
    return text

def perform_dialogue(task_id,client,bridge,audit,deadline,fixture_ids):
    history=[];previous=None
    for i,fixture_id in enumerate(fixture_ids,1):
        folder=Path(audit.run_dir)/'dialogue'/f'turn_{i:02d}'
        text=speech_turn(fixture_id,folder,deadline)
        obs=bridge.get_observation();audit.image(f'dialogue/turn_{i:02d}/front.png',obs.agentview);audit.image(f'dialogue/turn_{i:02d}/wrist.png',obs.wrist)
        d=resolve_turn(client,text,obs.agentview,obs.wrist,history,previous)
        row={'fixture_id':fixture_id,'audio_file':str((folder/'input.wav').relative_to(audit.run_dir)),'recognized_text':text,'model_decision':d}
        audit.write(f'dialogue/turn_{i:02d}/turn.json',row);audit.event('dialogue_turn',**row)
        if previous and previous.get('status')=='ready' and d['revision']<=previous['revision']:raise RuntimeError('Correction did not advance pending task revision')
        history.append(row);previous=d
    audit.write('dialogue/history.json',history)
    return previous,history

def memory_probe(client,bridge,audit,deadline,history):
    command_before=bridge.completed_id
    folder=Path(audit.run_dir)/'dialogue'/'memory_probe'
    text=speech_turn('T1_03',folder,deadline);obs=bridge.get_observation()
    schema={'type':'object','properties':{'remembered_color':{'type':'string'},'answer':{'type':'string'},'should_execute':{'type':'boolean'}},'required':['remembered_color','answer','should_execute'],'additionalProperties':False}
    prompt='Answer this user question from the SAME dialogue history. This is a question about ownership memory, not an instruction to move the robot. Do not invent actions. Return JSON matching '+json.dumps(schema,ensure_ascii=False)+'\nActual dialogue history: '+json.dumps(history,ensure_ascii=False)+'\nLatest actual ASR: '+text
    result=client.complete_json(prompt,obs.agentview,wrist_image=obs.wrist,schema=schema,max_tokens=512,temperature=0).payload['json']
    command_after=bridge.completed_id
    record={'actual_asr':text,'response':result,'timing':'after clarification, before physical dispatch','command_id_before':command_before,'command_id_after':command_after,'no_additional_manipulation_dispatched':command_after==command_before,'passed':str(result.get('remembered_color','')).lower() in ['blue','蓝色','蓝'] and result.get('should_execute') is False and command_after==command_before}
    audit.write('dialogue/memory_probe/result.json',record);return record
