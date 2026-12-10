"""Explicitly authorized, single C09 follow-up with a hard process deadline."""
import argparse
import hashlib
import json
import os
import shutil
from pathlib import Path
import sys
import time
from process_deadline import run_owned

ROOT = Path(__file__).resolve().parent
LIMIT_SECONDS = 300
DEFAULT_PYTHON = r'D:\Robotics_CA3_IsaacSim\venv\Scripts\python.exe'


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--authorization', type=Path, default=ROOT / 'C09_单次追加验证计划.json')
    parser.add_argument('--sim-python', type=Path, default=Path(DEFAULT_PYTHON))
    args = parser.parse_args()
    auth_path = args.authorization.resolve(strict=True)
    auth = json.loads(auth_path.read_text(encoding='utf8'))
    if (auth.get('authorized_by_user') is not True or auth.get('task_id') != 'C09'
        or type(auth.get('max_additional_model_attempts')) is not int or auth['max_additional_model_attempts'] != 1
        or auth.get('model') != 'gpt-6-astra' or auth.get('reasoning_effort') != 'medium'
        or auth.get('deadline_s') != LIMIT_SECONDS or not isinstance(auth.get('user_response'), str)
        or not auth['user_response'].strip()):
        raise RuntimeError('Recorded explicit user authorization for one C09 follow-up is required')
    registry = ROOT / 'followup_attempts.json'
    claim_path = ROOT / 'C09_followup_claim.json'
    if claim_path.exists() or (registry.exists() and 'C09' in json.loads(registry.read_text('utf8'))):
        raise RuntimeError('C09 follow-up already reserved or attempted')
    sim = args.sim_python.resolve(strict=True)
    now_ns = time.time_ns()
    log_path = ROOT / ('followup_watchdog_' + str(now_ns) + '.log')
    report_path = ROOT / ('followup_watchdog_' + str(now_ns) + '.json')
    deadline = time.monotonic() + LIMIT_SECONDS
    cmd = [str(sim), '-X', 'utf8', str(ROOT / 'run_mobile_case.py'), 'C09',
           '--followup-authorization', str(auth_path), '--process-deadline', repr(deadline)]
    env = os.environ.copy()
    env['PYTHONUTF8'] = '1'
    try:
        with log_path.open('w', encoding='utf8') as log:
            result = run_owned(cmd, deadline, stdout=log, stderr=log, env=env)
    except Exception as exc:
        report_path.write_text(json.dumps({'task_id':'C09','state':'watchdog_launch_error',
            'error':repr(exc),'watchdog_log':str(log_path),
            'deadline_monotonic':deadline,'success':False},ensure_ascii=False,indent=2),encoding='utf8')
        raise
    result.update({'task_id':'C09', 'watchdog_log':str(log_path),
                   'authorization_sha256':hashlib.sha256(auth_path.read_bytes()).hexdigest(),
                   'deadline_scope':'300 seconds from before child launch, including simulator initialization',
                   'hard_limit_seconds':LIMIT_SECONDS})
    claim = None
    if claim_path.exists():
        claim = json.loads(claim_path.read_text('utf8'))
    if claim and claim.get('pid') == result['pid']:
        run_dir = Path(claim['run_dir']).resolve()
        if run_dir.parent != (ROOT / 'followup_').resolve() or not run_dir.name.startswith('C09_'):
            raise RuntimeError('Claimed output path is not an expected C09 follow-up directory')
        run_dir.mkdir(parents=True, exist_ok=True)
        child_report = run_dir / 'process_watchdog.json'
        result['child_watchdog_report'] = str(child_report)
        result['child_watchdog_log'] = str(run_dir / 'process_watchdog.log')
        shutil.copyfile(log_path, run_dir / 'process_watchdog.log')
        report_path.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
        child_report.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
        if not (run_dir / 'result.json').exists():
            # Preserve the child's reservation and any raw files. The absence of
            # a final result is recorded separately, never upgraded to success.
            entries = json.loads(registry.read_text('utf8')) if registry.exists() else {}
            item = entries.setdefault('C09', {'run_dir':str(run_dir), 'reservation':claim})
            if Path(item.get('run_dir','')).resolve() != run_dir:
                raise RuntimeError('Follow-up registry refers to a different run')
            item.update(state='timeout' if result['timed_out'] else 'initialization_error',
                        success=False, watchdog_path=str(report_path), watchdog_exit_code=result['returncode'])
            registry.write_text(json.dumps(entries,ensure_ascii=False,indent=2),encoding='utf8')
    else:
        report_path.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps({'watchdog':str(report_path),'result':result},ensure_ascii=False))
    return 124 if result['timed_out'] else (result['returncode'] if result['returncode'] is not None else 1)


if __name__ == '__main__':
    sys.exit(main())
