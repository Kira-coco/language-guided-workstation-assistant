"""Recognize one actual test WAV, without supplying its intended words to ASR."""
import argparse,json,time
from pathlib import Path
from faster_whisper import WhisperModel
p=argparse.ArgumentParser();p.add_argument('--audio',required=True);p.add_argument('--id',required=True);p.add_argument('--output',required=True);a=p.parse_args()
cache=Path.home()/'.cache/huggingface/hub/models--Systran--faster-whisper-small/snapshots'
models=[x for x in cache.iterdir() if (x/'model.bin').is_file()]
if not models:raise RuntimeError('Cached ASR model unavailable')
start=time.monotonic();m=WhisperModel(str(models[0]),device='cpu',compute_type='int8',cpu_threads=2,num_workers=1)
segments,info=m.transcribe(a.audio,language='zh',beam_size=1,best_of=1,vad_filter=False,condition_on_previous_text=False)
rows=[{'start':s.start,'end':s.end,'text':s.text,'avg_logprob':s.avg_logprob} for s in segments]
result={'id':a.id,'recognized_text':''.join(x['text'] for x in rows),'segments':rows,'asr_elapsed_s':time.monotonic()-start,'source_type':'synthetic_test_wav_actual_asr_not_live_microphone','asr_model':'faster-whisper-small'}
Path(a.output).write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf8')
print(json.dumps(result,ensure_ascii=False))
