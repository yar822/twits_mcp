from llm_backend.relay_transport import resolve_transport
"""Versioned settings-driven construction runner; execution is a separate action.

Settings-driven reusable harness. Pure validators are independent of historical drivers.
Never calls a model from prepare, verify, import or tests.
"""
import argparse
import ast
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import sys

VERSION = 'worldview-construction-runner-v3.0-reviewed-keyword-design'
PROJECT = Path(__file__).resolve().parents[1]



def load(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def now():
    return datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z')


def instant(value):
    value = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if value.tzinfo is None:
        raise ValueError('Timezone required')
    return value.astimezone(timezone.utc)


def window(rows, start, cutoff):
    return sorted((r for r in rows if instant(start) <= instant(r['publication_time']) < instant(cutoff)),
                  key=lambda r: (instant(r['publication_time']), r['source_id']))


def payload(rows):
    ids = [int(r['source_id'].split(':')[-1]) for r in rows]
    if len(ids) != len(set(ids)):
        raise ValueError('Unique run-local evidence IDs required')
    if any(type(r.get('model_channel_id')) is not int or r['model_channel_id'] not in (0, 1) for r in rows):
        raise ValueError('Explicit small channel identity required')
    return {kind: [{'source_id': int(r['source_id'].split(':')[-1]),
                    'channel_id': r['model_channel_id'], 'text': r['text']}
                   for r in rows if r['decision'] == kind] for kind in ('include', 'uncertain')}



def dependencies(project, seeds):
    """Transitive local Python import closure, including imports inside functions."""
    found, todo = set(), list(seeds)
    while todo:
        relative = todo.pop()
        if relative in found:
            continue
        path = project / relative
        if not path.is_file():
            raise ValueError('Missing runtime dependency: ' + relative)
        found.add(relative)
        if path.suffix != '.py':
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding='utf-8-sig'))):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                module = node.module or ''
                if node.level:
                    import importlib.util
                    package = '.'.join(Path(relative).parent.parts)
                    if package.startswith('src.'):
                        package = package[4:]
                    module = importlib.util.resolve_name('.' * node.level + module, package)
                names = [module] + [module + '.' + a.name for a in node.names]
            for name in names:
                if not name.startswith(('llm_backend', 'research.llm_benchmarks', 'worldview_create', 'twits_mcp')):
                    continue
                prefix = ('src/' if name.startswith('twits_mcp') else '') + name.replace('.', '/')
                for candidate in (prefix + '.py', prefix + '/__init__.py'):
                    if (project / candidate).is_file():
                        todo.append(candidate)
                parts = prefix.split('/')
                for n in range(1, len(parts)):
                    init = '/'.join(parts[:n]) + '/__init__.py'
                    if (project / init).is_file():
                        todo.append(init)
    return sorted(found)


def date_scope(cutoff, months, start=None):
    """Calendar lookback; day is clamped for shorter destination months."""
    import calendar
    end = instant(cutoff)
    if type(months) is not int or months < 1:
        raise ValueError('Positive calendar lookback required')
    index = end.year * 12 + end.month - 1 - months
    year, month = divmod(index, 12)
    month += 1
    beginning = end.replace(year=year, month=month,
        day=min(end.day, calendar.monthrange(year, month)[1]))
    if start is not None and instant(start) != beginning:
        raise ValueError('Start must match the frozen calendar lookback; override lookback explicitly')
    fmt = lambda date: date.isoformat().replace('+00:00', 'Z')
    return fmt(beginning), fmt(end)


def resource(run, resolved, name):
    from twits_mcp.workflow_settings import local_path
    if name not in resolved['resources']:
        raise ValueError('Unselected construction resource: ' + name)
    entry = resolved['resources'][name]
    return local_path(run, entry['run_path']) if entry['snapshot'] == 'copy' else local_path(Path(load(run / 'protocol.json')['project']), entry['path'])


def external_preflight(effective,binding=None):
    if effective['backend']=='openrouter':
        return {'python':{'path':sys.executable,'sha256':sha(sys.executable)}},binding['profile']['context_window']
    if effective['backend']=='claude_cli':
        from llm_backend.relay_backend_v8 import freeze
        binding=freeze(effective)
        return {'cli':{'path':binding['cli_executable'],'sha256':binding['cli_sha256']},
                'python':{'path':sys.executable,'sha256':sha(sys.executable)}},200000
    from research.llm_benchmarks.worldview_budget_zcode_v2 import ZCodeCLI
    import re
    transport = ZCodeCLI()
    external = {key: {'path': str(Path(value)), 'sha256': sha(value)} for key, value in
        [('node', transport.node), ('cli', transport.cli), ('builtin', transport.builtin), ('python', sys.executable)]}
    undici = Path(transport.node).resolve().parents[1] / 'node_modules/pnpm/dist/node_modules/undici'
    for path in sorted(undici.rglob('*')) if undici.is_dir() else []:
        if path.is_file():
            external['undici/' + path.relative_to(undici).as_posix()] = {'path': str(path), 'sha256': sha(path)}
    config = load(transport.builtin)
    # Provider rules apply in order; retain the last matching context property.
    rules = [r for r in config['config']['modelConfigRules']['modelRules']
             if re.fullmatch(r.get('modelMatch', '(?!)'), effective['model'], re.I)
             and r.get('config', {}).get('properties', {}).get('contextWindow')]
    if not rules:
        raise ValueError('No matching installed model context rule')
    return external, rules[-1]['config']['properties']['contextWindow']


def validate_parameters(effective,binding=None):
    required = {'backend','model','reasoning','lookback_calendar_months','max_output_tokens','input_layout',
                'evidence_decisions','provider_slug','provider_response_name','timeout_seconds',
                'max_connect_attempts','normal_interval_ms','transport_recovery_delay_seconds','max_transport_recoveries',
                'transport_cycle_wait_seconds','transport_no_progress_seconds'}
    if set(effective) != required:
        raise ValueError('Unsupported/missing construction parameters: ' + str(set(effective) ^ required))
    if not 1<=effective['max_transport_recoveries']<=3:raise ValueError('Recovery cycle cap is three')
    for key in ('transport_recovery_delay_seconds','max_transport_recoveries','transport_cycle_wait_seconds','transport_no_progress_seconds'):
        if type(effective[key]) is not int or effective[key]<1:raise ValueError('Positive transport policy required')
    if effective['backend'] not in ('zcode_cli','claude_cli','openrouter'):
        raise ValueError('Runner v1 supports explicit ZCode CLI only; no fallback')
    if effective['input_layout'] != 'numeric_evidence_id_fulltext_v4_catalogue':
        raise ValueError('Unsupported construction input layout')
    decisions = effective['evidence_decisions']
    if (not isinstance(decisions, list) or not decisions or len(set(decisions)) != len(decisions)
            or set(decisions) - {'include', 'uncertain'}):
        raise ValueError('Invalid construction evidence decisions')
    from research.llm_benchmarks.worldview_budget_zcode_v2 import ZCodeCLI
    execution_config({'effective_settings': effective,'relay_backend':binding})
    if effective['backend']=='zcode_cli':
        ZCodeCLI(max_connect_attempts=effective['max_connect_attempts'], normal_interval_ms=effective['normal_interval_ms'])


def archive_rows(database, channel_id, start, cutoff):
    import sqlite3
    with sqlite3.connect(Path(database).resolve().as_uri() + '?mode=ro', uri=True) as db:
        values = db.execute('SELECT message_id,message_datetime,message FROM messages '
                            'WHERE channel_id=? AND message_datetime>=? AND message_datetime<? '
                            'ORDER BY message_datetime,message_id', (channel_id, start, cutoff)).fetchall()
    rows = [{'source_id': i, 'publication_time': date, 'text': text} for i, date, text in values]
    if any(not instant(start) <= instant(r['publication_time']) < instant(cutoff) for r in rows):
        raise ValueError('Archive window mismatch')
    return rows


def prepare(run, instrument, cutoff, *, start=None, overrides=None, project=PROJECT, parent_run=None):
    from worldview_create.universal_inputs_v11 import prepare as prepare_universal
    return prepare_universal(sys.modules[__name__],run,instrument,cutoff,start=start,
        overrides=overrides,project=project,parent_run=parent_run)


def verify(run):
    run = Path(run).resolve()
    if sha(run / 'preparation_manifest.json') != (run / 'preparation_manifest.sha256').read_text().strip():
        raise ValueError('Preparation manifest hash mismatch')
    manifest = load(run / 'preparation_manifest.json')
    for relative, digest in manifest['files'].items():
        path = (run / relative).resolve()
        if not path.is_relative_to(run) or sha(path) != digest:
            raise ValueError('Frozen preparation changed: ' + relative)
    protocol = load(run / 'protocol.json')
    from twits_mcp.message_reader import normalizer_identity
    normalizer_identity(protocol['normalizer_id'])
    if protocol['version'] != VERSION:
        raise ValueError('Harness version mismatch')
    if sha(run/'inputs/event_vocabulary.json') != protocol['event_vocabulary']['sha256']:
        raise ValueError('Frozen event vocabulary mismatch')
    # Snapshot verification uses saved settings only; active choices are not consulted.
    from twits_mcp import workflow_settings as settings
    resolved = settings.snapshot_run(run, 'worldview_creation', protocol['asset'], resume=True, project=Path(protocol['project']))
    if (resolved['effective_settings'] != protocol['effective_settings'] or resolved['scope'] != protocol['scope']
            or resolved['workflow_version'] != protocol['workflow_version']):
        raise ValueError('Frozen settings/protocol mismatch')
    if payload(load(run / 'inputs/local_sources.json')) != load(run / 'inputs/evidence_payload.json'):
        raise ValueError('Evidence payload mismatch')
    validate_parameters(protocol['effective_settings'],protocol['relay_backend'])
    from llm_backend.relay_backend_v8 import verify as verify_backend
    verify_backend(protocol['relay_backend'])
    selected = load(run / 'inputs/local_sources.json')
    if (selected != window(selected, protocol['start_inclusive_utc'], protocol['cutoff_exclusive_utc'])
            or any(r['source_id'].rsplit(':',1)[0] != protocol['source'] for r in selected)):
        raise ValueError('Frozen source/window contract mismatch')
    for entry in protocol['external_dependencies'].values():
        if sha(entry['path']) != entry['sha256']:
            raise ValueError('External runtime changed; prepare an audited continuation')
    return {'status': 'verified_prepared', 'version': VERSION, 'sources': protocol['sources'],
            'counts': protocol['counts'], 'new_model_calls': 0, 'run': str(run)}


def modules():
    from worldview_create import light_contract_v3 as schema
    from worldview_create import normalized_retrieval_v3 as checks
    from worldview_create import normalized_retrieval_v3 as preview
    from research.llm_benchmarks import worldview_partial_preview_v2 as partial
    return schema, checks, preview, partial


def execution_config(protocol):
    from research.llm_benchmarks.worldview_budget_execution_v4 import ExecutionConfig
    effective = protocol['effective_settings']
    return ExecutionConfig(**{k: effective[k] for k in ('backend', 'model', 'provider_slug',
        'provider_response_name', 'timeout_seconds', 'max_output_tokens')}, reasoning_effort=effective['reasoning'],**__import__('llm_backend.relay_backend_v8',fromlist=['execution_kwargs']).execution_kwargs(protocol.get('relay_backend')))


def eligible_archive_rows(run):
    """Frozen review/preview eligibility; never consult live SQL on resume."""
    inputs=Path(run)/'inputs'
    flags=load(inputs/'archive_message_filter.json')['messages']
    eligible={r['message_id']:r['source_text_sha256']for r in flags if not r['skip_processing']}
    rows=[r for r in load(inputs/'archive_review_pool.json')if r['source_id']in eligible]
    if len(rows)!=len(eligible) or any(hashlib.sha256(r['text'].encode()).hexdigest()!=eligible[r['source_id']]for r in rows):
        raise ValueError('Frozen eligible review archive changed')
    return rows


def vocabulary_for(run, draft):
    """Use frozen inputs; persist the exact recommendation audit outside prompts."""
    from worldview_create.event_vocabulary_v1 import recommend, model_context
    run = Path(run)
    if sha(run/'inputs/event_vocabulary.json') != load(run/'protocol.json')['event_vocabulary']['sha256']:
        raise ValueError('Frozen event vocabulary mismatch')
    recommendations = recommend(load(run/'inputs/event_vocabulary.json'),
        load(run/'inputs/evidence_payload.json'), draft,
        normalizer_id=load(run/'inputs/normalization_manifest.json')['normalizer_id'])
    save(run/'outputs/refinement_vocabulary_recommendations.json', recommendations)
    return model_context(recommendations)


def messages_for(run, stage):
    run = Path(run)
    schema, checks, preview, partial = modules()
    inputs, outputs = run / 'inputs', run / 'outputs'
    if stage == 'construct':
        user = {'task': 'construct mechanisms with source-grounded observed reaction strength, qualified causal chains and coherent event-class retrieval; no importance grades'}
    else:
        draft = load(outputs / 'draft.json')
        review, report = load(outputs / 'source_review.json'), load(outputs / 'draft_checks.json')
        if (review['draft_sha256'] != sha(outputs / 'draft.json')
                or review['source_payload_sha256'] != sha(inputs / 'evidence_payload.json')
                or review['draft_checks_sha256'] != sha(outputs / 'draft_checks.json')
                or report['worldview_sha256'] != sha(outputs / 'draft.json')):
            raise ValueError('Source review must bind exact draft/checks/evidence')
        if not isinstance(review['findings'], list) or not all(isinstance(x, str) for x in review['findings']):
            raise ValueError('Source review findings must be concise strings without full internal records')
        real_review = load(outputs / 'real_headline_review.json')
        if (real_review['draft_sha256'] != sha(outputs / 'draft.json')
                or real_review['archive_scan_sha256'] != sha(outputs / 'draft_archive_scan.json')):
            raise ValueError('Retrieval review mismatch')
        originals = {r['source_id']: r for r in eligible_archive_rows(run)}
        withheld = {r['source_id'] for r in load(inputs / 'confirmation_provenance.json')}
        for example in real_review['examples']:
            if example['source_id'] in withheld or any(originals.get(example['source_id'], {}).get(k) != example.get(k) for k in ('text', 'normalized_text', 'normalizer_id')):
                raise ValueError('Retrieval example must be filter-eligible, exact, pre-cutoff and non-confirmation')
        from worldview_create.grouping_audit_v3 import refinement_context
        continuity = refinement_context(run)
        eligibility = load(outputs / 'construct_eligibility_review.json')
        from worldview_create.grouping_audit_v3 import eligibility_review
        ids = {r['source_id'] for rows in load(inputs / 'evidence_payload.json').values() for r in rows}
        if (eligibility != eligibility_review(load(outputs / 'draft_grouping_audit.json'), draft, ids)
                or review['eligibility_review_sha256'] != sha(outputs / 'construct_eligibility_review.json')):
            raise ValueError('Unbound candidate eligibility review')
        user = {'construction_audit': load(outputs / 'draft_grouping_audit.json'), 'continuity_review': continuity, 'task': 'refine the draft', 'instructions': (inputs / 'refinement_prompt.txt').read_text(encoding='utf-8'),
                'eligibility_review': {'omission_flags': eligibility['omission_flags'], 'instructions': eligibility['instructions']},
                'draft': draft, 'review_findings': review['findings'],
                'offline_check_findings': checks.refinement_feedback(report),
                'preview_limitations': load(outputs / 'draft_preview_limits.json'),
                'real_headline_examples': preview.feedback(real_review, partial.usable(draft)[0], checks)}
    if stage == 'refine':
        user['draft'] = load(outputs/'draft_base.json')
        user['context_dependencies'] = load(outputs/'draft_context_dependencies.json')
        user['dependency_accounting'] = load(outputs/'draft_dependency_accounting.json')
        user['dependency_projection_findings'] = load(outputs/'draft_dependency_projection.json')
        user['shared_event_vocabulary'] = vocabulary_for(run, user['draft'])
    return [{'role': 'system', 'content': (inputs / 'system_prompt.txt').read_text(encoding='utf-8')},
            {'role': 'user', 'content': json.dumps(user, ensure_ascii=False, separators=(',', ':'))}]


def process_once(run, stage, key_file, resume=False, execute_fn=None, record_use=True):
    verify(run)
    run = Path(run).resolve()
    protocol = load(run / 'protocol.json')
    if Path(__file__).resolve() != run / 'runtime/worldview_create/construction_v31.py':
        raise ValueError('Execute the frozen runner, not the mutable project source')
    from research.llm_benchmarks.worldview_budget_execution_v4 import execute, build_body
    from llm_backend.relay_stage_transport_v8 import ZCodeCLI
    from twits_mcp import workflow_settings as settings
    from llm_backend.files import digest
    from llm_backend import rate_limit
    # Copied code must retain the original shared key gate and existing stops.
    # The directory is external mutable operational state, never copied into the run.
    rate_limit.RUNTIME_DIRECTORY = Path(protocol['shared_rate_runtime_directory'])
    from llm_backend.relay_backend_v8 import key_path
    key_file=key_path(protocol['relay_backend'],protocol['project'],key_file)
    config = execution_config(protocol)
    messages = messages_for(run, stage)
    proxy = sum(len(m['content'].encode()) for m in messages) + config.max_output_tokens
    if proxy >= protocol['context_window_from_installed_metadata'] * .8:
        raise ValueError('Request exceeds conservative context proxy')
    build_body(config, messages)
    outputs = run / 'outputs'
    checkpoint = outputs / (stage + '_intent.json')
    request_hash = digest(messages)
    if checkpoint.exists():
        if not resume or load(checkpoint)['messages_sha256'] != request_hash:
            raise ValueError('Existing stage requires explicit resume with identical inputs')
    elif resume:
        raise ValueError('No existing stage to resume')
    else:
        save(checkpoint, {'at_utc': now(), 'messages_sha256': request_hash,
                          'protocol_sha256': sha(run / 'protocol.json')})
    if record_use:
        try:
            settings.mark_run_used(run, project=Path(protocol['project']))
        except Exception as exc:
            save(outputs / 'usage_tracking_warning.json', {'at_utc': now(), 'error_type': type(exc).__name__,
                'detail': 'Metadata recording failed; verified frozen processing was not rebased.'})
    result = (execute_fn or execute)(config, messages, root=outputs / stage,
        provenance={'version': VERSION, 'stage': stage, 'protocol_sha256': sha(run / 'protocol.json'),
                    'source_payload_sha256': sha(run / 'inputs/evidence_payload.json')},
        key_file=key_file,rate_controller_directory=str(Path(protocol['shared_rate_runtime_directory'])/'claude_cli'), transport=ZCodeCLI(binding=protocol['relay_backend'],runtime=protocol['shared_rate_runtime_directory'],transport=protocol['api_transport'],scheduler_policy=protocol['scheduler_policy'],job_id=digest({'run':str(run),'workflow':'worldview_creation'}),max_connect_attempts=protocol['transport']['max_connect_attempts'],
                                           normal_interval_ms=protocol['effective_settings']['normal_interval_ms'],
                                           allow_json_commentary=True,local_transport_delay_ms=protocol['effective_settings']['transport_recovery_delay_seconds']*1000))
    raw = result.record['attempt']['raw']
    save(outputs / (stage + '_raw.json'), raw)
    from worldview_create.grouping_audit_v3 import validate_audit, eligibility_review
    expected = {'worldview','construction_audit','context_dependencies','dependency_accounting'} | ({'changes','compression_review'} if stage == 'refine' else set())
    if not isinstance(raw, dict) or set(raw) != expected:
        raise ValueError('Invalid grouping envelope; response preserved for local recovery')
    if stage == 'refine' and not isinstance(raw['changes'], list):
        raise ValueError('Invalid refinement changes')
    base_worldview = raw['worldview']
    ids = {r['source_id'] for rows in load(run / 'inputs/evidence_payload.json').values() for r in rows}
    from worldview_create.upstream_dependencies_v2 import project as project_upstream
    worldview, projection = project_upstream(base_worldview, raw['context_dependencies'], raw['dependency_accounting'], ids)
    name = 'draft' if stage == 'construct' else 'refined'
    save(outputs/(name+'_base.json'),base_worldview)
    save(outputs/(name+'_context_dependencies.json'),raw['context_dependencies'])
    save(outputs/(name+'_dependency_accounting.json'),raw['dependency_accounting'])
    save(outputs/(name+'_dependency_projection.json'),projection)
    if stage == 'refine':
        from worldview_create.compression_review_v1 import validate as validate_compression
        compression = validate_compression(raw['compression_review'], load(outputs/'draft.json'), worldview, ids)
        save(outputs/'compression_review.json', raw['compression_review'])
        save(outputs/'compression_checks.json', {**compression,'raw_sha256':sha(outputs/'refine_raw.json'),'draft_sha256':sha(outputs/'draft.json'),'refined_payload_sha256':hashlib.sha256(json.dumps(worldview,sort_keys=True).encode()).hexdigest()})
    from worldview_create.grouping_recovery_v1 import normalize
    audit, recovery = normalize(raw['construction_audit'])
    validate_audit(audit, worldview, ids)
    if recovery['repairs']:
        recovery['raw_response_sha256'] = sha(outputs / (stage + '_raw.json'))
        save(outputs / (stage + '_grouping_recovery.json'), recovery)
    save(outputs / (('draft' if stage == 'construct' else 'refined') + '_grouping_audit.json'), audit)
    save(outputs / (stage + '_eligibility_review.json'), eligibility_review(audit, worldview, ids))
    schema, checks, preview, partial = modules()
    name = 'draft' if stage == 'construct' else 'refined'
    save(outputs / (name + '.json'), worldview)
    ids = {r['source_id'] for rows in load(run / 'inputs/evidence_payload.json').values() for r in rows}
    report = checks.evaluate(worldview, ids, load(run / 'inputs/lexical_diagnostic_suite.json'),
                             schema.validate, include_confirmation=stage == 'refine')
    report.update(worldview_sha256=sha(outputs / (name + '.json')),
                  suite_sha256=sha(run / 'inputs/lexical_diagnostic_suite.json'))
    save(outputs / (name + '_checks.json'), report)
    if not isinstance(worldview, dict) or not isinstance(worldview.get('topics'), list):
        raise ValueError('Incomplete worldview; saved for reconciliation')
    usable, skipped = partial.usable(worldview)
    save(outputs / (name + '_preview_limits.json'), {'skipped_rules': skipped, 'partial': bool(skipped)})
    scan = preview.scan(eligible_archive_rows(run), usable['topics'])
    save(outputs / (name + '_archive_scan.json'), scan)
    if stage == 'refine' and not report['schema_valid']:
        raise ValueError('Refinement failed schema; no automatic new request')
    return {'status': name + '_saved_requires_source_review', 'schema_valid': report['schema_valid'],
            'topics': len(worldview['topics']), 'request_id': result.request_id}


def finalize(run):
    from worldview_create.upstream_dependencies_v2 import validate_projection
    dep_run=Path(run)
    dep_ids={r['source_id'] for rows in load(dep_run/'inputs/evidence_payload.json').values() for r in rows}
    validate_projection(load(dep_run/'outputs/refined.json'),load(dep_run/'outputs/refined_context_dependencies.json'),load(dep_run/'outputs/refined_dependency_accounting.json'),dep_ids)
    from worldview_create.compression_review_v1 import validate as validate_compression
    final_run=Path(run)
    evidence_ids={r['source_id'] for rows in load(final_run/'inputs/evidence_payload.json').values() for r in rows}
    validate_compression(load(final_run/'outputs/compression_review.json'),load(final_run/'outputs/draft.json'),load(final_run/'outputs/refined.json'),evidence_ids)
    verify(run)
    run = Path(run).resolve()
    protocol = load(run / 'protocol.json')
    out = run / 'outputs'
    if (out / 'worldview.json').exists():
        raise ValueError('Finalized result already exists')
    from worldview_create.grouping_audit_v3 import validate_final_review
    validate_final_review(run)
    review = load(out / 'final_review.json')
    if (review['decision'] != 'accept' or review['blocking_issues']
            or review['accepted_sha256'] != sha(out / 'refined.json')
            or review['diagnostics_sha256'] != sha(out / 'refined_checks.json')
            or review.get('live_use_approved') is not False):
        raise ValueError('Exact final source review required; publication separate')
    checks_report = load(out / 'refined_checks.json')
    if not checks_report['schema_valid'] or checks_report['worldview_sha256'] != sha(out / 'refined.json'):
        raise ValueError('Final diagnostics mismatch')
    schema, _, _, _ = modules()
    ids = {r['source_id'] for rows in load(run / 'inputs/evidence_payload.json').values() for r in rows}
    worldview = schema.validate(load(out / 'refined.json'), ids)
    doc = {'version': protocol['workflow_version'], 'prompt_version': protocol['workflow_version'], 'schema_version': schema.SCHEMA, 'asset': protocol['asset'], 'instrument': protocol['instrument'], 'start_inclusive_utc': protocol['start_inclusive_utc'],
           'cutoff_exclusive_utc': protocol['cutoff_exclusive_utc'], 'available_at_utc': now(), 'harness': VERSION,
           'backend': protocol['effective_settings']['backend'], 'model': protocol['effective_settings']['model'],
           'reasoning_effort': protocol['effective_settings']['reasoning'],
           'source_payload_sha256': sha(run / 'inputs/evidence_payload.json'),
           'application': 'retrospective_source_bounded', 'result': worldview}
    doc['grouping_review'] = {'audit_sha256': sha(out / 'refined_grouping_audit.json'), 'review_sha256': sha(out / 'final_grouping_review.json')}
    from worldview_create.keyword_design_gate_v1 import validate as validate_keyword_design
    resolved = load(run/'settings/resolved_settings.json')
    companion = load(resource(run, resolved, resolved['asset_settings']['retrieval_companion_resource']))
    keyword_report = validate_keyword_design(run, review, base=load(out/'refined_base.json'),
        dependencies=load(out/'refined_context_dependencies.json'), view=worldview, direct=companion)
    save(out/'keyword_design_review.json', keyword_report)
    doc['retrieval_config'] = companion
    doc['provenance'] = {'keyword_design_review_sha256': sha(out/'keyword_design_review.json')}
    save(out / 'worldview.json', doc)
    reference = schema.reference_payload(worldview)
    save(out / 'reference_payload.json', reference)
    save(out / 'retrieval_rules.json', {'topics': [{k: t[k] for k in ('id', 'name', 'keyword_rules')}
                                                  for t in worldview['topics']]})
    return {'status': 'reviewed_research_result', 'topics': len(worldview['topics']), 'published': False}



def bind_parent(run,parent):
    from worldview_create.presend_continuation_v1 import prove_absent
    from research.llm_benchmarks.worldview_budget_execution_v4 import build_body
    parent=parent.resolve()
    status=load(parent/'blocked_checkpoint.json') if (parent/'blocked_checkpoint.json').exists() else {'original_recovery_deadline_utc':datetime.fromtimestamp(load(parent/'outputs/transport_supervisor.json')['no_progress_deadline'],timezone.utc).isoformat()}
    if load(run/'inputs/evidence_payload.json')!=load(parent/'inputs/evidence_payload.json'):
        raise ValueError('Parent evidence differs')
    for name in ('system_prompt.txt','construction_prompt.txt','refinement_prompt.txt','judge_prompt.txt'):
        if (run/'inputs'/name).read_bytes()!=(parent/'inputs'/name).read_bytes():raise ValueError('Parent prompt differs')
    results=list(parent.glob('outputs/construct/requests/*/result.json'))+list(parent.glob('continuations/*/execution/requests/*/result.json'))+list(parent.glob('outputs/construct_supervised/*/requests/*/result.json'))
    if not results or (parent/'outputs/draft.json').exists():raise ValueError('No absent-delivery parent to continue')
    files={};proofs=[]
    for result in results:
        folder=result.parent/'attempt';audit=folder/'audit.jsonl'
        proof=prove_absent(load(result),[__import__('json').loads(s)for s in audit.read_text().splitlines()if s],
            (folder/'response_text.txt').read_text(),load(folder/'response_metadata.json'),(folder/'stderr.redacted.txt').read_text())
        if load(result)['request']['body']!=build_body(execution_config(load(run/'protocol.json')),messages_for(run,'construct')):
            raise ValueError('Continuation request body differs')
        proofs.append(dict(result=str(result),proof=proof))
        for f in [result,audit,folder/'response_text.txt',folder/'response_metadata.json',folder/'stderr.redacted.txt']:files[str(f)]=sha(f)
    for f in [parent/'protocol.json',parent/'preparation_manifest.json',parent/'blocked_checkpoint.json',parent/'outputs/transport_supervisor.json',parent/'continuation_parent.json']:
        if f.exists():files[str(f)]=sha(f)
    parent_state=load(parent/'outputs/transport_supervisor.json')if (parent/'outputs/transport_supervisor.json').exists()else {}
    save(run/'continuation_parent.json',dict(parent=str(parent),files=files,proofs=proofs,
        retry_state=parent_state.get('stages',{}).get('construct',{}),
        no_progress_deadline=instant(status['original_recovery_deadline_utc']).timestamp(),
        parent_sources=load(parent/'protocol.json')['sources'],accepted_outputs_replayed=False))


def process(run,stage,key_file,resume=False,execute_fn=None,record_use=True):
    verify(run)
    protocol=load(Path(run)/'protocol.json')
    parent=Path(run)/'continuation_parent.json'
    if parent.exists():
        for name,expected in load(parent)['files'].items():
            if sha(name)!=expected:raise ValueError('Parent audit changed')
    if execute_fn is not None:return process_once(run,stage,key_file,resume,execute_fn,record_use)
    from llm_backend.relay_backend_v8 import key_path
    key_file=key_path(protocol['relay_backend'],protocol['project'],key_file)
    from worldview_create.transport_supervisor_v8 import supervise
    return supervise(run,stage,key_file,process_once,resume=resume)
