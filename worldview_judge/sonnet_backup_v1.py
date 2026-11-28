"""A final Sonnet stage for an audited primary judge job, with pooled exports."""
from collections import Counter
from copy import deepcopy
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from llm_backend.files import save
from twits_mcp.workflow_settings import atomic_write
from .job import frozen_protocol
from .partial_stream_recovery_v1 import sha
from .unattended_state_v2 import State, run_lock

VERSION = 'sonnet-backup-v1'
MODEL = 'claude-sonnet-5-5'
ELIGIBLE_HOLDS = {'request_rejected', 'uncertain_delivery'}


def read(path):
    return json.loads(path.read_bytes())


def rows(path):
    return [json.loads(line) for line in path.read_bytes().splitlines() if line.strip()]


def write_rows(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(path, b''.join((json.dumps(row, ensure_ascii=False)+'\n').encode() for row in data))


def eligible(row):
    return ((row['status'] == 'held' and row['scope'] in ELIGIBLE_HOLDS)
            or row['status'] == 'exhausted')


def audited(run, protocol, *, require_complete=True):
    summary = read(run/'summary.json')
    audit = read(run/'FINAL_AUDIT.json')
    if (require_complete and summary['status'] != 'completed') or audit['status'] != 'passed' or not all(audit['checks'].values()):
        raise ValueError('Backup requires an audited primary result')
    state = State(run, readonly=True)
    try:
        inputs = rows(run/'inputs/sources.jsonl')
        state.validate_inputs(inputs)
        records = state.all_sources()
    finally:
        state.close()
    if len(records) != protocol['total_sources']:
        raise ValueError('Checkpoint count differs from protocol')
    return summary, inputs, records


def identity(protocol):
    return {key: protocol[key] for key in ('asset', 'workflow_version', 'worldview_sha256', 'validator_version')}


def prepare_stage(run, protocol, sources, driver):
    """Seal the alternate binding with the primary run's already-frozen resources."""
    target = run/'sonnet_backup'
    policy = protocol['sonnet_backup']
    parent_hash = sha(run/'protocol.json')
    ids = [row['source_id'] for row in sources]
    if target.exists():
        child = frozen_protocol(target)
        if child['backup_parent_sha256'] != parent_hash or child['backup_source_ids'] != ids:
            raise ValueError('Existing Sonnet stage differs from the frozen fallback inputs')
        return target

    with TemporaryDirectory(prefix='sonnet-stage-', dir=run) as temp:
        stage = Path(temp)/'stage'
        stage.mkdir()
        child = deepcopy(protocol)
        child.update(total_sources=len(ids), effective_settings=policy['effective_settings'],
                     effective_overrides=policy['overrides'], relay_backend=policy['relay_backend'],
                     api_transport='claude_cli', sonnet_backup=None, backup_parent_sha256=parent_hash,
                     backup_source_ids=ids)
        child['weekly_context']['source_weeks'] = {
            str(sid): protocol['weekly_context']['source_weeks'][str(sid)] for sid in ids
        }
        # Copy the exact context and execution runtime, rather than resolving live settings.
        files = {
            Path(name).as_posix(): expected for name, expected in protocol['frozen_files'].items()
            if Path(name).parts[0] in ('settings', 'runtime')
            or Path(name).as_posix().startswith('inputs/weekly_prefixes/')
        }
        for name, expected in files.items():
            source, destination = run/name, stage/name
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, destination)
            if sha(destination) != expected:
                raise ValueError('Backup resource differs from the primary snapshot')
        path = stage/'inputs/sources.jsonl'
        write_rows(path, sources)
        files['inputs/sources.jsonl'] = sha(path)
        child['frozen_files'] = files
        save(stage/'protocol.json', child)
        (stage/'protocol.sha256').write_text(sha(stage/'protocol.json'), encoding='ascii')
        state = State(stage)
        try:
            state.initialize(sources)
        finally:
            state.close()
        driver.verify(stage)
        stage.rename(target)
    return target


def collect(run, protocol, *, backup=None, primary_recovered=None):
    """Build the processed pool without rewriting either original checkpoint."""
    summary, inputs, primary = audited(run, protocol)
    original = {row['id']: row for row in primary}
    judgments, provenance = {}, {}
    for row in primary:
        if row['status'] == 'accepted':
            sid = row['id']
            judgments[sid] = json.loads(row['judgment'])
            provenance[sid] = dict(source_id=sid, backend=protocol['effective_settings']['backend'],
                                  model=protocol['effective_settings']['model'],
                                  reasoning=protocol['effective_settings']['reasoning'],
                                  origin='primary', attempt=json.loads(row['provenance']))
    if primary_recovered is not None:
        manifest = read(primary_recovered/'RECONCILIATION.json')
        recovered_path = primary_recovered/'recovered.jsonl'
        if (manifest['original_protocol_sha256'] != sha(run/'protocol.json')
                or manifest['original_audit_sha256'] != sha(run/'FINAL_AUDIT.json')
                or manifest['files']['recovered.jsonl'] != sha(recovered_path)):
            raise ValueError('Partial recovery does not belong to the original run')
        attempt_by_id = {sid: attempt for attempt in manifest['attempts'] for sid in attempt['validated_ids']}
        recovered = rows(recovered_path)
        if {row['source_id'] for row in recovered} != attempt_by_id.keys() or len(recovered) != manifest['recovered']:
            raise ValueError('Partial recovery inventory mismatch')
        for row in recovered:
            sid = row['source_id']
            if sid in judgments or original[sid]['scope'] != 'uncertain_delivery':
                raise ValueError('Unexpected original recovery record')
            judgments[sid] = row
            provenance[sid] = dict(source_id=sid, backend=protocol['effective_settings']['backend'],
                                  model=protocol['effective_settings']['model'],
                                  reasoning=protocol['effective_settings']['reasoning'],
                                  origin='primary_partial_recovery', attempt=attempt_by_id[sid])
    backup_summary, backup_records, alternate = None, {}, None
    if backup is not None:
        alternate = frozen_protocol(backup)
        config = alternate['effective_settings']
        if identity(alternate) != identity(protocol) or (config['backend'], config['model'], config['reasoning']) != ('claude_cli', MODEL, 'low'):
            raise ValueError('Backup judge or backend binding mismatch')
        backup_summary, _, records = audited(backup, alternate, require_complete=False)
        backup_records = {row['id']: row for row in records}
        expected = {sid for sid, row in original.items() if eligible(row) and sid not in judgments}
        if set(backup_records) != expected:
            raise ValueError('Backup inputs differ from eligible unresolved originals')
        for sid, row in backup_records.items():
            if row['text'] != original[sid]['text']:
                raise ValueError('Backup source text mismatch')
            before_week = protocol['weekly_context']['source_weeks'][str(sid)]
            after_week = alternate['weekly_context']['source_weeks'][str(sid)]
            before = run/protocol['weekly_context']['weeks'][before_week]['prefix']
            after = backup/alternate['weekly_context']['weeks'][after_week]['prefix']
            if before_week != after_week or sha(before) != sha(after):
                raise ValueError('Backup weekly context differs from the primary context')
            if row['status'] == 'accepted':
                judgments[sid] = json.loads(row['judgment'])
                provenance[sid] = dict(source_id=sid, backend=config['backend'], model=config['model'],
                                       reasoning=config['reasoning'], origin='sonnet_backup',
                                       original_status=original[sid]['status'], original_scope=original[sid]['scope'],
                                       attempt=json.loads(row['provenance']))
    if any(judgment['text'] != original[sid]['text'] or judgment['source_id'] != sid
           for sid, judgment in judgments.items()):
        raise ValueError('Processed pool does not preserve original source text and IDs')
    ids = [row['source_id'] for row in inputs]
    pending = [
        dict(source_id=sid, text=original[sid]['text'], status=original[sid]['status'],
             scope=original[sid]['scope'], reason=original[sid]['error'],
             backup_status=backup_records[sid]['status'] if sid in backup_records else None,
             backup_scope=backup_records[sid]['scope'] if sid in backup_records else None)
        for sid in ids if sid not in judgments
    ]
    out = run/'processed_pool'
    out.mkdir(exist_ok=True)
    ordered = [judgments[sid] for sid in ids if sid in judgments]
    files = {
        'judgments.jsonl': ordered,
        'high.jsonl': [row for row in ordered if row['strength']=='high'],
        'pending.jsonl': pending,
        'judgment_provenance.jsonl': [provenance[row['source_id']] for row in ordered],
    }
    for name, data in files.items():
        write_rows(out/name, data)
    result = dict(version=VERSION, status=backup_summary['status'] if backup_summary else summary['status'],
                  total=len(ids), accepted=len(ordered), pending=len(pending),
                  held=sum(row['status']=='held' for row in pending),
                  exhausted=sum(row['status']=='exhausted' for row in pending),
                  untouched=sum(row['status']=='untouched' for row in pending),
                  error=backup_summary['error'] if backup_summary else summary['error'],
                  by_origin=dict(Counter(row['origin'] for row in provenance.values())),
                  high=len(files['high.jsonl']), primary_protocol_sha256=sha(run/'protocol.json'),
                  backup_protocol_sha256=sha(backup/'protocol.json') if backup else None,
                  files={name:sha(out/name) for name in files})
    save(out/'SUMMARY.json', result)
    return result


def run_with_backup(run, protocol, driver, key_file):
    run = Path(run).resolve()
    owner = run/'processing_owner'
    owner.mkdir(exist_ok=True)
    with run_lock(owner):
        summary_path = run/'summary.json'
        if not summary_path.exists() or read(summary_path)['status'] != 'completed':
            primary = driver.run_engine(run, key_file=key_file)
            if primary['status'] != 'completed':
                return primary
        _, inputs, records = audited(run, protocol)
        candidates = {row['id'] for row in records if eligible(row)}
        policy = protocol.get('sonnet_backup')
        if not candidates or not policy:
            return collect(run, protocol)
        backup = prepare_stage(run, protocol, [row for row in inputs if row['source_id'] in candidates], driver)
        backup_summary = backup/'summary.json'
        if not backup_summary.exists() or read(backup_summary)['status'] != 'completed':
            driver.run_engine(backup)
        return collect(run, protocol, backup=backup)
