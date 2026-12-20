"""Resume an authorized frozen MX series after Relay verifies renewed Z.ai quota."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid

from llm_backend.files import now
from llm_backend.relay.__main__ import control
from llm_backend.relay_backend_v5 import key_path, scheduler as backend_scheduler
from . import job
from .unattended_state_v2 import State, run_lock


def audit(root, event, **details):
    with (root / 'quota_resume_history.jsonl').open('a', encoding='utf8') as stream:
        stream.write(json.dumps({**details, 'at_utc':now(), 'event':event}) + '\n')


def renew_window(run, protocol, *, clock=time.time):
    """Renew only the expired progress window; preserve source and request tables."""
    with run_lock(run):
        state = State(run)
        try:
            previous = state.get('recovery_last_progress_at')
            duration = protocol['effective_settings']['transport_no_progress_seconds']
            timestamp = clock()
            if previous is None or timestamp < previous + duration:
                return None
            event = dict(at_utc=now(), reason='Renewed after Relay verified provider availability',
                         previous_last_progress_at=previous, previous_deadline=previous + duration,
                         new_last_progress_at=timestamp, new_deadline=timestamp + duration)
            with state.db:
                history = state.get('quota_recovery_window_renewals', [])
                state.set('quota_recovery_window_renewals', history + [event])
                state.set('recovery_last_progress_at', timestamp)
            return event
        finally:
            state.close()


def wait_for_availability(root, run, protocol, *, sleep=time.sleep):
    binding = protocol['relay_backend']
    if binding['backend'] != 'zcode_cli':
        raise ValueError('This recovery applies only to the frozen direct Z.ai binding')
    key = key_path(binding, protocol['project'])
    scheduler = backend_scheduler(binding, protocol['shared_rate_runtime'], key_file=key)
    task = 'quota-resume-' + uuid.uuid4().hex
    registered = False
    last_status = None
    try:
        scheduler.call('register', task, os.getpid(), 1)
        registered = True
        scheduler.call('enqueue', dict(id=task, jobId=task, eligibleAt=0))
        while True:
            if (root / 'stop_after_active.json').exists() or (run / 'stop_after_active.json').exists():
                return False
            scheduler.call('register', task, os.getpid(), 1)
            admission = scheduler.call('admit', task)
            status = admission['status']
            if status == 'admitted':
                # The admission is a readiness check; no job prompt is sent here.
                scheduler.call('release', admission['lease']['id'], dict(kind='cancelled_before_send'))
                audit(root, 'provider_available', run=str(run), relay=admission.get('relay'))
                return True
            if status == 'protected_stop':
                raise RuntimeError('A protected provider stop requires review')
            if status == 'waiting_service_drain':
                raise RuntimeError('Relay is draining')
            if status != last_status:
                audit(root, 'waiting', run=str(run), status=status, retry_at=admission.get('retryAt'))
                last_status = status
            sleep(30)
    finally:
        if registered:
            scheduler.call('cancel', task)


def resume_series(root):
    root = Path(root).resolve()
    release = control('status')['release']
    version = tuple(int(part) for part in release.removeprefix('relay-').split('.'))
    if version < (1, 10, 0):
        raise RuntimeError('Restart MCP to activate Relay 1.10.0 before resuming the series')
    with run_lock(root):
        plan = job.read(root / 'plan.json')
        for segment in plan['segments']:
            run = Path(segment['run']).resolve()
            if (run / 'dataset_export.json').exists():
                continue
            protocol = job.frozen_protocol(run)
            config = protocol['effective_settings']
            if protocol['asset'] != 'mx' or config['batch_size'] != 20:
                raise ValueError('Expected frozen MX batch20 job')
            while not (run / 'dataset_export.json').exists():
                if not wait_for_availability(root, run, protocol):
                    return 4
                renewal = renew_window(run, protocol)
                if renewal:
                    audit(root, 'recovery_window_renewed', run=str(run), **renewal)
                code = job.resume(run)
                audit(root, 'frozen_job_resumed', run=str(run), returncode=code)
                if (run / 'dataset_export.json').exists():
                    break
                snapshot = backend_scheduler(protocol['relay_backend'], protocol['shared_rate_runtime'],
                    key_file=key_path(protocol['relay_backend'], protocol['project'])).call('snapshot')
                stop = snapshot.get('protectedStop') or {}
                if (code != 3 or stop.get('status') != 429 or str(stop.get('code')) not in ('1308', '1310')):
                    raise RuntimeError('Frozen checkpoint needs review; inspect quota_resume_history.jsonl')
        return subprocess.run([sys.executable, '-m', 'twits_mcp.judge_promotion_mx_series_v1',
                               str(root / 'plan.json')], check=False).returncode


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('series_root', type=Path)
    args = parser.parse_args()
    return resume_series(args.series_root)


if __name__ == '__main__':
    raise SystemExit(main())
