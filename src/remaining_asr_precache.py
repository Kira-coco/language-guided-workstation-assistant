"""Real CPU ASR of fixed test WAVs, once per byte-identical input; no intended text."""
from pathlib import Path
import hashlib,json,time
from faster_whisper import WhisperModel
ROOT=Path(__file__).resolve().parent
out=Path(r'D:\Robotics_CA3_IsaacSim\remaining_tasks_completion_20261112\asr_cache');out.mkdir(exist_ok=True)
snapshots=Path.home()/'.cache/huggingface/hub/models--Systran--faster-whisper-small/snapshots'
model=WhisperModel(str(next(x for x in snapshots.iterdir() if (x/'model.bin').is_file())),device='cpu',compute_type='int8',cpu_threads=4,num_workers=1)
for fixture in ['C02_01','C02_02','C03_02','C04_01','C05_01','C05_02']:
 audio=ROOT/'speech_fixtures'/(fixture+'.wav');start=time.monotonic();segments,info=model.transcribe(str(audio),language='zh',beam_size=1,best_of=1,vad_filter=False,condition_on_previous_text=False)
 rows=[{'start':s.start,'end':s.end,'text':s.text,'avg_logprob':s.avg_logprob} for s in segments]
 result={'id':fixture,'recognized_text':''.join(x['text'] for x in rows),'segments':rows,'asr_elapsed_s':time.monotonic()-start,'source_type':'synthetic_test_wav_actual_asr_not_live_microphone','asr_model':'faster-whisper-small','audio_sha256':hashlib.sha256(audio.read_bytes()).hexdigest(),'precomputed_unix':time.time()}
 (out/(fixture+'.json')).write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf8');print('ACTUAL_ASR_CACHED',fixture,round(result['asr_elapsed_s'],2),flush=True)
