"""Versioned same-machine job boundary. No services, inference or publication on reads.

Consumers invoke this module as a CLI; runner implementations are not its API.
"""
import argparse
from contextlib import contextmanager
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys

from . import workflow_settings as settings

VERSION = 'external-job-v1'
PROJECT = settings.PROJECT
REGISTRY = PROJECT / 'research/external_jobs'
SCHEMA = Path(__file__).with_name('external_jobs_v1.schema.json')
WORKFLOWS = sorted(settings.WORKFLOWS)


def read(path):
    return json.loads(Path(path).read_bytes())


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def identity(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                    separators=(',', ':')).encode()).hexdigest()


def write(path, value):
    settings.atomic_write(Path(path), settings.encoded(value))


def exact(value, fields):
    if not isinstance(value, dict) or set(value) != set(fields):
        raise ValueError('Missing or unsupported fields; expected: ' + ', '.join(sorted(fields)))


def utc(value):
    if not isinstance(value, str) or not value.endswith('Z') or 'T' not in value:
        raise ValueError('Explicit UTC timestamp ending Z required')
    return datetime.fromisoformat(value.replace('Z', '+00:00'))


def token(value):
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}', value):
        raise ValueError('Request/action identity must be 1..128 ASCII identifier characters')
    return value


def envelope(operation, result):
    return dict(schema_version=VERSION, operation=operation, result=result)


def discover(*, project=PROJECT, configuration_id=None):
    from .workflow_selection_v2 import selected
    active = selected(configuration_id, project=project)
    instruments = {}
    for instrument, entry in active['instruments'].items():
        instruments[instrument] = {}
        for name, workflow in entry['workflows'].items():
            resources = {n: active['resources'][n] for n in workflow['resources']}
            instruments[instrument][name] = dict(
                workflow_version=workflow['version'], validation_status=workflow['validation_status'],
                effective_settings=workflow['defaults'], input_bindings=dict(
                    resources={n: v['sha256'] for n, v in resources.items()}),
                resources=resources, asset_settings=workflow['asset_settings'],
                runner_resource=workflow.get('runner_resource'),
                capabilities=dict(prepare=True, execute=bool(workflow.get('runner_resource')),
                                  resume=bool(workflow.get('runner_resource')), publish=False),
                limitation=('Candidate preparation only; no selected settings-driven Background execution runner.'
                            if name == 'asset_background' and not workflow.get('runner_resource') else None))
    from worldview_judge import empty_preparation_v1
    return envelope('discover', dict(configuration_sha256=settings.configuration_digest(active),instruments=instruments,
        preparations={'verified-empty-preparation-v1':dict(version=empty_preparation_v1.VERSION,sha256=sha(empty_preparation_v1.__file__),
            workflow='worldview_judging',configuration_id='windgate-gold-glm-v1')}))


def validate_request(request):
    fields = ('schema_version', 'request_id', 'workflow', 'instrument', 'start_utc',
                    'end_exclusive_utc', 'evidence_cutoff_exclusive_utc',
                    'expected_configuration_sha256', 'input_bindings')
    exact(request, (*fields,*[k for k in ('configuration_id','preparation') if k in request]))
    if 'preparation' in request:
        exact(request['preparation'],('version','sha256'))
        if (request['workflow']!='worldview_judging' or request.get('configuration_id')!='windgate-gold-glm-v1'
                or request['preparation']['version']!='verified-empty-preparation-v1'
                or not isinstance(request['preparation']['sha256'],str) or not re.fullmatch('[0-9a-f]{64}',request['preparation']['sha256'])):
            raise ValueError('Unsupported explicit empty preparation contract')
    if 'configuration_id' in request:
        from .workflow_selection_v2 import CONFIGURATIONS
        if request['configuration_id'] not in CONFIGURATIONS:
            raise ValueError('Unknown explicit workflow configuration')
    if request['schema_version'] != VERSION or request['workflow'] not in WORKFLOWS:
        raise ValueError('Unsupported job schema/workflow')
    token(request['request_id'])
    if not isinstance(request['instrument'], str) or not re.fullmatch('[a-z][a-z0-9_]*', request['instrument']):
        raise ValueError('Explicit instrument required')
    if utc(request['start_utc']) >= utc(request['end_exclusive_utc']):
        raise ValueError('Start must precede exclusive end')
    utc(request['evidence_cutoff_exclusive_utc'])
    bindings = request['input_bindings']
    required = ['resources']
    if request['workflow'] == 'worldview_judging':required += ['sources']
    if 'configuration_id' in request:
        if request['workflow'] != 'asset_background':required += ['background']
        if request['workflow'] == 'worldview_judging':required += ['worldview']
    exact(bindings, required)
    for role in ('background', 'worldview'):
        if role in bindings:
            pin = bindings[role]
            if role == 'worldview' and isinstance(pin, dict) and 'worldview_id' in pin:
                exact(pin, ('worldview_id', 'worldview_sha256'))
                if (request.get('configuration_id') not in ('windgate-gold-v1','windgate-gold-glm-v1') or request['workflow'] != 'worldview_judging'
                        or not isinstance(pin['worldview_id'], str) or not pin['worldview_id']
                        or not isinstance(pin['worldview_sha256'], str) or not re.fullmatch('[0-9a-f]{64}',pin['worldview_sha256'])):
                    raise ValueError('Explicit published worldview ID/SHA256 requires Wind Gate headline judging')
                continue
            exact(pin, ('request_id', 'request_sha256', 'outputs'))
            token(pin['request_id'])
            if not isinstance(pin['outputs'], dict) or not pin['outputs']:
                raise ValueError('Upstream output hash pins required')
            if any(not isinstance(h, str) or not re.fullmatch('[0-9a-f]{64}', h)
                   for h in [pin['request_sha256'], *pin['outputs'].values()]):
                raise ValueError('Invalid upstream SHA256 pin')
    if not isinstance(bindings['resources'], dict) or not bindings['resources']:
        raise ValueError('Explicit resource hash bindings required')
    hashes = [request['expected_configuration_sha256'], *bindings['resources'].values()]
    if request['workflow'] == 'worldview_judging':
        exact(bindings['sources'], ('path', 'sha256'))
        if not Path(bindings['sources']['path']).is_absolute():
            raise ValueError('Sources path must be absolute')
        hashes.append(bindings['sources']['sha256'])
    if any(not isinstance(h, str) or not re.fullmatch('[0-9a-f]{64}', h) for h in hashes):
        raise ValueError('SHA256 must be 64 lowercase hexadecimal characters')
    if request['workflow'] != 'worldview_judging' and (
            request['evidence_cutoff_exclusive_utc'] != request['end_exclusive_utc']):
        raise ValueError('Background/construction cutoff must equal exclusive end')


def folder(request_id, registry):
    return Path(registry).resolve() / hashlib.sha256(token(request_id).encode()).hexdigest()


@contextmanager
def owner(path):
    """OS-owned lock; a crash releases ownership without deleting audit files."""
    with Path(path).open('a+b') as handle:
        handle.seek(0, 2)
        if not handle.tell():
            handle.write(b'0'); handle.flush()
        handle.seek(0)
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise ValueError('Job boundary already has a live owner') from exc
        yield


def invoke(module, arguments, entry, label, *, project=PROJECT):
    """Only fixed supported module names; never shell commands or caller modules."""
    with (entry / (label + '.stdout.log')).open('wb') as stdout, (
            entry / (label + '.stderr.log')).open('wb') as stderr:
        return subprocess.run([sys.executable, '-m', module, *map(str, arguments)],
                              cwd=project, stdout=stdout, stderr=stderr, check=False).returncode


def assert_binding(request, resolved):
    if (resolved['configuration_sha256'] != request['expected_configuration_sha256']
            or resolved['asset'] != request['instrument'] or resolved['workflow'] != request['workflow']
            or {n: v['sha256'] for n, v in resolved['resources'].items()} != request['input_bindings']['resources']):
        raise ValueError('Frozen configuration/input binding mismatch')
    scope = resolved['scope']
    if (scope['start_utc'] != request['start_utc'] or scope['end_exclusive_utc'] != request['end_exclusive_utc']):
        raise ValueError('Frozen date scope mismatch')
    if request['workflow'] == 'worldview_judging':
        if (resolved['asset_settings']['prepared_prefix_cutoff_exclusive_utc'] != request['evidence_cutoff_exclusive_utc']
                or scope['input_manifest_sha256'] != request['input_bindings']['sources']['sha256']):
            raise ValueError('Frozen worldview cutoff/source binding mismatch')


def prepare(request, *, registry=REGISTRY, project=PROJECT):
    validate_request(request)
    entry = folder(request['request_id'], registry)
    entry.parent.mkdir(parents=True, exist_ok=True)
    try:
        entry.mkdir()
    except FileExistsError:
        # A concurrent/crashed claim is never a reason to run preparation again.
        if not (entry / 'request.json').exists():
            raise ValueError('Request claim incomplete; inspect registry; no automatic replay')
        if read(entry / 'request.json') != request:
            raise ValueError('Request identity conflict')
        if read(entry/'receipt.json')['state']=='prepared_empty':
            from .external_empty_headlines_v1 import finish_preparation
            finish_preparation(request['request_id'],registry=registry,project=project)
        return inspect_job(request['request_id'], registry=registry, project=project, operation='prepare')
    write(entry / 'request.json', request)
    write(entry / 'receipt.json', dict(request_sha256=identity(request), state='preparing'))
    run = entry / 'run'
    try:
        selected_execution = 'configuration_id' in request
        if not selected_execution and request['workflow'] == 'asset_background':
            active = settings.load_active(project=project)
            selected_execution = bool(active['instruments'][request['instrument']]['workflows']['asset_background'].get('runner_resource'))
        if selected_execution:
            if not entry.resolve().is_relative_to(Path(project).resolve()):
                raise ValueError('Selected configurations/bindings require a registry inside this checkout')
            if 'worldview_id' in request['input_bindings'].get('worldview', {}):
                if request.get('configuration_id')=='windgate-gold-glm-v1':
                    from .published_worldview_binding_v2 import resolve
                else:
                    from .published_worldview_binding_v1 import resolve
            else:
                if request.get('configuration_id')=='windgate-gold-glm-v1':
                    from .external_job_bindings_v2 import resolve
                else:
                    from .external_job_bindings import resolve
            configuration, effective = resolve(request, entry, registry, project=project)
            args = ['--run', run, '--configuration', configuration,
                    '--configuration-sha256', effective['expected_configuration_sha256'],
                    '--workflow', request['workflow'], '--instrument', request['instrument'],
                    '--start-utc', request['start_utc'], '--end-exclusive-utc', request['end_exclusive_utc']]
            if request['workflow'] == 'worldview_judging':
                source = request['input_bindings']['sources']; content = Path(source['path']).read_bytes()
                if hashlib.sha256(content).hexdigest() != source['sha256']:
                    raise ValueError('Sources hash mismatch')
                (entry / 'sources.jsonl').write_bytes(content)
                args += ['--sources', entry / 'sources.jsonl']
            if 'preparation' in request:
                from worldview_judge import empty_preparation_v1
                if sha(empty_preparation_v1.__file__)!=request['preparation']['sha256']:raise ValueError('Expected empty preparation component mismatch')
            code = invoke('twits_mcp.workflow_selection', args, entry, 'prepare', project=project)
            if code and 'preparation' in request:
                proof=empty_preparation_v1.verify(run,project=project)
                preparation_folder=run/'empty_preparation_v1';preparation_folder.mkdir(exist_ok=True)
                settings.atomic_write(preparation_folder/'verifier.py',Path(empty_preparation_v1.__file__).read_bytes())
                write(preparation_folder/'proof.json',proof)
                resolved=settings.verify_snapshot(run,project=project);assert_binding(effective,resolved)
                write(entry/'receipt.json',dict(request_sha256=identity(request),state='prepared_empty',
                    settings_manifest_sha256=sha(run/'settings/manifest.json'),empty_proof_sha256=sha(preparation_folder/'proof.json'),
                    effective_request_sha256=sha(entry/'effective_request.json'),selected_configuration_sha256=sha(configuration)))
                from .external_empty_headlines_v1 import finish_preparation
                finish_preparation(request['request_id'],registry=registry,project=project)
                return inspect_job(request['request_id'],registry=registry,project=project,operation='prepare')
            if code:raise ValueError('Selected preparation failed; inspect prepare logs')
            resolved = settings.verify_snapshot(run, project=project)
            assert_binding(effective, resolved)
            if request['workflow'] == 'worldview_judging':
                from worldview_judge.judge_execution_v1 import adopt
                adopt(run, project=project)
            name = 'preparation_manifest.json' if request['workflow'] == 'worldview_creation' else 'protocol.json'
            write(entry / 'receipt.json', dict(request_sha256=identity(request), state='prepared',
                settings_manifest_sha256=sha(run / 'settings/manifest.json'), preparation_sha256=sha(run / name),
                effective_request_sha256=sha(entry / 'effective_request.json'),
                selected_configuration_sha256=sha(configuration)))
            return inspect_job(request['request_id'], registry=registry, project=project, operation='prepare')
        active = settings.load_active(project=project)
        if settings.configuration_digest(active) != request['expected_configuration_sha256']:
            raise ValueError('Expected configuration identity mismatch')
        workflow = active['instruments'][request['instrument']]['workflows'][request['workflow']]
        if {n: active['resources'][n]['sha256'] for n in workflow['resources']} != request['input_bindings']['resources']:
            raise ValueError('Selected resource bindings mismatch')
        name = request['workflow']
        args = ['prepare', '--run', run, '--instrument', request['instrument']]
        if name == 'worldview_judging':
            cutoff = workflow['asset_settings']['prepared_prefix_cutoff_exclusive_utc']
            if cutoff != request['evidence_cutoff_exclusive_utc'] or utc(cutoff) > utc(request['start_utc']):
                raise ValueError('Worldview cutoff mismatch or future-cutoff evidence')
            source = request['input_bindings']['sources']
            content = Path(source['path']).read_bytes()
            if hashlib.sha256(content).hexdigest() != source['sha256']:
                raise ValueError('Sources hash mismatch')
            (entry / 'sources.jsonl').write_bytes(content)
            args += ['--sources', entry / 'sources.jsonl', '--start-utc', request['start_utc'],
                     '--end-exclusive-utc', request['end_exclusive_utc']]
            code = invoke('worldview_judge.job', args, entry, 'prepare', project=project)
        elif name == 'worldview_creation':
            args += ['--start-utc', request['start_utc'], '--cutoff-exclusive-utc', request['evidence_cutoff_exclusive_utc']]
            code = invoke('worldview_create.job', args, entry, 'prepare', project=project)
        else:
            # Snapshot before candidates, using the existing selected harness CLI.
            resolved = settings.snapshot_run(run, name, request['instrument'], project=project,
                scope=dict(start_utc=request['start_utc'], end_exclusive_utc=request['end_exclusive_utc'],
                           cutoff_exclusive_utc=request['evidence_cutoff_exclusive_utc']))
            assert_binding(request, resolved)
            harness = resolved['resources']['background_candidate_harness']['path']
            if not re.fullmatch(r'worldview_create/evidence_candidates_v[0-9_]+\.py', harness):
                raise ValueError('Unsupported Background candidate CLI')
            code = invoke(harness[:-3].replace('/', '.'), ['--settings-run', run], entry, 'prepare', project=project)
        if code:
            raise ValueError('Preparation failed; inspect prepare.stdout.log and prepare.stderr.log')
        resolved = settings.verify_snapshot(run, project=project)
        assert_binding(request, resolved)
        if name == 'worldview_judging':
            from worldview_judge.judge_execution_v1 import adopt
            adopt(run, project=project)
        write(entry / 'receipt.json', dict(request_sha256=identity(request), state='prepared',
            settings_manifest_sha256=sha(run / 'settings/manifest.json'),
            preparation_sha256=sha(run / ('processing/manifest.json' if name == 'asset_background'
                                         else 'preparation_manifest.json' if name == 'worldview_creation' else 'protocol.json'))))
    except Exception as exc:
        if read(entry/'receipt.json')['state']=='prepared_empty':raise
        write(entry / 'receipt.json', dict(request_sha256=identity(request), state='preparation_failed',
                                         error_type=type(exc).__name__, error=str(exc)))
    return inspect_job(request['request_id'], registry=registry, project=project, operation='prepare')


def load_job(request_id, registry, project):
    entry = folder(request_id, registry)
    if (entry/'source_readiness_recovery.json').exists():
        from .external_readiness_recovery_v1 import recovered_entry
        entry = recovered_entry(request_id,registry=registry,project=project)
    if (entry/'preparation_recovery.json').exists():
        from .external_preparation_recovery_v1 import recovered_registry
        return load_job(request_id,recovered_registry(request_id,registry=registry,project=project),project)
    request, receipt = read(entry / 'request.json'), read(entry / 'receipt.json')
    validate_request(request)
    if request['request_id'] != request_id or identity(request) != receipt['request_sha256']:
        raise ValueError('Request receipt integrity mismatch')
    run = entry / 'run'
    resolved = None
    if receipt['state'] in ('prepared','prepared_empty'):
        if sha(run / 'settings/manifest.json') != receipt['settings_manifest_sha256']:
            raise ValueError('Settings manifest receipt mismatch')
        resolved = settings.verify_snapshot(run, project=project)
        effective = request
        if 'effective_request_sha256' in receipt:
            if (sha(entry / 'effective_request.json') != receipt['effective_request_sha256']
                    or sha(entry / 'selected_configuration.json') != receipt['selected_configuration_sha256']):
                raise ValueError('Frozen selected configuration/binding receipt changed')
            effective = read(entry / 'effective_request.json')
        assert_binding(effective, resolved)
        if receipt['state']=='prepared_empty':
            if (sha(run/'empty_preparation_v1/proof.json')!=receipt['empty_proof_sha256']
                    or sha(run/'empty_preparation_v1/verifier.py')!=request['preparation']['sha256']):
                raise ValueError('Frozen verified-empty preparation changed')
            return entry,request,receipt,run,resolved
        preparation = ('processing/manifest.json' if request['workflow'] == 'asset_background' and not receipt.get('effective_request_sha256') else
                       'preparation_manifest.json' if request['workflow'] == 'worldview_creation' else 'protocol.json')
        if sha(run / preparation) != receipt['preparation_sha256']:
            raise ValueError('Preparation receipt hash mismatch')
        if request['workflow'] == 'worldview_judging' or (request['workflow'] == 'asset_background' and receipt.get('effective_request_sha256')):
            from worldview_judge.job import frozen_protocol
            protocol = frozen_protocol(run)
            if protocol['cutoff_exclusive_utc'] != request['evidence_cutoff_exclusive_utc']:
                raise ValueError('Frozen protocol evidence cutoff mismatch')
        elif request['workflow'] == 'worldview_creation':
            sealed_files(run, 'preparation_manifest.json', 'preparation_manifest.sha256')
        else:
            sealed_files(run / 'processing', 'manifest.json')
    return entry, request, receipt, run, resolved


def sealed_files(root, manifest, seal=None):
    if seal and sha(root / manifest) != (root / seal).read_text().strip():
        raise ValueError('Frozen manifest seal mismatch')
    for name, expected in read(root / manifest)['files'].items():
        path = (root / name).resolve()
        if not path.is_relative_to(root.resolve()) or sha(path) != expected:
            raise ValueError('Frozen artifact hash mismatch: ' + name)


def artifact(path, kind, available):
    return dict(kind=kind, identity='sha256:' + sha(path), path=str(path), sha256=sha(path),
                available_at_utc=available)


def judge_view(run):
    """Read a consistent checkpoint without invoking workers or changing their state."""
    with sqlite3.connect((run / 'checkpoint.sqlite3').as_uri() + '?mode=ro', uri=True) as db:
        db.row_factory = sqlite3.Row
        db.execute('BEGIN')
        counts = dict(db.execute('SELECT status,COUNT(*) FROM sources GROUP BY status').fetchall())
        failures = [dict(r) for r in db.execute(
            "SELECT id AS source_id,status,scope,error,corrections FROM sources WHERE status IN ('held','technical','exhausted') ORDER BY id")]
        deliveries = [dict(r) for r in db.execute(
            "SELECT token,request_id,status FROM requests WHERE status='running' ORDER BY created")]
        deliveries.extend(dict(source_id=r['source_id'], status='held_uncertain_delivery')
                          for r in failures if r['scope'] == 'uncertain_delivery')
        accepted = [json.loads(r[0]) for r in db.execute("SELECT judgment FROM sources WHERE status='accepted' ORDER BY ordinal")]
    return counts, failures, deliveries, accepted


def inspect_job(request_id, *, registry=REGISTRY, project=PROJECT, operation='status'):
    entry, request, receipt, run, resolved = load_job(request_id, registry, project)
    backup_status = None
    state = receipt['state']
    counts, failures, deliveries, outputs = {}, [], [], []
    execution_plan = None
    if resolved and receipt['state']!='prepared_empty' and (request['workflow'] != 'asset_background' or receipt.get('effective_request_sha256')):
        protocol = read(run / 'protocol.json')
        model = lambda values: {k: values.get(k) for k in ('backend', 'model', 'reasoning')}
        backup = protocol.get('sonnet_backup')
        execution_plan = dict(runner_version=protocol['version'],
                              primary=model(protocol['effective_settings']),
                              backup=model(backup['effective_settings']) if backup else None,
                              api_transport=protocol.get('api_transport'),
                              worldview_sha256=protocol.get('worldview_sha256'),
                              worldview_available_at_utc=protocol.get('worldview_available_at_utc'))
        if resolved['asset_settings'].get('published_worldview_binding'):
            execution_plan['worldview_source'] = resolved['asset_settings']['published_worldview_binding']
    coverage = dict(start_utc=request['start_utc'], end_exclusive_utc=request['end_exclusive_utc'],
                    evidence_cutoff_exclusive_utc=request['evidence_cutoff_exclusive_utc'],
                    completeness='local_inputs_only_not_telegram_collection')
    if state == 'prepared':
        name = request['workflow']
        if name == 'asset_background':
            summary = read(run / 'processing/summary.json')
            counts = dict(candidates=summary['candidate_count'], eligible_archive=summary['eligible_archive_rows'])
            state = 'prepared_candidates_only'
            if receipt.get('effective_request_sha256'):
                state = 'prepared'
                if (run / 'execution/started.json').exists():state = 'in_flight_or_unknown'
                outcomes = [read(p) for p in (run / 'execution/attempts').glob('*.outcome.json')]
                if outcomes:
                    counts.update(request_outcomes=len(outcomes),
                                  accepted_so_far=len({r['source_id'] for o in outcomes for r in o['valid']}),
                                  held_so_far=len({r['source_id'] for o in outcomes for r in o['held']}))
                    failures = [r for o in outcomes for r in o['held']]
                for intent in (run / 'execution/attempts').glob('*.intent.json'):
                    if not intent.with_name(intent.name.replace('.intent.json', '.outcome.json')).exists():
                        deliveries.append(dict(task=intent.stem, source_ids=read(intent)['source_ids'], status='in_flight_or_unknown'))
                if (run / 'pending.jsonl').exists():
                    failures = [json.loads(line) for line in (run / 'pending.jsonl').read_bytes().splitlines()]
                    deliveries = [dict(source_id=r['source_id'], status=r['processing_status']) for r in failures
                                  if r['processing_status'] in ('unknown_delivery', 'incomplete_delivery')]
                if (run / 'summary.json').exists():
                    result = read(run / 'summary.json'); state = result['status']
                    for filename, expected in result['files'].items():
                        if sha(run / filename) != expected:raise ValueError('Background accepted output changed')
                    counts.update(accepted=result['accepted'], pending=result['pending'])
                    coverage.update(total=result['candidate_count'], accepted=result['accepted'])
                    if not result['pending']:
                        from worldview_create.background_inputs import read_snapshot
                        reference = dict(path=(run / 'accepted_background.json').relative_to(Path(project)).as_posix(),
                                         sha256=sha(run / 'accepted_background.json'))
                        _, _, decisions = read_snapshot(reference, project=project)
                        inputs = read(run / 'selection/inputs.json')['sources']
                        if ([(r['source_id'], r['text']) for r in decisions] != [(r['source_id'], r['text']) for r in inputs]):
                            raise ValueError('Background output differs from frozen candidates')
                        outputs = [artifact(run / 'accepted_background.json', 'accepted_background', result['available_at_utc'])]
                        coverage['complete'] = True
        elif name == 'worldview_judging':
            from worldview_judge import sonnet_1301_v1 as backup
            counts, failures, deliveries, accepted = judge_view(run)
            coverage.update(total=sum(counts.values()), accepted=counts.get('accepted', 0))
            summary = read(run / 'summary.json') if (run / 'summary.json').exists() else {}
            state = 'in_flight_or_unknown' if deliveries else summary.get('status', 'prepared')
            pool_path = run / 'processed_pool/SUMMARY.json'
            backup_root, backup_policy = backup.location(run)
            backup_status = backup.state_view(backup_root, backup_policy)
            if backup_status and backup_status['recovered_headlines']:
                recovered = set(backup_status['recovered_source_ids'])
                failures = [row for row in failures if row['source_id'] not in recovered]
                coverage['accepted'] += len(recovered)
            mixed = backup.merge(run, backup_root, read(run/'protocol.json'), backup_policy) if (
                backup_policy and (backup_root/backup.POOL/'SUMMARY.json').is_file()) else None
            if mixed is not None:
                result, _, directory = mixed
                coverage.update(accepted=result['accepted'], complete=not result['pending'])
                state = 'completed_with_unresolved' if result['pending'] else 'completed'
                if not result['pending']:
                    outputs = [artifact(directory / 'judgments.jsonl', 'accepted_judgments', result['available_at_utc']),
                               artifact(directory / 'judgment_provenance.jsonl', 'judgment_provenance', result['available_at_utc'])]
            elif pool_path.exists() and read(pool_path)['status'] == 'completed' and not read(pool_path)['pending'] and read(run / 'protocol.json').get('sonnet_backup'):
                # Reuse the publication verifier's read-only pool audit, including
                # original holds, alternate model identity and real audit times.
                from .judge_promotion import load_processed_pool
                pooled, model_bindings, available, _ = load_processed_pool(run, read(run / 'protocol.json'))
                outputs = [artifact(run / 'processed_pool/judgments.jsonl', 'accepted_judgments', available),
                           artifact(run / 'processed_pool/judgment_provenance.jsonl', 'judgment_provenance', available)]
                coverage.update(accepted=len(pooled), complete=True, model_bindings=model_bindings)
                state = 'completed'
            elif state == 'completed' and not failures and counts.get('accepted', 0) == sum(counts.values()):
                audit = read(run / 'FINAL_AUDIT.json')
                actual = [json.loads(line) for line in (run / 'judgments.jsonl').read_text(encoding='utf8').splitlines()]
                if audit['status'] != 'passed' or not audit['checks'] or not all(audit['checks'].values()) or actual != accepted:
                    raise ValueError('Completed output/checkpoint audit mismatch')
                outputs = [artifact(run / 'judgments.jsonl', 'accepted_judgments', audit['at_utc']),
                           artifact(run / 'judgment_provenance.jsonl', 'judgment_provenance', audit['at_utc'])]
                coverage['complete'] = True
            elif state == 'completed':
                state = 'completed_with_unresolved'
        else:
            protocol = read(run / 'protocol.json')
            counts = dict(evidence_sources=protocol['sources'])
            out = run / 'outputs'
            for stage, result in [('construct', 'draft'), ('refine', 'refined')]:
                if (out / (stage + '_intent.json')).exists():
                    state = 'awaiting_review' if (out / (result + '.json')).exists() else 'in_flight_or_unknown'
                    if state == 'in_flight_or_unknown':
                        deliveries.append(dict(stage=stage, status='unreconciled_stage_intent'))
            if (out / 'judge_reference_manifest.json').exists():
                binding = read(out / 'judge_reference_manifest.json')
                review = read(out / 'final_review.json')
                checks = read(out / 'refined_checks.json')
                world = read(out / 'worldview.json')
                if (binding['worldview_sha256'] != sha(out / 'worldview.json')
                        or binding['reference_sha256'] != sha(out / 'reference_payload.json')
                        or binding['system_prompt_sha256'] != sha(out / 'judge_system_prompt.txt')
                        or review['decision'] != 'accept' or review['blocking_issues']
                        or review['accepted_sha256'] != sha(out / 'refined.json')
                        or review['diagnostics_sha256'] != sha(out / 'refined_checks.json')
                        or not checks['schema_valid'] or checks['worldview_sha256'] != sha(out / 'refined.json')
                        or review.get('live_use_approved') is not False
                        or world['result'] != read(out / 'refined.json')
                        or world['cutoff_exclusive_utc'] != request['evidence_cutoff_exclusive_utc']
                        or world['available_at_utc'] != binding['worldview_available_at_utc']):
                    raise ValueError('Accepted worldview output/review binding mismatch')
                state = 'completed'
                outputs = [artifact(out / 'worldview.json', 'accepted_worldview', world['available_at_utc'])]
                outputs += [artifact(out / 'reference_payload.json', 'accepted_reference', world['available_at_utc']),
                            artifact(out / 'judge_reference_manifest.json', 'accepted_reference_manifest', world['available_at_utc'])]
                coverage['complete'] = True
    diagnostics = [artifact(p, 'diagnostic', None) for p in
                   [entry / 'prepare.stdout.log', entry / 'prepare.stderr.log', run / 'worker_failure.json',
                    run / 'preflight_failure.json', run / 'summary.json', run / 'pending.jsonl',
                    run / 'task_status.json', run / 'processed_pool/SUMMARY.json',
                    run / 'outputs/transport_supervisor.json'] if p.is_file()]
    actions = []
    for path in sorted(entry.glob('action-*.intent.json')):
        intent = read(path)
        result_path = path.with_name(path.stem + '.result.json')
        result = read(result_path) if result_path.exists() else {}
        actions.append(dict(action_id=intent['action_id'], action=intent['action'],
                            state='returned' if result else 'in_flight_or_unknown',
                            returncode=result.get('returncode'), finished_at_utc=result.get('finished_at_utc')))
        for suffix in ('.stdout.log', '.stderr.log'):
            log = path.with_name(path.name.removesuffix('.intent.json') + suffix)
            if log.exists():
                diagnostics.append(artifact(log, 'action_log', None))
    recovery = None
    if (request['workflow'] == 'asset_background' and receipt.get('effective_request_sha256')
            and (run / 'summary.json').exists() and read(run / 'summary.json')['pending']):
        from .external_background_recovery_v1 import plan
        recovery = plan(request_id, registry=registry, project=project)['result']
        counts.update(accepted=recovery['original_accepted']+recovery['recovered_accepted'],pending=recovery['unresolved'])
        coverage['accepted']=counts['accepted']
        by_source={sid:task['classification'] for task in recovery['tasks'] for sid in task['source_ids']}
        failures=[dict(row,original_processing_status=row['processing_status'],processing_status=by_source.get(row['source_id'],'no_verified_recovery_task'))
                  for row in failures if row['source_id'] in by_source or row['source_id'] in {b.get('source_id') for b in recovery['blockers']}]
        deliveries=[dict(source_id=sid,status=reason) for sid,reason in by_source.items()
                    if reason in ('unknown_delivery','recovery_action_delivery_unknown')]
        if recovery['output']:
            outputs = [recovery['output']]; state = 'completed'
            coverage.update(total=recovery['candidate_count'], accepted=recovery['candidate_count'], complete=True)
            counts.update(accepted=recovery['candidate_count'], pending=0)
            failures, deliveries = [], []
    headline_recovery = None
    if request['workflow']=='worldview_judging' and (run/'external-headline-recovery-v1').exists():
        from .external_headline_recovery_v1 import effective
        headline_recovery=effective(run)
        if headline_recovery:
            headline_recovery['forensic']=dict(state=state,counts=dict(counts),failures=failures)
            recovered=set(headline_recovery['recovered_source_ids'])
            failures=[r for r in failures if r['source_id'] not in recovered]
            counts=dict(counts,accepted=headline_recovery['effective_counts']['accepted'])
            for name in ('exhausted','technical'):
                counts[name]=sum(r.get('status')==name for r in failures)
            coverage.update(accepted=counts['accepted'])
            if headline_recovery['computation_complete']:
                outputs=headline_recovery['outputs'];state='completed';coverage['complete']=True
        else:
            headline_recovery=dict(recovery_version='external-headline-recovery-v1',state='uncommitted',new_model_calls=0,
                next_allowed_action='resume_same_local_action',actions=[{k:read(p)[k] for k in ('action_id','request_sha256','plan_sha256')}
                    for p in (run/'external-headline-recovery-v1').glob('*/intent.json')])
    elif request['workflow']=='worldview_judging' and any(r.get('error')=='Invalid topic names' for r in failures):
        headline_recovery=dict(recovery_version='external-headline-recovery-v1',state='plan_required',new_model_calls=0,
            next_allowed_action='headline-recovery-plan')
    response = dict(request_id=request_id, request_sha256=receipt['request_sha256'],
        workflow=request['workflow'], instrument=request['instrument'], state=state, run=str(run),
        configuration_sha256=request['expected_configuration_sha256'],
        configuration_id=request.get('configuration_id'),
        applied_configuration_sha256=resolved['configuration_sha256'] if resolved else None,
        workflow_version=resolved['workflow_version'] if resolved else None,
        effective_settings=resolved['effective_settings'] if resolved else None,
        execution_plan=execution_plan,
        computation_complete=bool(outputs) and coverage.get('complete', False),
        counts=counts, failures=failures, in_flight_or_unknown_deliveries=deliveries,
        actions=actions, coverage=coverage, outputs=outputs, diagnostics=diagnostics,
        preparation_error=receipt.get('error'),
        publication=dict(state='not_requested_by_interface', registry_checked=False))
    if recovery is not None:
        response['recovery'] = {k:v for k,v in recovery.items() if k not in ('accepted_rows','evidence_sha256')}
    recovery_path=folder(request_id,registry)/'preparation_recovery.json'
    if recovery_path.exists():
        proof=read(recovery_path)
        response['preparation_recovery']=dict(version=proof['version'],request_sha256=proof['request_sha256'],
            original_files=proof['original_files'],seal=proof['seal'])
    if headline_recovery is not None:response['headline_recovery']=headline_recovery
    if backup_status is not None:response['sonnet_backup']=backup_status
    if request['workflow']=='worldview_judging' and (run/'external-empty-headline-v1').exists():
        from .external_empty_headlines_v1 import effective as empty_effective
        completion=empty_effective(run)
        if completion:
            response['empty_completion']=dict(completion,forensic=dict(state=state,preparation_error=receipt.get('error')))
            response.update(state='completed',computation_complete=True,outputs=completion['outputs'],failures=[],in_flight_or_unknown_deliveries=[],
                counts={k:completion[k] for k in ('raw_input_count','filter_eligible','eligible','accepted','unresolved','new_model_calls')},
                effective_settings=completion['effective_settings'],workflow_version=completion['workflow_version'],preparation_error=None,
                applied_configuration_sha256=completion['configuration_sha256'],
                execution_plan=dict(runner_version=completion['runner_version'],primary={k:completion['effective_settings'][k] for k in ('backend','model','reasoning')},
                    backup=None,api_transport=None,worldview_sha256=completion['worldview_sha256'],worldview_available_at_utc=completion['worldview_available_at_utc']))
            response['coverage'].update(completion['coverage'],total=0,eligible=0,accepted=0,unresolved=0,raw_input_count=completion['raw_input_count'])
            if completion['worldview_source'] is not None:response['execution_plan']['worldview_source']=completion['worldview_source']
        else:response['empty_completion']=dict(recovery_version='external-empty-headline-v1',state='uncommitted',new_model_calls=0,next_allowed_action='resume_same_local_action')
    return envelope(operation, response)


def act(request_id, action_request, *, authorize_inference=False, registry=REGISTRY, project=PROJECT):
    exact(action_request, ('schema_version', 'action_id', 'action', 'request_sha256', 'authorization'))
    token(action_request['action_id'])
    if action_request['schema_version'] != VERSION:
        raise ValueError('Unsupported action schema')
    action = action_request['action']
    allowed = {'execute', 'resume', 'construct', 'refine', 'resume_construct', 'resume_refine', 'finalize'}
    if action not in allowed:
        raise ValueError('Unsupported action')
    entry, request, receipt, run, resolved = load_job(request_id, registry, project)
    if receipt['state'] != 'prepared' or receipt['request_sha256'] != action_request['request_sha256']:
        raise ValueError('Action must bind a successfully prepared request hash')
    name = request['workflow']
    if name == 'asset_background' and not receipt.get('effective_request_sha256'):
        raise ValueError('Background execution unsupported: current settings have no compatible selected runner')
    if (name in ('worldview_judging', 'asset_background')) != (action in {'execute', 'resume'}):
        raise ValueError('Action/workflow mismatch')
    auth = action_request['authorization']
    exact(auth, ('inference', 'authorized_by', 'authorized_at_utc'))
    if not isinstance(auth['authorized_by'], str) or not auth['authorized_by'].strip():
        raise ValueError('Authorization provenance required')
    utc(auth['authorized_at_utc'])
    if type(auth['inference']) is not bool or auth['inference'] != (action != 'finalize'):
        raise ValueError('Inference authorization must match the requested action')
    if action != 'finalize' and not authorize_inference:
        raise ValueError('Explicit --authorize-inference required; preparation is not inference authorization')
    key = hashlib.sha256(action_request['action_id'].encode()).hexdigest()
    intent, result = entry / ('action-' + key + '.intent.json'), entry / ('action-' + key + '.intent.result.json')
    with owner(entry / '.external-owner.lock'):
        if intent.exists():
            if read(intent) != action_request:
                raise ValueError('Action identity conflict')
            if result.exists():
                return envelope('action', read(result))
            raise ValueError('Action delivery unknown; inspect status and use a distinct explicit resume identity; do not replay')
        prior = list(entry.glob('action-*.intent.json'))
        if name in ('worldview_judging', 'asset_background') and action == 'execute' and prior:
            raise ValueError('Execution already attempted; explicit resume required')
        if name in ('worldview_judging', 'asset_background') and action == 'resume' and not prior:
            raise ValueError('No execution attempt to resume')
        if name == 'worldview_creation':
            stage = action.removeprefix('resume_')
            exists = (run / 'outputs' / (stage + '_intent.json')).exists()
            if action in ('construct', 'refine') and any(
                    read(p)['action'].removeprefix('resume_') == stage for p in prior):
                raise ValueError('Stage launch already attempted; reconcile and explicitly resume')
            if action != 'finalize' and exists != action.startswith('resume_'):
                raise ValueError('Stage requires matching first execution or explicit resume')
        # Persist intent before spawning. A lost child result never permits automatic replay.
        write(intent, action_request)
        if name == 'worldview_judging':
            module, args = 'worldview_judge.job', ['resume', '--run', run]
        elif name == 'asset_background':
            module, args = 'worldview_create.background_job', ['run' if action == 'execute' else 'resume', '--run', run]
        else:
            module = 'worldview_create.job'
            args = ['resume', '--stage', action.removeprefix('resume_')] if action.startswith('resume_') else [action]
            args += ['--run', run]
        code = invoke(module, args, entry, 'action-' + key, project=project)
        response = dict(action_id=action_request['action_id'], action=action, returncode=code,
                        finished_at_utc=settings.now(), job=inspect_job(request_id, registry=registry, project=project)['result'])
        write(result, response)
        return envelope('action', response)


def main(arguments=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--registry', type=Path, default=REGISTRY)
    sub = parser.add_subparsers(dest='command', required=True)
    discovery = sub.add_parser('discover')
    discovery.add_argument('--configuration', choices=['windgate-gold-v1','windgate-gold-glm-v1'])
    sub.add_parser('schema')
    command = sub.add_parser('prepare'); command.add_argument('--request', type=Path, required=True)
    for name in ('status', 'outputs', 'act', 'recovery-plan', 'recover', 'background-view', 'headline-recovery-plan', 'headline-recovery-apply', 'empty-headline-plan', 'empty-headline-apply', 'preparation-recovery-plan', 'preparation-recovery-apply'):
        command = sub.add_parser(name); command.add_argument('--request-id', required=True)
        if name in ('act', 'recover', 'headline-recovery-apply', 'empty-headline-apply', 'preparation-recovery-apply'):
            command.add_argument('--action-request', type=Path, required=True)
            if name not in ('headline-recovery-apply','empty-headline-apply','preparation-recovery-apply'):command.add_argument('--authorize-inference', action='store_true')
    args = parser.parse_args(arguments)
    try:
        if args.command == 'schema':
            response = read(SCHEMA)
        elif args.command == 'discover':
            response = discover(configuration_id=args.configuration)
        elif args.command == 'prepare':
            response = prepare(read(args.request), registry=args.registry)
        elif args.command == 'act':
            response = act(args.request_id, read(args.action_request), registry=args.registry,
                           authorize_inference=args.authorize_inference)
        elif args.command == 'preparation-recovery-plan':
            from .external_preparation_recovery_v1 import plan
            response=plan(args.request_id,registry=args.registry,project=PROJECT)
        elif args.command == 'preparation-recovery-apply':
            from .external_preparation_recovery_v1 import apply
            response=apply(args.request_id,read(args.action_request),registry=args.registry,project=PROJECT)
        elif args.command == 'recovery-plan':
            from .external_background_recovery_v1 import plan
            response = plan(args.request_id, registry=args.registry)
        elif args.command == 'recover':
            from .external_background_recovery_v1 import recover
            response = recover(args.request_id, read(args.action_request), registry=args.registry,
                               authorize_inference=args.authorize_inference)
        elif args.command == 'headline-recovery-plan':
            from .external_headline_recovery_v1 import plan
            response=plan(args.request_id,registry=args.registry)
        elif args.command == 'headline-recovery-apply':
            from .external_headline_recovery_v1 import apply
            response=apply(args.request_id,read(args.action_request),registry=args.registry)
        elif args.command == 'empty-headline-plan':
            from .external_empty_headlines_v1 import plan
            response=plan(args.request_id,registry=args.registry)
        elif args.command == 'empty-headline-apply':
            from .external_empty_headlines_v1 import apply
            response=apply(args.request_id,read(args.action_request),registry=args.registry)
        elif args.command == 'background-view':
            from .external_background_view_v1 import view
            response = view(args.request_id,registry=args.registry)
        else:
            response = inspect_job(args.request_id, registry=args.registry, operation=args.command)
        print(json.dumps(response, ensure_ascii=False))
        if args.command in ('act', 'recover'):
            return response['result']['returncode']
        return 2 if response.get('result', {}).get('state') == 'preparation_failed' else 0
    except Exception as exc:
        print(json.dumps(envelope('error', dict(error_type=type(exc).__name__, error=str(exc))), ensure_ascii=False))
        return 3


if __name__ == '__main__':
    raise SystemExit(main())
