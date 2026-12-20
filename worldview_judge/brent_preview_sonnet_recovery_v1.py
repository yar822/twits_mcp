"""Prepare or explicitly execute the held December 21 Brent preview batch."""
import argparse
from pathlib import Path

from llm_backend.files import digest, now
from twits_mcp.weekly_wind_preparation import sealed_read, sealed_write

from . import sonnet_1301_v1 as backup
from .job import frozen_protocol, sha
from .judge_execution_v1 import MODULES, StateView
from .unattended_state_v2 import run_lock

JOB_ID = 'f5ef0956c0745de956109675bafe430667c9551ff1c28109fb347b37bd511536'
EVIDENCE_END = '2026-12-18T21:47:00Z'
TOKEN = '10eafd97771541578ad18134cfd78275'


def inspect(entry):
    request = sealed_read(entry/'request.json')['request']
    run = entry/'judge/run'
    protocol = frozen_protocol(run)
    if (entry.name != JOB_ID or digest(request) != JOB_ID or request['series'] != 'brent-sol-v1'
            or request['week'] != '2026-12-21' or request['evidence_cutoff_utc'] != EVIDENCE_END
            or protocol['end_exclusive_utc'].replace('+00:00', 'Z') != EVIDENCE_END):
        raise ValueError('Recovery requires the original December 21 Brent preview and evidence cutoff')
    _, _, checkpoint = backup.audited(run, protocol)
    accepted = {row['id']: row for row in checkpoint if row['status'] == 'accepted'}
    with StateView(run) as state:
        request_row = next(row for row in state.requests('done') if row['token'] == TOKEN)
        candidate = backup.primary_rejection(run, protocol, request_row, {row['id']: row for row in checkpoint})
    if (candidate is None or len(checkpoint) != 134 or len(accepted) != 114
            or set(candidate['source_ids']) != {row['id'] for row in checkpoint
                                                if row['status'] == 'held' and row['scope'] == 'request_rejected'}):
        raise ValueError('Expected exactly 114 accepted primary judgments and 20 rejected headlines')
    return run, protocol, request_row, checkpoint, dict(
        schema='brent-preview-sonnet-1301-recovery-v1', weekly_job_id=JOB_ID,
        evidence_cutoff_utc=EVIDENCE_END, request_sha256=digest(request),
        weekly_plan_sha256=sha(entry/'evidence_plan.json'), run=str(run.resolve()),
        primary_protocol_sha256=sha(run/'protocol.json'), primary_audit_sha256=sha(run/'FINAL_AUDIT.json'),
        accepted_primary_count=114, accepted_primary_sha256=digest(accepted), backup_count=20,
        primary_rejection=candidate)


def prepare(entry):
    _, protocol, _, _, proof = inspect(entry)
    project = Path(protocol['project'])
    code = [*MODULES, 'worldview_judge/brent_preview_sonnet_recovery_v1.py', 'llm_backend/execution_v6.py',
            'llm_backend/relay_transport_v8.py', 'llm_backend/relay_backend_v8.py']
    proof['implementation_hashes'] = {name: sha(project/name) for name in code}
    root = entry/backup.RECOVERY
    path = root/'plan.json'
    if path.exists():
        saved = backup.read(path)
        if any(saved[key] != value for key, value in proof.items()) or saved['seal'] != digest(
                {k: v for k, v in saved.items() if k != 'seal'}):
            raise ValueError('Existing recovery plan differs from the original preview')
        return path
    proof.update(policy=backup.binding(), prepared_at_utc=now(), state='awaiting_execution_approval')
    backup.write(path, dict(proof, seal=digest(proof)))
    return path


def execute(entry, *, authorization, submit=backup.finish_batch):
    root = entry/backup.RECOVERY
    plan = backup.read(root/'plan.json')
    if plan['seal'] != digest({k: v for k, v in plan.items() if k != 'seal'}):
        raise ValueError('Recovery plan seal changed')
    if not isinstance(authorization, str) or not authorization.strip():
        raise ValueError('Explicit recovery authorization reference required')
    with run_lock(root):
        run, protocol, request, records, proof = inspect(entry)
        if any(plan[key] != value for key, value in proof.items()) or any(
                sha(Path(protocol['project'])/name) != expected for name, expected in plan['implementation_hashes'].items()):
            raise ValueError('Recovery plan no longer matches the held Brent preview')
        authorization_path = root/'authorization.json'
        if not authorization_path.exists():
            backup.write(authorization_path, dict(plan_sha256=sha(root/'plan.json'), authorized_by=authorization,
                                                  at_utc=now()))
        folder = backup.queued(run, root, protocol, request, {row['id']: row for row in records})
        submit(run, folder, protocol, plan['policy'])
        result, _, _ = backup.merge(run, root, protocol, plan['policy'], write_outputs=True)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('prepare', 'execute'))
    parser.add_argument('--entry', required=True, type=Path)
    parser.add_argument('--authorize-inference', action='store_true')
    parser.add_argument('--authorization')
    options = parser.parse_args()
    if options.action == 'prepare':
        print(prepare(options.entry.resolve()))
        return 0
    if not options.authorize_inference or not options.authorization:
        parser.error('Execute requires explicit inference authorization for this recovery plan')
    result = execute(options.entry.resolve(), authorization=options.authorization)
    if not result['pending']:
        from twits_mcp.config import load_settings
        from twits_mcp.weekly_wind_preparation import WeeklyPreparation

        request = sealed_read(options.entry/'request.json')['request']
        packet = WeeklyPreparation(load_settings()).advance(request)
        if packet['state'] != 'ready':
            raise ValueError('Accepted rescue judgments are saved, but weekly packet sealing requires inspection')
        result['weekly_packet_sha256'] = packet['packet_sha256']
    print(result)
    return 2 if result['pending'] else 0


if __name__ == '__main__':
    raise SystemExit(main())
