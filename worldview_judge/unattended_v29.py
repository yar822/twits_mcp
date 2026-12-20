from llm_backend.relay_transport import resolve_transport
"""Finite unattended headline judging: frozen prepare, run, resume and status.

No inference on import or preparation. CLI run/resume explicitly launch a finite
worker from the job's copied runtime, never from newly promoted live settings.
"""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from datetime import datetime, timezone
import hashlib
import importlib
import json
import os
from pathlib import Path
import re
import signal
import sqlite3
import subprocess
import sys
import time

from llm_backend.files import save, now, digest
from .unattended_state_v2 import State, run_lock
from .unattended_recovery_v1 import recover
from .weekly_context_v1 import build_prefixes, prefix_path, week_start
from .unattended_config_v7 import validate as validate_config

VERSION = 'light-unattended-runner-v2.18-reference-background'
PROJECT = Path(__file__).resolve().parents[1]
WORKFLOW = 'worldview_judging'
MARKER = 'FROZEN MECHANISM AND OBSERVED-STRENGTH REFERENCE:'
MARKERS = (MARKER, 'FROZEN MECHANISM REFERENCE:')


class BackendPreflightError(ValueError):
    """Messages are fixed local diagnostics, never raw transport/credential text."""


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_bytes())


def instant(value):
    result = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if result.tzinfo is None:
        raise ValueError('Explicit UTC/timezone required')
    return result.astimezone(timezone.utc)


def normalized_sources(path, start, end, *, raw=None):
    rows = []; seen = set()
    content=Path(path).read_bytes() if raw is None else raw
    for line in content.decode('utf-8-sig').splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if not isinstance(row, dict):
            raise ValueError('Each input line must be an object')
        sid = row.get('source_id')
        if isinstance(sid, str) and re.fullmatch(r'(?:[A-Za-z_]+:)?[1-9][0-9]*', sid):
            sid = int(sid.split(':')[-1])
        if type(sid) is not int or not 0 < sid < 2**63 or sid in seen:
            raise ValueError('Require unique positive numeric source IDs')
        if not isinstance(row.get('text'), str) or not row['text'].strip():
            raise ValueError('Require complete nonempty source text')
        if row.get('publication_time') and not instant(start) <= instant(row['publication_time']) < instant(end):
            raise ValueError('Source publication outside requested window')
        seen.add(sid)
        metadata={k: v for k, v in row.items() if k not in ('source_id','text')}
        if row['source_id']!=sid:metadata['original_local_source_id']=row['source_id']
        rows.append(dict(source_id=sid, text=row['text'],metadata=metadata))
    return rows


def write_rows(path, rows):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name+f'.{os.getpid()}.tmp')
    temporary.write_text(''.join(json.dumps(row, ensure_ascii=False)+'\n' for row in rows), encoding='utf8')
    temporary.replace(path)


def resource(run, resolved, name, *, project=PROJECT):
    entry = resolved['resources'][name]
    if name=='external_bound_background' and entry['snapshot']=='reference':
        from twits_mcp import workflow_settings as settings
        path=settings.local_path(project,entry['path'])
        if sha(path)!=entry['sha256']:raise ValueError('Referenced Background hash mismatch')
        return path
    if entry['snapshot'] != 'copy' or not entry.get('run_path'):
        raise ValueError('Execution resources must be copied into the snapshot: '+name)
    return Path(run) / entry['run_path']


def frozen_module_path(path):
    path = Path(path)
    if path.parts[:1] == ('src',):
        path = Path(*path.parts[1:])
    return path


BOOTSTRAP = '''import hashlib,json,sys
from pathlib import Path
run=Path(sys.argv[1]).resolve()
try:
    raw=(run/'protocol.json').read_bytes()
    if hashlib.sha256(raw).hexdigest()!=(run/'protocol.sha256').read_text().strip():
        raise ValueError('Frozen protocol hash mismatch')
    p=json.loads(raw)
    for name,expected in p['frozen_files'].items():
        target=(run/name).resolve()
        if not target.is_relative_to(run) or hashlib.sha256(target.read_bytes()).hexdigest()!=expected:
            raise ValueError('Frozen input/runtime hash mismatch: '+name)
except Exception as error:
    failure=dict(status='failed_preflight',error_type=type(error).__name__,new_model_calls=0)
    (run/'preflight_failure.json').write_text(json.dumps(failure,indent=2))
    (run/'LAST_FAILURE.md').write_text('Frozen job integrity check failed before inference. Check protocol/settings/runtime hashes; earlier exports were not rewritten.')
    print(json.dumps(failure));raise SystemExit(3)
sys.path.insert(0,str(run/'runtime'))
from worldview_judge.unattended_v29 import worker_main
raise SystemExit(worker_main(run,sys.argv[2:]))
'''



def validate_retrospective_authorization(value, asset, start, end, worldview_hash, cutoff):
    if instant(cutoff) <= instant(start):
        if value is not None:
            raise ValueError('Retrospective authorization is only for earlier warm-up windows')
        return None
    expected = {'asset', 'start_utc', 'end_exclusive_utc', 'worldview_sha256',
                'risk_accepted', 'purpose', 'authorized_at_utc'}
    if (not isinstance(value, dict) or set(value) != expected or value['risk_accepted'] is not True
            or value['asset'] != asset or value['worldview_sha256'] != worldview_hash
            or instant(value['start_utc']) != instant(start)
            or instant(value['end_exclusive_utc']) != instant(end)
            or instant(end) > instant(cutoff)
            or value['purpose'] != 'prior_seven_day_gate_warmup'):
        raise ValueError('Future-cutoff worldview requires explicit exact-window warm-up risk acceptance')
    instant(value['authorized_at_utc'])
    return dict(value)


def prepare(run, asset, sources, start, end, *, overrides=None, project=PROJECT, configuration=None):
    from twits_mcp import workflow_settings as settings
    run, project, sources = Path(run).resolve(), Path(project).resolve(), Path(sources).resolve()
    if instant(start) >= instant(end):
        raise ValueError('Start must precede exclusive end')
    original_bytes=sources.read_bytes(); original_hash=hashlib.sha256(original_bytes).hexdigest()
    rows = normalized_sources(sources, start, end, raw=original_bytes)
    with settings.promotion_lock(project):
        from twits_mcp.workflow_selection import load as load_selection, snapshot as snapshot_selection
        active=load_selection(configuration, project=project)
        if active['schema_version'] != settings.SCHEMA or asset not in active['instruments']:
            raise ValueError('No active workflow/instrument configuration')
        workflow=active['instruments'][asset]['workflows'][WORKFLOW]
        selected_runner=workflow.get('runner_resource')
        if not selected_runner or selected_runner not in workflow['resources']:
            raise ValueError('No explicit selected runner binding')
        runner_entry=active['resources'][selected_runner]
        if runner_entry['path']!='worldview_judge/'+Path(__file__).name or runner_entry['sha256']!=sha(__file__):
            raise ValueError('This module is not the instrument selected runner')
        for name in workflow['resources']:
            parts=Path(active['resources'][name]['path']).parts
            if any(part.lower()in('_secrets','secrets','runtime')or part.lower().startswith('.env')for part in parts):
                raise ValueError('Credential/runtime state cannot be copied into a job snapshot')
        resolved = snapshot_selection(run, WORKFLOW, asset, configuration=configuration, overrides=overrides,
            scope=dict(start_utc=start, end_exclusive_utc=end, input_manifest_path=str(sources),
                       input_manifest_sha256=original_hash), project=project)
    # Preparation failures leave an explicit non-executable container for inspection.
    try:
        from twits_mcp import message_loader
        if sha(message_loader.__file__)!=resolved['resources']['message_loader']['sha256']:
            raise ValueError('Shared loader differs from frozen preparation settings')
        source_resource=resolved['asset_settings']['message_source_resource']
        source_profile=read(resource(run,resolved,source_resource))
        if source_profile['source']!=resolved['asset_settings']['source']:
            raise ValueError('Message source profile mismatch')
        selected=[{'source_id':r['source_id'],'text':r['text'],**r['metadata']}for r in rows]
        filtered=message_loader.load_messages(settings.local_path(project,source_profile['archive_path']),
            channel_id=source_profile['channel_id'],source_name=source_profile['source'],
            start=start,end_exclusive=end,selected=selected)
        eligible={int(str(r['source_id']).rsplit(':',1)[-1])for r in filtered['messages']}
        rows=[r for r in rows if r['source_id']in eligible]
        save(run/'inputs/message_filter.json',filtered['provenance'])
        save(run/'inputs/filter_exclusions.json',filtered['excluded'])
        (run/'inputs/original_sources.jsonl').write_bytes(original_bytes)
        if not rows:raise ValueError('No eligible messages after the shared SQL filter')
        bindings = resolved['asset_settings']['unattended_bindings']
        paths = {role: resource(run, resolved, name) for role, name in bindings.items()}
        required = {'worldview', 'reference', 'prefix'}
        if set(paths) != required:
            raise ValueError('Explicit worldview/reference/prefix resource bindings required')
        bundle = read(resource(run, resolved, resolved['asset_settings']['judge_bundle_resource']))
        validator = resolved['resources']['judge_validator']
        world, reference = read(paths['worldview']), read(paths['reference'])
        prefix = paths['prefix'].read_text(encoding='utf8')
        instruction = resource(run, resolved, resolved['asset_settings']['judge_prompt_resource']).read_text(encoding='utf8')
        if (bundle['version'] != resolved['workflow_version'] or
                bundle['validator']['sha256'] != validator['sha256'] or
                bundle['validator']['version'] != resolved['effective_settings']['output_layout']):
            raise ValueError('Judge bundle/validator/contract mismatch')
        matching = [m for m in MARKERS if m in prefix]
        if len(matching)!=1:raise ValueError('Ambiguous prepared reference separator')
        before, after = prefix.split(matching[0], 1)
        if before.strip() != instruction.strip() or json.loads(after) != reference:
            raise ValueError('Prepared prefix is not bound to the selected judge and reference')
        binding = resolved['asset_settings'].get('prepared_prefix_worldview_sha256')
        if not binding or sha(paths['worldview']) != binding:
            raise ValueError('Prepared prefix/worldview hash mismatch')
        pending = bundle.get('pending_worldview', {})
        if pending.get('selected_reference_sha256') != sha(paths['reference']):
            raise ValueError('Judge bundle reference binding mismatch')
        from research.llm_benchmarks import worldview_inflections_v1, worldview_retrieval_v2

        for module, name in (
            (worldview_retrieval_v2, 'judge_dependency_worldview_retrieval_v2'),
            (worldview_inflections_v1, 'judge_dependency_worldview_inflections_v1'),
        ):
            if sha(module.__file__) != sha(resource(run, resolved, name)):
                raise ValueError('Keyword matcher differs from frozen preparation settings: ' + name)
        topics = world['result']['topics']
        if not topics or any(not topic.get('keyword_rules') for topic in topics):
            raise ValueError('Selected worldview is missing topic keyword rules')
        rules = worldview_retrieval_v2.compiled(topics)
        fallback_config = read(resource(run, resolved, resolved['asset_settings']['direct_gold_resource']))['direct_asset_retrieval']
        if fallback_config['asset'] != asset:
            raise ValueError('Direct retrieval scope mismatch')
        fallback_rules = worldview_retrieval_v2.compiled([
            dict(id=asset, keyword_rules=fallback_config['keyword_rules'])
        ])
        decisions = [
            dict(source_id=row['source_id'], topic_ids=worldview_retrieval_v2.hits(row['text'], rules),
                 direct_gold_match=bool(worldview_retrieval_v2.hits(row['text'], fallback_rules)))
            for row in rows
        ]
        matched_ids = {decision['source_id'] for decision in decisions if decision['topic_ids'] or decision['direct_gold_match']}
        rows = [row for row in rows if row['source_id'] in matched_ids]
        retrieval = dict(
            matcher=worldview_retrieval_v2.VERSION,
            worldview_sha256=binding,
            eligible=len(decisions),
            matched=len(rows),
            direct_gold_policy=fallback_config['version'],
            fallback_only=sum(not d['topic_ids'] and d['direct_gold_match'] for d in decisions),
            unmatched=len(decisions) - len(rows),
        )
        save(run/'inputs/keyword_retrieval.json', dict(retrieval, decisions=decisions))
        if not rows:
            raise ValueError('No eligible headlines matched the worldview or direct Gold keyword rules')
        from . import reprint_review_v1

        review_settings = read(resource(run, resolved, resolved['asset_settings']['reprint_review_resource']))
        minimum = review_settings['minimum_reprints']
        if (review_settings['version'] != reprint_review_v1.VERSION or type(minimum) is not int or minimum < 1
                or sha(reprint_review_v1.__file__) != sha(resource(run, resolved, 'judge_reprint_review_module'))):
            raise ValueError('Invalid frozen reprint review policy or module')
        review_path = 'inputs/reprint_review_evidence.json'
        save(run/review_path, reprint_review_v1.freeze(
            settings.local_path(project, source_profile['archive_path']), source_profile['channel_id'],
            filtered['provenance'], [row['source_id'] for row in rows], end))
        reprint_review = dict(minimum_reprints=minimum, evidence_path=review_path)
        authorization = validate_retrospective_authorization(
            resolved['asset_settings'].get('retrospective_authorization'), asset, start, end,
            binding, world['cutoff_exclusive_utc'])
        from worldview_create import background_inputs as background_publication

        background_resource = resolved['asset_settings']['background_v4_resource']
        descriptor_path = resource(run, resolved, background_resource, project=project)
        descriptor, _, observations = background_publication.read_snapshot(
            {'path': resolved['resources'][background_resource]['path'], 'sha256': sha(descriptor_path)},
            project=project,
        )
        if (descriptor['instrument'], descriptor['channel'], descriptor['channel_id']) != (
            resolved['asset_settings']['instrument'], source_profile['source'], source_profile['channel_id']
        ):
            raise ValueError('Background scope does not match the judge instrument and source')
        publication_times = {
            item['message_id']: item['publication_time'] for item in filtered['provenance']['messages']
        }
        last_week = max(week_start(publication_times[row['source_id']]) for row in rows)
        cutoff = world['cutoff_exclusive_utc']
        observations = [
            row for row in observations if row['decision'] in ('include', 'uncertain')
            and instant(cutoff) <= instant(row['publication_time']) < instant(last_week + 'T00:00:00Z')
        ]
        background_filter = None
        if observations:
            background_filter = message_loader.load_messages(
                settings.local_path(project, source_profile['archive_path']),
                channel_id=source_profile['channel_id'], source_name=source_profile['source'],
                start=cutoff, end_exclusive=last_week, selected=observations,
            )
            observations = background_filter['messages']
            save(run/'inputs/background_filter.json', background_filter['provenance'])
            save(run/'inputs/background_filter_exclusions.json', background_filter['excluded'])
        save(run/'inputs/background_observations.json', observations)
        weekly_context = build_prefixes(run, prefix, rows, publication_times, cutoff, descriptor, observations)
        weekly_context.update(background_revision=descriptor['revision'],
                              availability_mode='retrospective_publication_time',
                              background_published_at_utc=descriptor['published_at_utc'],
                              background_available_at_utc=descriptor.get('available_at_utc',descriptor['published_at_utc']),
                              background_coverage=descriptor['scope'])
        for row in rows:
            row['metadata']['judge_week'] = weekly_context['source_weeks'][str(row['source_id'])]
        capabilities=read(resource(run,resolved,resolved['asset_settings'].get('judge_capabilities_resource','judge_unattended_manifest')))
        if capabilities['runner']!=VERSION:raise ValueError('Runner/capabilities version mismatch')
        from llm_backend.relay_backend_v6 import freeze
        frozen_binding=freeze(resolved['effective_settings'],openrouter_policy=read(resource(run,resolved,'openrouter_relay_profile')))
        config = validate_config(resolved['effective_settings'],capabilities,bundle['validator']['version'],binding=frozen_binding)
        scheduler_policy=read(resource(run,resolved,'backend_scheduler_profile'))
        if (config['max_connect_attempts']!=scheduler_policy['maxConnectionAttempts']or config['transport_cycle_wait_seconds']*1000!=scheduler_policy['failedTaskCycleWaitMs']or config['transport_no_progress_seconds']*1000!=scheduler_policy['nativeProgressTimeoutMs']):raise ValueError('Workflow recovery differs from explicit shared policy')
        if config['concurrency']>config['concurrency_cap']:
            raise ValueError('Starting concurrency exceeds frozen hard cap')
        backup = None
        if (resolved['asset_settings'].get('sonnet_backup_enabled')
                and config['model'] != 'claude-sonnet-5-5'):
            overrides = dict(backend='claude_cli', model='claude-sonnet-5-5', reasoning='low',
                             provider_slug='claude-cli', provider_response_name='Anthropic Claude subscription')
            alternate = {**config, **overrides}
            backup_binding = freeze(alternate)
            alternate = validate_config(alternate, capabilities, bundle['validator']['version'], binding=backup_binding)
            backup = dict(effective_settings=alternate, relay_backend=backup_binding, overrides=overrides)
        runtime = run / 'runtime'; runtime.mkdir()
        # Copy selected Python/Node dependencies from the snapshot, not live files.
        for entry in resolved['resources'].values():
            if entry['snapshot'] == 'copy' and Path(entry['path']).suffix in ('.py', '.cjs'):
                target = runtime / frozen_module_path(entry['path'])
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes((run / entry['run_path']).read_bytes())
        from llm_backend.execution_v5 import dependency_hashes
        from twits_mcp.workflow_selection import freeze_runtime
        freeze_runtime(run, project, research=True)
        required_modules = ['llm_backend/relay_backend_v3.py','llm_backend/relay_backend_v2.py','llm_backend/adapters/openrouter_relay_v4.py','llm_backend/relay_backend_v1.py','llm_backend/relay_transport_v2.py','llm_backend/relay_backend_v6.py','llm_backend/relay_transport_v7.py','llm_backend/adapters/claude_relay_v1.py','llm_backend/relay_transport.py','llm_backend/adapters/python_api_relay_v1.py','worldview_judge/relay_engine_v8.py','worldview_judge/weekly_context_v1.py','worldview_judge/partial_stream_recovery_v1.py','worldview_judge/sonnet_backup_v1.py','worldview_judge/job.py','worldview_judge/scheduled_tasks_v2.py','worldview_judge/seed_validation_v3.py','worldview_judge/scheduled_delivery_v1.py','worldview_judge/scheduled_reconcile_v1.py','llm_backend/relay/client.py','llm_backend/relay/client.cjs','llm_backend/adapters/zcode_relay_v1.py','llm_backend/adapters/zcode_relay_guard_v1.cjs','llm_backend/adapters/cli_rate_limit_fast_v1.cjs','worldview_judge/unattended_v29.py','worldview_judge/reprint_review_v1.py', 'worldview_judge/unattended_state_v2.py',
                            'worldview_judge/unattended_config_v7.py', 'worldview_judge/adaptive_capacity_v1.py',
                            'llm_backend/capacity_learning_v1.py', 'worldview_judge/transport_recovery_v1.py',
                            'llm_backend/transport_recovery_v1.cjs', 'llm_backend/transport_recovery_v2.cjs', 'worldview_judge/transport_recovery_v2.py', 'worldview_judge/transport_recovery_v3.py', 'worldview_judge/transport_reconcile_v2.py', 'worldview_judge/transport_recovery_v4.py', 'worldview_create/digest_filter_v3.py', 'worldview_create/digest_filter.py',
                            'worldview_judge/unattended_recovery_v1.py', 'worldview_judge/light_output_recovery_v1.py',
                            'worldview_judge/light_contract_v27.py', 'worldview_judge/light_failure_scope_v1.py',
                            'twits_mcp/workflow_settings.py'] + ['llm_backend/'+name for name in dependency_hashes(config['backend'])]
        if backup:
            required_modules += ['llm_backend/'+name for name in dependency_hashes('claude_cli')]
        if any(not (runtime/name).exists() for name in required_modules):
            raise ValueError('Active snapshot is missing unattended runtime dependencies')
        if sha(runtime/'worldview_judge/unattended_v29.py') != sha(__file__):
            raise ValueError('Live preparation module differs from selected runner version')
        for file in list(runtime.rglob('*')):
            if file.is_file():
                parent = file.parent
                while parent != runtime:
                    (parent/'__init__.py').write_text('', encoding='utf8'); parent = parent.parent
        (runtime/'bootstrap.py').write_text(BOOTSTRAP, encoding='utf8')
        write_rows(run/'inputs/sources.jsonl', rows)
        protocol = dict(version=VERSION, created_at_utc=now(), asset=asset, project=str(project),
            workflow_version=resolved['workflow_version'], validator_version=bundle['validator']['version'],
            validator_module=str(frozen_module_path(validator['path']).with_suffix('')).replace('\\','.').replace('/','.'),
            worldview_version=world['version'], worldview_sha256=binding,
            cutoff_exclusive_utc=world['cutoff_exclusive_utc'], worldview_available_at_utc=world['available_at_utc'],
            start_utc=start, end_exclusive_utc=end, total_sources=len(rows),
            weekly_context=weekly_context, reference=str(paths['reference'].relative_to(run)),
            effective_settings=config, selected_input='Supplied JSONL gated by shared SQL eligibility, then matched against the bound worldview',
            shared_rate_runtime=str(project/'llm_backend/runtime'), batch_max_bytes=config['batch_max_bytes'],
            capabilities_path=str(resource(run,resolved,resolved['asset_settings'].get('judge_capabilities_resource','judge_unattended_manifest')).relative_to(run)),
            settings_revision=resolved['active_revision'],instrument_revision=resolved.get('instrument_revision'),
            effective_overrides=resolved['overrides'],
            runner_resource=selected_runner,
            resource_hashes={name:entry['sha256']for name,entry in resolved['resources'].items()},
            original_input_sha256=original_hash, retrospective_authorization=authorization,
            application='retrospective_warmup' if authorization else 'cutoff_compliant',
            api_transport=resolve_transport(read(resource(run,resolved,'backend_relay_transport'))['default_transport']),
            scheduler_client_contract='relay-rpc-v1',scheduler_policy=read(resource(run,resolved,'backend_scheduler_profile')),published=False, activated=False)
        from llm_backend.relay_backend_v6 import freeze
        protocol['message_filter']={k:v for k,v in filtered['provenance'].items()if k!='messages'}
        protocol['keyword_retrieval'] = retrieval
        protocol['relay_backend']=frozen_binding
        protocol['sonnet_backup'] = backup
        protocol['reprint_review'] = reprint_review
        if config['backend']=='openrouter':protocol['api_transport']='openrouter_python'
        if config['backend']=='claude_cli':protocol['api_transport']='claude_cli'
        if config['backend']=='codex_cli':protocol['api_transport']='codex_cli'
        protocol['frozen_files'] = {str(p.relative_to(run)): sha(p) for folder in [run/'settings', runtime, run/'inputs']
                                    for p in folder.rglob('*') if p.is_file()}
        save(run/'protocol.json', protocol)
        (run/'protocol.sha256').write_text(sha(run/'protocol.json'), encoding='ascii')
        with run_lock(run):
            state = State(run)
            try:
                state.initialize(rows)
            finally:
                state.close()
        return protocol
    except BaseException as exc:
        save(run/'preparation_failure.json', dict(at_utc=now(), error_type=type(exc).__name__, message=str(exc)[:300]))
        raise


def verify(run):
    run = Path(run).resolve()
    if sha(run/'protocol.json') != (run/'protocol.sha256').read_text().strip():
        raise ValueError('Frozen protocol hash mismatch')
    protocol = read(run/'protocol.json')
    for name, expected in protocol['frozen_files'].items():
        target = (run/name).resolve()
        if not target.is_relative_to(run) or sha(target) != expected:
            raise ValueError('Frozen input/runtime hash mismatch: '+name)
    if protocol['worldview_sha256'] != protocol['keyword_retrieval']['worldview_sha256']:
        raise ValueError('Frozen worldview hash differs from the keyword retrieval binding')
    validate_config(protocol['effective_settings'],read(run/protocol['capabilities_path']),protocol['validator_version'],binding=protocol['relay_backend'])
    if protocol['effective_settings']['concurrency']>protocol['effective_settings']['concurrency_cap']:
        raise ValueError('Starting concurrency exceeds frozen hard cap')
    if protocol['batch_max_bytes']!=protocol['effective_settings']['batch_max_bytes']:
        raise ValueError('Batch payload limit differs from frozen effective settings')
    from llm_backend.relay_backend_v6 import verify as verify_backend
    verify_backend(protocol['relay_backend'])
    return protocol


def batch_ids(ids, source_map, size, byte_limit):
    grouped = {}
    for sid in ids:
        week = json.loads(source_map[sid]['metadata'])['judge_week']
        grouped.setdefault(week, []).append(sid)
    return [batch for week in sorted(grouped)
            for batch in batch_week(grouped[week], source_map, size, byte_limit)]


def batch_week(ids, source_map, size, byte_limit):
    result = []; current = []
    for sid in ids:
        trial = current+[sid]
        payload = {'sources': [dict(source_id=i, text=source_map[i]['text']) for i in trial]}
        if current and (len(trial)>size or len(json.dumps(payload, ensure_ascii=False).encode())>byte_limit):
            result.append(current); current=[]
        current.append(sid)
    if current:
        result.append(current)
    return result


def completed_outcome(run, request, source_map, names, contract):
    """Recover saved execution only; None means it never created a request envelope."""
    from .light_failure_scope_v1 import classify
    folder = Path(run)/'requests'/request['token']
    ids = json.loads(request['sources'])
    sources = [dict(source_id=sid, text=source_map[sid]['text']) for sid in ids]
    envelopes = list((folder/'execution/requests').glob('*/request.json'))
    if not envelopes:
        return None
    if len(envelopes) != 1:
        raise ValueError('Multiple execution envelopes for one claimed request')
    envelope = envelopes[0]; evidence = read(envelope)
    record_path = envelope.with_name('result.json')
    attempt_folder = envelope.parent/'attempt'
    metadata_file = attempt_folder/'response_metadata.json'
    metadata = read(metadata_file) if metadata_file.exists() else {}
    attempt={}
    if record_path.exists():
        record = read(record_path)
        if record['record_hash'] != digest({k:v for k,v in record.items() if k!='record_hash'}):
            raise ValueError('Corrupt saved execution record')
        if record['request_id']!=evidence['request_id'] or record['request']!=evidence['request']:
            raise ValueError('Saved request/result mismatch')
        attempt = record['attempt']; at = record['available_at_utc']
        scope = classify(attempt, metadata)
        if attempt.get('http_status')is None:
            from .scheduled_delivery_v1 import no_delivery
            safe,_=no_delivery(record_path,request['token'],ids)
            scope='backend_stop'if safe else'uncertain_delivery'
        elif attempt.get('http_status')==400:scope='request_rejected'
        elif attempt.get('http_status',0)>=500:scope='uncertain_delivery'
        if (attempt.get('http_status')==429 and str(attempt.get('code'))=='1302'
                and attempt.get('delivery_status')=='http_response_received' and not attempt.get('timed_out')
                and not attempt.get('raw') and not (attempt_folder/'response_text.txt').read_text(encoding='utf8').strip()):
            scope='rate_limited'
    else:
        # A complete saved adapter response can survive a crash before result.json.
        audit_file = attempt_folder/'audit.jsonl'
        events = []
        if audit_file.exists():
            for line in audit_file.read_text().splitlines():
                try: events.append(json.loads(line))
                except ValueError: pass  # An interrupted final audit line proves no completion.
        responses = [event for event in events if event.get('event')=='model_response']
        last = responses[-1] if responses else {}
        if last.get('status')==200 and metadata.get('stop_reason')=='end_turn' and (attempt_folder/'response_text.txt').exists():
            scope='completed_output'
        elif last.get('status')==400 and str(last.get('code'))=='1301':
            scope='request_rejected'
        else:
            scope='uncertain_delivery'
        at=now()
    if attempt.get('backend')=='openrouter':
        if attempt.get('routing_error'):scope='backend_stop'
        elif attempt.get('request_rejected') or attempt.get('http_status')==422:scope='request_rejected'
        elif attempt.get('http_status')==408:scope='uncertain_delivery'
    if scope in ('completed_output','rate_limited'):
        spec=evidence['request'];messages=spec['body']['messages']
        p=read(Path(run)/'protocol.json')
        if (digest(spec)!=evidence['request_id'] or
                messages[0]!=dict(role='system',content=prefix_path(run, p, ids).read_text(encoding='utf8')) or
                json.loads(messages[1]['content'].split('\n\n')[-1])!={'sources':sources} or
                spec['provenance']['request_token']!=request['token'] or
                spec['provenance']['protocol_sha256']!=sha(Path(run)/'protocol.json')):
            raise ValueError('Saved model input differs from frozen request source/prefix binding')
        if scope=='rate_limited':
            return dict(valid=[],errors={},extras=[],held={},rate_limited=True,backend_stop=False,
                retry_after_seconds=attempt.get('retry_after_seconds'),request_id=evidence['request_id'],available_at_utc=at)
        try:
            outcome=recover((attempt_folder/'response_text.txt').read_text(encoding='utf8'), sources, names, contract)
        except ValueError as exc:
            outcome=dict(valid=[], errors={sid:'Unrecoverable completed JSON: '+type(exc).__name__ for sid in ids}, extras=[], recovery=None)
        outcome['held']={}
    else:
        backend_reason=('Backend failure: HTTP '+str(attempt.get('http_status'))+
            ', provider code '+str(attempt.get('code'))+', transport '+str(attempt.get('transport_error_code'))+
            '; stop scheduling, resolve credentials/quota/network as applicable, then explicitly resume')
        outcome=dict(valid=[],errors={},extras=[],held={sid:dict(scope=scope,reason={
            'request_rejected':'Request-specific provider rejection; held without replay',
            'uncertain_delivery':'Uncertain completion/delivery; held without replay',
            'backend_stop':backend_reason}[scope]) for sid in ids})
    if scope == 'uncertain_delivery' and record_path.exists():
        from .partial_stream_recovery_v1 import recover_fragment

        protocol = read(Path(run)/'protocol.json')
        try:
            valid, partial = recover_fragment(
                Path(run), protocol, request['token'], record_path, record, sources, names, contract,
            )
        except (OSError, ValueError) as error:
            # Preserve the hold when the additional evidence cannot be verified.
            outcome['partial_recovery_error'] = type(error).__name__
        else:
            if partial is not None:
                outcome['partial_recovery'] = partial
                outcome['valid'] = valid
                for item in valid:
                    del outcome['held'][item['judgment']['source_id']]
    outcome.update(request_id=evidence['request_id'], available_at_utc=at, backend_stop=scope=='backend_stop',
        native_completion=scope=='completed_output' and attempt.get('http_status')==200)
    if record_path.exists()and attempt.get('http_status')is None and scope=='backend_stop':outcome['local_transport_failure']=True
    save(folder/'outcome.json', outcome)
    return outcome


def send_zcode(run, protocol, token, phase, sources, key_file, admission):
    from llm_backend.execution_v5 import execute, ExecutionConfig, ExecutionFailure
    from llm_backend.relay_transport_v7 import make_executor
    from llm_backend import rate_limit
    # The frozen transport must still share the original key-wide gate, not a new job-local gate.
    rate_limit.RUNTIME_DIRECTORY=Path(protocol['shared_rate_runtime'])
    from llm_backend.relay_backend_v6 import scheduler as backend_scheduler,key_path,execution_kwargs
    key_file=key_path(protocol['relay_backend'],protocol['project'],key_file)
    scheduler=backend_scheduler(protocol['relay_backend'],protocol['shared_rate_runtime'],key_file=key_file)
    if False: # Shared admission owns protected stops; no worker waits here.
        raise BackendPreflightError('Shared backend fatal stop retained; resolve its cause before explicit resume')
    config=protocol['effective_settings']
    payload={'sources':sources}
    user=json.dumps(payload,ensure_ascii=False,separators=(',',':'))
    if phase=='correction':
        user=('The prior completed outputs for these sources failed technical validation. '
              'Judge each source independently using the system instructions and exact numeric IDs. '
              'Return the agreed results JSON. Do not borrow facts from neighboring sources.\n\n'+user)
    execution=ExecutionConfig(backend=config['backend'],model=config['model'],
        provider_slug=config['provider_slug'],provider_response_name=config['provider_response_name'],
        reasoning_effort=config['reasoning'],timeout_seconds=config['timeout_seconds'],max_output_tokens=config['max_output_tokens'],**execution_kwargs(protocol['relay_backend']))
    try:
        return execute(execution,[dict(role='system',content=prefix_path(run, protocol, [source['source_id'] for source in sources]).read_text(encoding='utf8')),
                                 dict(role='user',content=user)], root=Path(run)/'requests'/token/'execution',
            provenance=dict(protocol_sha256=sha(Path(run)/'protocol.json'),request_token=token,phase=phase),
            key_file=key_file,rate_controller_directory=scheduler.directory,transport=make_executor(binding=protocol['relay_backend'],scheduler=scheduler,transport=protocol['api_transport'],normal_interval_ms=config['normal_interval_ms'],
                max_connect_attempts=1,allow_json_commentary=True,scheduler_lease=admission['id'],scheduler_policy=protocol['scheduler_policy'],connect_timeout_ms=protocol['scheduler_policy']['connectTimeoutMs']))
    except ExecutionFailure as failure:
        return failure.record


def policy_exclusions(state, contract):
    # New preparations already applied the accepted SQL policy and froze its
    # inventory. Reapplying a legacy digest classifier here would change those
    # decisions. Resume uses the verified frozen sources, never live SQL.
    return


def report(run, state, status, error=None):
    run=Path(run); protocol=read(run/'protocol.json'); rows=state.all_sources()
    accepted=[json.loads(r['judgment']) for r in rows if r['status']=='accepted']
    counts=Counter(row['status'] for row in rows)
    if counts['running']:
        raise ValueError('Cannot finalize with unaccounted active requests')
    kinds=dict(Counter(r['kind']for r in accepted));strengths=dict(Counter(str(r['strength'])for r in accepted))
    pending=[dict(source_id=r['id'],text=r['text'],status=r['status'],scope=r['scope'],
                  reason=r['error'],correction_attempts=r['corrections'],metadata=json.loads(r['metadata']))
             for r in rows if r['status']!='accepted']
    source_text={r['id']:r['text']for r in rows}
    original_inputs=[json.loads(line)for line in(run/'inputs/sources.jsonl').read_text(encoding='utf8').splitlines()]
    audit=dict(unique_ids=len(source_text)==len(rows),
        frozen_input_match=[(r['id'],r['text'],json.loads(r['metadata']))for r in rows]==
                           [(r['source_id'],r['text'],r['metadata'])for r in original_inputs],
        full_accounting=len(accepted)+len(pending)==protocol['total_sources'],
        canonical_text=all(j['text']==source_text[j['source_id']]for j in accepted),
        correction_budget=all(r['corrections']<=protocol['effective_settings']['max_correction_rounds']for r in rows),
        no_accepted_retry=True,no_held_retry=True,attempt_accounting=True)
    request_rows=state.requests();sent={};metrics=[];connections=0
    for request in request_rows:
        if request['status']=='not_submitted':
            continue
        for sid in json.loads(request['sources']):
            sent.setdefault(sid,[]).append(request)
        result_files=list((run/'requests'/request['token']/'execution/requests').glob('*/result.json'))
        for path in result_files:
            record=read(path);metric=dict(record['attempt'].get('cache_metrics')or{})
            usage=record['attempt'].get('usage',{})
            metric['reported_cost_usd']=usage.get('cost') if usage.get('cost_basis')=='reported' and type(usage.get('cost'))in(int,float) else None
            metrics.append(metric)
            connections+=record['attempt'].get('connection_attempts')or 0
    # Accepted sources must have no later submission than their accepted request.
    for row in rows:
        submitted=sent.get(row['id'],[])
        submitted=[r for r in submitted if not(r['outcome'] and json.loads(r['outcome']).get('rate_limited'))
                   and r['token']not in state.get('transport_released_requests',[])]
        audit['attempt_accounting'] &= sum(r['phase']=='initial'for r in submitted)<=1
        audit['attempt_accounting'] &= sum(r['phase']=='correction'for r in submitted)==row['corrections']-state.get('imported_correction_attempts',{}).get(str(row['id']),0)
        held_requests=[r for r in submitted if r['outcome'] and str(row['id'])in json.loads(r['outcome'])['held']]
        if held_requests:
            audit['no_held_retry'] &= submitted[-1]['token']==held_requests[0]['token']
        if row['status']=='accepted':
            provenance=json.loads(row['provenance'])
            if provenance.get('request_token'):
                audit['no_accepted_retry'] &= sent[row['id']][-1]['token']==provenance['request_token']
    audit['peak_within_cap']=state.get('peak_dispatched_requests',0)<=protocol['effective_settings']['concurrency_cap']
    integrity_passed=all(audit.values())
    if not integrity_passed:
        status='failed';error='Final source accounting/integrity audit failed; exports were not rewritten'
    known=sum(sum((m.get('raw_usage')or{}).get(k)or 0 for k in
        ['input_tokens','cache_read_input_tokens','cache_creation_input_tokens'])for m in metrics)
    summary=dict(version=VERSION,at_utc=now(),status=status,total=len(rows),accepted=len(accepted),
        pending=len(pending),held=counts['held'],exhausted=counts['exhausted'],untouched=counts['untouched'],
        technical=counts['technical'],kinds=kinds,strengths=strengths,
        logical_requests=sum(r['status']!='not_submitted'for r in request_rows),connections=connections,
        cache_hits=sum(m.get('cache_hit')is True for m in metrics),
        cache_read_tokens=sum(m.get('cache_read_tokens')or 0 for m in metrics),
        known_input_including_cache=known,output_tokens=sum((m.get('raw_usage')or{}).get('output_tokens',(m.get('raw_usage')or{}).get('completion_tokens'))or 0 for m in metrics),
        usage_unreported_requests=sum(r['status']!='not_submitted'for r in request_rows)-len(metrics)+
                                  sum(not m.get('raw_usage')for m in metrics),cost_usd=sum(m['reported_cost_usd']for m in metrics) if metrics and all(m.get('reported_cost_usd')is not None for m in metrics) else None,
                                  known_cost_usd=sum(m.get('reported_cost_usd')or 0 for m in metrics),
        invocation_elapsed_seconds=state.get('invocation_elapsed_seconds'),
        lifetime_started_at_utc=state.get('lifetime_started_at_utc'),error=error,
        capacity_learning=state.get('capacity_learning'),rate_rejection_events=state.get('capacity_event_count',0),
        audit=audit,audit_scope='Continuation requests and verified immutable imports; parent violations remain in migration evidence',published=False,activated=False,
        applied_settings=protocol['effective_settings'],effective_overrides=protocol['effective_overrides'],
        settings_revision=protocol['settings_revision'],instrument_revision=protocol['instrument_revision'],
        resource_hashes=protocol['resource_hashes'],peak_dispatched_requests=state.get('peak_dispatched_requests',0))
    if not integrity_passed:
        save(run/'FINAL_AUDIT.json',dict(at_utc=now(),status='failed',checks=audit))
        save(run/'summary.json',summary)
        (run/'REPORT.md').write_text('# Job integrity failure\n\n'+error+'\n\nSee summary.json and FINAL_AUDIT.json. No model replay or publication occurred.\n',encoding='utf8')
        return summary
    write_rows(run/'judgments.jsonl',accepted)
    write_rows(run/'judgment_provenance.jsonl',[dict(source_id=r['id'],**json.loads(r['provenance']))for r in rows if r['status']=='accepted'])
    write_rows(run/'pending.jsonl',pending)
    for name in ['held','exhausted','untouched','technical']:
        write_rows(run/f'{name}.jsonl',[r for r in pending if r['status']==name])
    write_rows(run/'high.jsonl',[r for r in accepted if r['strength']=='high'])
    save(run/'FINAL_AUDIT.json',dict(at_utc=now(),status='passed',checks=audit))
    save(run/'summary.json',summary)
    settings_table='\n'.join(f'| {name} | {value} |'for name,value in protocol['effective_settings'].items())
    text=f'''# Unattended headline job

Status: **{status}**. Accepted {len(accepted)} of {len(rows)} sources; pending {len(pending)}.
Held {counts['held']}; exhausted {counts['exhausted']}; untouched {counts['untouched']}; technical {counts['technical']}.

Frozen judge: {protocol['workflow_version']}; validator: {protocol['validator_version']}.
Worldview: {protocol['worldview_version']}; cutoff {protocol['cutoff_exclusive_utc']};
actual availability {protocol['worldview_available_at_utc']}.
Window: {protocol['start_utc']} inclusive to {protocol['end_exclusive_utc']} exclusive.
This runner applies the bound worldview rules or direct Gold fallback after shared SQL eligibility.

Settings revision {protocol['settings_revision']}; instrument revision {protocol['instrument_revision']}.
Effective overrides: {protocol['effective_overrides']}.
Peak dispatched requests: {summary['peak_dispatched_requests']}.

| Applied parameter | Value |
| --- | --- |
{settings_table}

Kinds: {kinds}. Strengths: {strengths}. Local policy exclusions and valid semantic
uncertainty are accepted outcomes, not technical retry targets.

Requests {summary['logical_requests']}; connections {connections}; cache hits {summary['cache_hits']};
cache-read tokens {summary['cache_read_tokens']}; known input including cache {known};
output {summary['output_tokens']}. Missing usage and dollar cost are unknown.
Latest invocation {summary['invocation_elapsed_seconds']} seconds; lifetime start {summary['lifetime_started_at_utc']}.

Error: {error or 'none'}. Backend stops require resolving the reported cause before
explicit resume. Held uncertain-delivery or rejected sources are never blindly replayed.
Final audit passed. No publication or activation. Contract validity does not establish judgment accuracy.

[Judgments](judgments.jsonl) · [High](high.jsonl) · [All pending](pending.jsonl) ·
[Held](held.jsonl) · [Exhausted](exhausted.jsonl) · [Untouched](untouched.jsonl) ·
[Summary](summary.json) · [Audit](FINAL_AUDIT.json)
'''
    (run/'REPORT.md').write_text(text,encoding='utf8')
    return summary


def run_engine(run, **kwargs):
    from .relay_engine_v8 import run as scheduled_run
    return scheduled_run(run, __import__(__name__,fromlist=['verify']), **kwargs)


def worker_main(run, arguments):
    from twits_mcp.workflow_settings import snapshot_run, mark_run_used
    parser=argparse.ArgumentParser();parser.add_argument('--key-file',type=Path)
    args=parser.parse_args(arguments)
    processing_started=False
    try:
        p=verify(run)
        snapshot_run(run,WORKFLOW,p['asset'],resume=True,project=p['project'])
        try:
            mark_run_used(run, project=p['project'])
        except Exception as usage_error:
            # Operational metadata must not rebase or block a verified frozen job.
            save(Path(run)/'usage_tracking_warning.json', dict(at_utc=now(),
                error_type=type(usage_error).__name__, recorded_in_active_settings=False))
        processing_started=True
        from .sonnet_backup_v1 import run_with_backup

        summary=run_with_backup(run, p, __import__(__name__, fromlist=['verify']), args.key_file)
        if summary['status'] == 'completed':
            from .reprint_review_v1 import write_queue

            with run_lock(Path(run)/'processing_owner'):
                summary['reprint_review_candidates'] = write_queue(run, summary, p['reprint_review'])
    except Exception as exc:
        diagnostic=dict(at_utc=now(),status='failed',error_type=type(exc).__name__,new_model_calls=None if processing_started else 0)
        save(Path(run)/'worker_failure.json',diagnostic)
        (Path(run)/'LAST_FAILURE.md').write_text('Job could not start or finalize. Inspect worker_failure.json and saved checkpoints; earlier exports are retained. No automatic replay was attempted.\n')
        print(json.dumps(diagnostic));return 3
    print(json.dumps({k: summary[k] for k in ('status','accepted','pending','held','exhausted',
        'untouched','error','reprint_review_candidates') if k in summary}))
    return 3 if summary['status'] in ('failed','blocked_backend') else 4 if summary['status']=='stopped_after_active' else 2 if summary['pending'] else 0


def status(run):
    p=verify(run);state=State(Path(run).resolve(),readonly=True)
    try:
        return dict(version=p['version'],asset=p['asset'],counts=state.counts(),
                    report=str(Path(run).resolve()/'REPORT.md'),new_model_calls=0)
    finally:
        state.close()


def launch(run,key_file=None):
    run=Path(run).resolve()
    try: verify(run)
    except Exception as exc:
        diagnostic=dict(at_utc=now(),status='failed_preflight',error_type=type(exc).__name__,new_model_calls=0)
        save(run/'preflight_failure.json',diagnostic)
        (run/'LAST_FAILURE.md').write_text('Frozen job integrity check failed before inference. Earlier outputs were not rewritten. Inspect protocol/settings/runtime hashes.\n',encoding='utf8')
        print(json.dumps(diagnostic));return 3
    command=[sys.executable,'-I',str(run/'runtime/bootstrap.py'),str(run)]
    if key_file is not None: command.extend(['--key-file',str(Path(key_file).resolve())])
    return subprocess.run(command,cwd=run/'runtime',check=False).returncode


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    commands=parser.add_subparsers(dest='command',required=True)
    for name in ['prepare','run']:
        cmd=commands.add_parser(name);cmd.add_argument('--run',type=Path,required=True)
        cmd.add_argument('--asset',required=True);cmd.add_argument('--sources',type=Path,required=True)
        cmd.add_argument('--start-utc',required=True);cmd.add_argument('--end-exclusive-utc',required=True)
        cmd.add_argument('--overrides',type=Path);cmd.add_argument('--key-file',type=Path)
    cmd=commands.add_parser('resume');cmd.add_argument('--run',type=Path,required=True);cmd.add_argument('--key-file',type=Path)
    cmd=commands.add_parser('status');cmd.add_argument('--run',type=Path,required=True)
    args=parser.parse_args()
    if args.command=='status': print(json.dumps(status(args.run),indent=2));return 0
    if args.command in ('prepare','run'):
        prepare(args.run,args.asset,args.sources,args.start_utc,args.end_exclusive_utc,
                overrides=read(args.overrides)if args.overrides else None)
    if args.command=='prepare': print(json.dumps(dict(status='prepared',new_model_calls=0,run=str(args.run.resolve()))));return 0
    return launch(args.run,args.key_file)


if __name__=='__main__':raise SystemExit(main())
