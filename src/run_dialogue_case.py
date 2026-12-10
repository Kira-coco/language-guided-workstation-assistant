"""Multi-turn speech and current-camera supervision; no scene or executor ownership.

The caller owns the physical scene, deadline and executor. This module never starts
an Isaac session or declares physical success on behalf of the executor.
"""
import json
import shutil
import subprocess
import time
from pathlib import Path

from hri_dialogue import resolve_turn
from task_dispatch import TaskDispatcher

ROOT = Path(__file__).resolve().parent
ASR_PYTHON = r'E:\python\python.exe'
FIXTURES = {
    'C02': ('C02_01', 'C02_02'),
    'C03': ('C03_01', 'C03_02'),
    'C08': ('C08_01', 'C08_02'),
}


def perform_dialogue(task_id, client, bridge, audit, deadline, fixture_ids=None):
    """Recognize each WAV, consult the model with fresh RGB, and return decision/history.

    All supplied turns run before dispatch, so a correction can replace a ready
    pending decision before the executor is locked. fixture_ids may override the
    predefined sequence, but each ID must exist in the ASR manifest and on disk.
    The model's exact decisions are retained; no expected answer is supplied.
    """
    ids = tuple(fixture_ids if fixture_ids is not None else FIXTURES.get(task_id, ()))
    if not ids:
        raise ValueError('No speech fixtures specified for ' + str(task_id))
    manifest = json.loads((ROOT / 'speech_fixture_manifest.json').read_text('utf8'))
    available = {item['id'] for item in manifest['utterances']}
    for fixture_id in ids:
        if (not isinstance(fixture_id, str) or fixture_id not in available or
                not (ROOT / 'speech_fixtures' / (fixture_id + '.wav')).is_file()):
            raise FileNotFoundError('Missing or unregistered speech fixture: ' + str(fixture_id))
    history = []
    previous = None
    for index, fixture_id in enumerate(ids, 1):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError('Dialogue deadline exceeded before ASR')
        prefix = f'dialogue/turn_{index:02d}'
        folder = Path(audit.run_dir) / prefix
        folder.mkdir(parents=True, exist_ok=False)
        audio = folder / 'input.wav'
        shutil.copyfile(ROOT / 'speech_fixtures' / (fixture_id + '.wav'), audio)
        audit.event('dialogue_turn_started', task_id=task_id, fixture_id=fixture_id,
                    audio_file=str(audio.relative_to(audit.run_dir)))
        asr_file = folder / 'asr_actual.json'
        try:
            process = subprocess.run(
                [ASR_PYTHON, str(ROOT / 'transcribe_speech_fixtures.py'),
                 '--id', fixture_id, '--output', str(asr_file)],
                capture_output=True, text=True, encoding='utf8', errors='replace',
                timeout=remaining)
        except subprocess.TimeoutExpired:
            audit.event('dialogue_asr_timeout', fixture_id=fixture_id)
            raise
        (folder / 'asr_stdout.log').write_text(process.stdout, 'utf8')
        (folder / 'asr_stderr.log').write_text(process.stderr, 'utf8')
        if process.returncode != 0 or not asr_file.is_file():
            raise RuntimeError(f'ASR failed for {fixture_id}; see {prefix}/asr_stderr.log')
        asr = json.loads(asr_file.read_text('utf8'))
        utterances = asr.get('utterances', [])
        if len(utterances) != 1 or utterances[0].get('id') != fixture_id:
            raise RuntimeError('ASR output does not match fixture ' + fixture_id)
        transcript = utterances[0].get('recognized_text')
        if not isinstance(transcript, str) or not transcript.strip():
            raise RuntimeError('ASR produced no recognized speech for ' + fixture_id)
        if time.monotonic() >= deadline:
            raise TimeoutError('Dialogue deadline exceeded after ASR')
        observation = bridge.get_observation()
        audit.image(prefix + '/front.png', observation.agentview)
        audit.image(prefix + '/wrist.png', observation.wrist)
        decision = resolve_turn(client, transcript, observation.agentview,
                                observation.wrist, history, previous)
        turn = {'fixture_id': fixture_id, 'audio_file': str(audio.relative_to(audit.run_dir)),
                'recognized_text': transcript, 'model_decision': decision}
        audit.write(prefix + '/turn.json', turn)
        audit.event('dialogue_turn', **turn)
        history.append(turn)
        if previous is not None and previous.get('status') == 'ready':
            old_revision, new_revision = previous.get('revision'), decision.get('revision')
            if type(old_revision) is not int or type(new_revision) is not int or new_revision <= old_revision:
                raise RuntimeError('A turn after a ready pending decision must advance its revision')
        if time.monotonic() >= deadline:
            raise TimeoutError('Dialogue deadline exceeded after model response')
        previous = decision
    audit.write('dialogue/history.json', history)
    return previous, history


def dispatch_decision(task_id, decision, executor, required_slots):
    """Lock the final pending decision and invoke the caller's physical executor.

    Required slots are supplied by the scene owner. Completion is true only when
    the executor returns the explicit boolean physical_success=True.
    """
    dispatcher = TaskDispatcher(required_slots)
    revision = decision.get('revision')
    if not dispatcher.submit(decision, task_id, revision):
        return {'status': 'rejected', 'completed': False}
    return dispatcher.dispatch(task_id, revision, executor)
