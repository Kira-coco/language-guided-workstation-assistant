"""CPU-only local ASR engineering check; keeps the raw recognition output."""
import argparse,json,time,wave
from pathlib import Path
from faster_whisper import WhisperModel
p=argparse.ArgumentParser();p.add_argument('--id');p.add_argument('--output');args=p.parse_args()
root=Path(__file__).resolve().parent
manifest=json.loads((root/'speech_fixture_manifest.json').read_text('utf8'))
cache=Path.home()/'.cache/huggingface/hub/models--Systran--faster-whisper-small/snapshots'
paths=[d for d in cache.iterdir() if (d/'model.bin').is_file()]
if not paths:raise RuntimeError('Cached small Whisper model is not available')
started=time.monotonic();model=WhisperModel(str(paths[0]),device='cpu',compute_type='int8',cpu_threads=2,num_workers=1)
result={'source_type':manifest['source_type'],'asr_model':'faster-whisper-small','device':'cpu','compute_type':'int8','initialization_s':time.monotonic()-started,'utterances':[]}
for u in manifest['utterances']:
    if args.id and args.id!=u['id']:continue
    path=root/'speech_fixtures'/(u['id']+'.wav')
    with wave.open(str(path),'rb') as f:duration=f.getnframes()/f.getframerate()
    start=time.monotonic()
    segments,info=model.transcribe(str(path),language='zh',beam_size=1,best_of=1,vad_filter=False,condition_on_previous_text=False)
    parts=[{'start':s.start,'end':s.end,'text':s.text,'avg_logprob':s.avg_logprob} for s in segments]
    item={'id':u['id'],'audio_file':str(path.relative_to(root)),'audio_duration_s':duration,'asr_elapsed_s':time.monotonic()-start,'recognized_text':''.join(x['text'] for x in parts),'segments':parts}
    result['utterances'].append(item)
    print(json.dumps(item,ensure_ascii=False),flush=True)
    target=Path(args.output) if args.output else root/'speech_fixtures'/'asr_engineering_results.json'
    target.write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf8')
