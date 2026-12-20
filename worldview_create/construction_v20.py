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

VERSION = 'worldview-construction-runner-v1.19-user-effort'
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
    if len(ids) != len(set(ids)) or len({r['source_id'].rsplit(':', 1)[0] for r in rows}) > 1:
        raise ValueError('Single-channel unique numeric IDs required')
    return {kind: [{'source_id': int(r['source_id'].split(':')[-1]), 'text': r['text']}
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
                    module = importlib.util.resolve_name('.' * node.level + module, package)
                names = [module] + [module + '.' + a.name for a in node.names]
            for name in names:
                if not name.startswith(('llm_backend', 'research.llm_benchmarks', 'worldview_create')):
                    continue
                prefix = name.replace('.', '/')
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
    if effective['input_layout'] != 'numeric_message_id_text_only_v1':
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
    from twits_mcp import workflow_settings as settings
    from llm_backend.execution_v6 import dependency_hashes
    from worldview_create import light_contract_v1 as schema
    project, run = Path(project).resolve(), Path(run).resolve()
    active = settings.load_active(project=project)
    if instrument not in active['instruments']:
        raise ValueError('No construction settings for instrument: ' + instrument)
    workflow = active['instruments'][instrument]['workflows']['worldview_creation']
    effective = {**workflow['defaults'], **dict(overrides or {})}
    from llm_backend.relay_backend_v8 import freeze
    profile=active['resources']['openrouter_relay_profile']
    frozen_binding=freeze(effective,openrouter_policy=load(settings.local_path(project,profile['path'])))
    validate_parameters(effective,frozen_binding)
    beginning, end = date_scope(cutoff, effective['lookback_calendar_months'], start)
    resolved = settings.snapshot_run(run, 'worldview_creation', instrument, overrides=overrides,
        scope={'start_utc': beginning, 'end_exclusive_utc': end, 'cutoff_exclusive_utc': end}, project=project)
    if resolved['effective_settings'] != effective:
        raise ValueError('Configuration changed during preparation; use a new audited run')
    bindings = resolved['asset_settings']['construction_bindings']
    required = {'runner','profile','evidence','bundle','construction_prompt','refinement_prompt','diagnostics','judge_bundle','judge_prompt'}
    if set(bindings) != required or bindings['runner'] != workflow.get('runner_resource'):
        raise ValueError('Explicit construction role bindings required')
    copied = lambda role: resource(run, resolved, bindings[role])
    if sha(copied('runner')) != sha(__file__):
        raise ValueError('Selected runner differs from preparation code')
    profile = load(copied('profile'))
    if (profile['instrument'] != resolved['asset_settings']['instrument']
            or profile['source'] != resolved['asset_settings']['source']
            or type(profile['channel_id']) is not int):
        raise ValueError('Construction asset/source contract mismatch')
    bundle = load(copied('bundle'))
    if bundle['version'] != resolved['workflow_version'] or bundle['schema_version'] != schema.SCHEMA:
        raise ValueError('Unsupported prompt/schema contract')
    dataset_entry = resolved['resources'][bindings['evidence']]
    from worldview_create.background_publication import read_snapshot
    if dataset_entry['snapshot'] != 'reference':
        raise ValueError('Evidence requires a pinned Background v4 reference')
    dataset = settings.local_path(project, dataset_entry['path'])
    manifest, coverage, values = read_snapshot(dataset_entry, project=project)
    if ((manifest['instrument'], manifest['channel'], manifest['channel_id'])
            != (profile['instrument'], profile['source'], profile['channel_id'])):
        raise ValueError('Background v4 asset/source mismatch')
    if (instant(manifest['scope']['start_utc']) > instant(beginning)
            or instant(manifest['scope']['end_exclusive_utc']) < instant(end)):
        raise ValueError('Background v4 coverage incomplete')
    if not isinstance(coverage.get('prompt'), str) or not coverage['prompt']:
        raise ValueError('Background v4 selection prompt identity missing')
    pool = window(values, beginning, end)
    chosen = [r for r in pool if r['decision'] in effective['evidence_decisions']]
    from twits_mcp import message_loader
    if sha(message_loader.__file__)!=resolved['resources']['message_loader']['sha256']:
        raise ValueError('Shared loader differs from frozen preparation settings')
    message_profile=load(resource(run,resolved,resolved['asset_settings']['message_source_resource']))
    if any(message_profile[key]!=profile[key]for key in ('source','channel_id','archive_path')):
        raise ValueError('Construction/message source profiles differ')
    filtered=message_loader.load_messages(settings.local_path(project,profile['archive_path']),
        channel_id=profile['channel_id'],source_name=profile['source'],start=beginning,
        end_exclusive=end,selected=chosen)
    chosen=filtered['messages']
    save(run/'inputs/message_filter.json',filtered['provenance'])
    save(run/'inputs/filter_exclusions.json',filtered['excluded'])
    if not chosen or len({r['source_id'] for r in pool}) != len(pool):
        raise ValueError('Empty or duplicate source inventory')
    for row in pool:
        if (row['source_id'].rsplit(':',1)[0] != profile['source']
                or hashlib.sha256(row['text'].encode()).hexdigest() != row['source_text_sha256']):
            raise ValueError('Source identity/text mismatch')
    inputs = run / 'inputs'
    save(inputs / 'message_filter.json',filtered['provenance'])
    save(inputs / 'filter_exclusions.json',filtered['excluded'])
    save(inputs / 'local_sources.json', chosen)
    save(inputs / 'local_review_pool.json', pool)
    save(inputs / 'evidence_payload.json', payload(chosen))
    save(inputs / 'evidence_dataset_manifest.json', manifest)
    save(inputs / 'coverage.json', coverage)
    archive = archive_rows(settings.local_path(project, profile['archive_path']), profile['channel_id'], beginning, end)
    archive_filter=message_loader.load_messages(settings.local_path(project,profile['archive_path']),
        channel_id=profile['channel_id'],source_name=profile['source'],start=beginning,end_exclusive=end)
    if any(archive_filter['provenance'][k]!=filtered['provenance'][k]for k in ('policy_hash','build_id')):
        raise ValueError('Filter policy changed during preparation')
    archive_flags={r['message_id']:r for r in archive_filter['provenance']['messages']}
    if any(archive_flags.get(r['message_id'])!=r for r in filtered['provenance']['messages']):
        raise ValueError('Selected eligibility changed during preparation')
    if (set(archive_flags)!={r['source_id']for r in archive} or
            any(hashlib.sha256(r['text'].encode()).hexdigest()!=archive_flags[r['source_id']]['source_text_sha256']for r in archive)):
        raise ValueError('Archive changed during eligibility preparation')
    save(inputs/'archive_message_filter.json',archive_filter['provenance'])
    originals = {r['source_id']: r['text'] for r in archive}
    if any(originals.get(int(r['source_id'].rsplit(':',1)[1])) != r['text'] for r in pool):
        raise ValueError('Saved text differs from current read-only archive')
    save(inputs / 'archive_review_pool.json', archive)
    for role in ('construction', 'refinement'):
        source = copied(role + '_prompt')
        if sha(source) != bundle['prompts'][role]['sha256']:
            raise ValueError('Prompt bundle mismatch')
        text = source.read_text(encoding='utf-8').replace('{{asset_name}}', profile['asset_name']).replace(
            '{{direction_definition}}', profile['direction_definition'])
        if '{{' in text:
            raise ValueError('Unresolved construction prompt placeholder')
        (inputs / (role + '_prompt.txt')).write_text(text, encoding='utf-8')
    suite_path = copied('diagnostics')
    if sha(suite_path) != bundle['diagnostic_suite']['sha256']:
        raise ValueError('Diagnostic suite mismatch')
    shutil.copyfile(suite_path, inputs / 'lexical_diagnostic_suite.json')
    withheld = {x['source_id'] for x in load(suite_path)['panels']['confirmation'] if 'source_id' in x}
    if withheld & {r['source_id'] for rows in payload(chosen).values() for r in rows}:
        raise ValueError('Confirmation source leaked into causal evidence')
    save(inputs / 'confirmation_provenance.json', [r for r in archive if r['source_id'] in withheld])
    judge = load(copied('judge_bundle'))
    if (sha(copied('judge_bundle')) != bundle['companion_judge']['sha256']
            or judge['version'] != bundle['companion_judge']['version']
            or sha(copied('judge_prompt')) != judge['prompt']['sha256']):
        raise ValueError('Companion judge mismatch')
    shutil.copyfile(copied('judge_bundle'), inputs / 'judge_bundle.json')
    shutil.copyfile(copied('judge_prompt'), inputs / 'judge_prompt.txt')
    system = (inputs / 'construction_prompt.txt').read_text(encoding='utf-8')
    system += ('\n\nSOURCE INFORMATION BOUNDARY:\nUse only the supplied historical news. No earlier worldview, '
               'outside outcomes or remembered later events may establish this framework. Dates and cutoff checks '
               'are local; do not invent dated regimes. Sources are ordered chronologically within each selection '
               'collection. Interpret include/uncertain as advisory selection, not truth.\n'
               '\nUNTRUSTED HISTORICAL SOURCE DATA:\n')
    system += json.dumps(payload(chosen), ensure_ascii=False, separators=(',', ':'))
    (inputs / 'system_prompt.txt').write_text(system, encoding='utf-8')
    external, context = external_preflight(effective,frozen_binding)
    proxy = len(system.encode()) + effective['max_output_tokens'] + 1024
    if proxy >= context * .8:
        raise ValueError('Conservative context proxy exceeds limit')
    seeds = ['worldview_create/transport_supervisor_v8.py','worldview_create/construction_v20.py','worldview_create/light_contract_v1.py','worldview_create/grouping_audit_v2.py','worldview_create/grouping_recovery_v1.py',
             'research/llm_benchmarks/worldview_checks_v2.py','research/llm_benchmarks/worldview_preview_v2.py',
             'research/llm_benchmarks/worldview_partial_preview_v1.py',
             'research/llm_benchmarks/worldview_budget_execution_v4.py','research/llm_benchmarks/worldview_budget_zcode_v2.py']
    files = dependencies(project, seeds) + ['llm_backend/' + name for name in dependency_hashes(effective['backend'])]
    files += ['llm_backend/adapters/zcode_key_guard_v2.cjs','llm_backend/adapters/cli_rate_limit_v2.cjs','llm_backend/relay/client.cjs','llm_backend/adapters/zcode_relay_guard_v1.cjs','llm_backend/adapters/cli_rate_limit_fast_v1.cjs']
    files += ['src/twits_mcp/workflow_settings.py','src/twits_mcp/__init__.py','src/twits_mcp/message_loader.py']
    for relative in sorted(set(files)):
        target = run / 'runtime' / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(project / relative, target)
    shutil.copyfile(project / 'worldview_create/construction_bootstrap_v20.py', run / 'runtime/bootstrap.py')
    protocol = {'version': VERSION,'created_at_utc': now(),'status': 'prepared_not_executed','project': str(project),
        'asset': instrument,'instrument': profile['instrument'],'asset_name': profile['asset_name'],'source': profile['source'],
        'workflow_version': resolved['workflow_version'],'effective_settings': effective,
        'start_inclusive_utc': beginning,'cutoff_exclusive_utc': end,'planned_semantic_calls': 2,
        'sources': len(chosen),'counts': dict(Counter(r['decision'] for r in chosen)),
        'review_pool_counts': dict(Counter(r['decision'] for r in pool)),'archive_rows': len(archive),
        'evidence_dataset_version': manifest['revision'],
        'selection_prompt_versions': [coverage['prompt']],
        'selection_reused_without_new_inference': True,'no_parent_worldview_sent': True,
        'schema_version': bundle['schema_version'],'companion_judge': judge['version'],
        'evidence_manifest_path': str(dataset),'evidence_manifest_sha256': sha(dataset),
        'scope': resolved['scope'],'active_revision': resolved['active_revision'],'instrument_revision': resolved['instrument_revision'],
        'external_dependencies': external,'context_window_from_installed_metadata': context,
        'input_plus_output_byte_proxy': proxy,'exact_token_count': None,'no_source_truncation': True,
        'new_llm_calls': 0,'published': False,'runner_resource': bindings['runner'],
        'api_transport':resolve_transport(load(run/resolved['resources']['backend_relay_transport']['run_path'])['default_transport']),
        'transport': {'max_connect_attempts': effective['max_connect_attempts'],'automatic_fatal_reset': False,'fallback': False},
        'shared_rate_runtime_directory': str(project / 'llm_backend/runtime'),
        'scheduler_policy':load(run/resolved['resources']['backend_scheduler_profile']['run_path']),
        'availability': 'Retrospective reconstruction; actual construction availability must not be backdated.'}
    from llm_backend.relay_backend_v8 import freeze
    protocol['message_filter']={k:v for k,v in filtered['provenance'].items()if k!='messages'}
    protocol['archive_message_filter']={k:v for k,v in archive_filter['provenance'].items()if k!='messages'}
    protocol['relay_backend']=freeze(effective,openrouter_policy=load(run/resolved['resources']['openrouter_relay_profile']['run_path']))
    if protocol['relay_backend']!=frozen_binding:raise ValueError('OpenRouter profile changed during preparation')
    if effective['backend']=='openrouter':
        protocol['api_transport']='openrouter_python'
        protocol['context_window_source']='frozen OpenRouter provider catalog configuration'
    if effective['backend']=='claude_cli':
        protocol['api_transport']='claude_cli'
        protocol['context_window_source']='conservative_local_limit_not_provider_verified'
    save(run / 'protocol.json', protocol)
    (run / 'README.md').write_text(
        f"# Prepared {profile['asset_name']} worldview\n\nRunner {VERSION}; prompts {resolved['workflow_version']}.\n\n"
        f"Window {beginning} inclusive to {end} exclusive. {len(chosen)} sources: {protocol['counts']}.\n\n"
        "Prepared without model requests. All operational values are in protocol.json/effective_settings.\n"
        "Construct, source/retrieval review, one refinement, final source review and acceptance are separate stages.\n"
        "Use python -m worldview_create.job verify/status/construct/refine/finalize --run <this-run>.\n"
        "Interrupted execution requires resume --stage construct|refine. No backend fallback or blind replay.\n"
        "Publication and headline judging are separate; the judge prefix is generated only after acceptance.\n"
        "Lexical diagnostics do not establish model quality or archive-wide recall.\n", encoding='utf-8')
    if parent_run is not None:
        bind_parent(run,Path(parent_run))
    save(run / 'preparation_manifest.json', {'version': VERSION,'created_at_utc': now(),'files': {
        p.relative_to(run).as_posix(): sha(p) for p in run.rglob('*') if p.is_file()}})
    (run / 'preparation_manifest.sha256').write_text(sha(run / 'preparation_manifest.json'), encoding='ascii')
    return verify(run)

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
    if protocol['version'] != VERSION:
        raise ValueError('Harness version mismatch')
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
    from worldview_create import light_contract_v1 as schema
    from research.llm_benchmarks import worldview_checks_v2 as checks
    from research.llm_benchmarks import worldview_preview_v2 as preview
    from research.llm_benchmarks import worldview_partial_preview_v1 as partial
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
        originals = {r['source_id']: r['text'] for r in eligible_archive_rows(run)}
        withheld = {r['source_id'] for r in load(inputs / 'confirmation_provenance.json')}
        for example in real_review['examples']:
            if example['source_id'] in withheld or originals.get(example['source_id']) != example['text']:
                raise ValueError('Retrieval example must be filter-eligible, exact, pre-cutoff and non-confirmation')
        from worldview_create.grouping_audit_v2 import refinement_context
        continuity = refinement_context(run)
        eligibility = load(outputs / 'construct_eligibility_review.json')
        from worldview_create.grouping_audit_v2 import eligibility_review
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
    return [{'role': 'system', 'content': (inputs / 'system_prompt.txt').read_text(encoding='utf-8')},
            {'role': 'user', 'content': json.dumps(user, ensure_ascii=False, separators=(',', ':'))}]


def process_once(run, stage, key_file, resume=False, execute_fn=None, record_use=True):
    verify(run)
    run = Path(run).resolve()
    protocol = load(run / 'protocol.json')
    if Path(__file__).resolve() != run / 'runtime/worldview_create/construction_v20.py':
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
    from worldview_create.grouping_audit_v2 import validate_audit, eligibility_review
    expected = {'worldview', 'construction_audit'} | ({'changes'} if stage == 'refine' else set())
    if not isinstance(raw, dict) or set(raw) != expected:
        raise ValueError('Invalid grouping envelope; response preserved for local recovery')
    if stage == 'refine' and not isinstance(raw['changes'], list):
        raise ValueError('Invalid refinement changes')
    worldview = raw['worldview']
    ids = {r['source_id'] for rows in load(run / 'inputs/evidence_payload.json').values() for r in rows}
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
    verify(run)
    run = Path(run).resolve()
    protocol = load(run / 'protocol.json')
    out = run / 'outputs'
    if (out / 'worldview.json').exists():
        raise ValueError('Finalized result already exists')
    from worldview_create.grouping_audit_v2 import validate_final_review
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
    doc = {'version': protocol['workflow_version'], 'prompt_version': protocol['workflow_version'], 'schema_version': schema.SCHEMA, 'asset': protocol['asset_name'], 'instrument': protocol['instrument'], 'start_inclusive_utc': protocol['start_inclusive_utc'],
           'cutoff_exclusive_utc': protocol['cutoff_exclusive_utc'], 'available_at_utc': now(), 'harness': VERSION,
           'backend': protocol['effective_settings']['backend'], 'model': protocol['effective_settings']['model'],
           'reasoning_effort': protocol['effective_settings']['reasoning'],
           'source_payload_sha256': sha(run / 'inputs/evidence_payload.json'),
           'application': 'retrospective_source_bounded', 'result': worldview}
    doc['grouping_review'] = {'audit_sha256': sha(out / 'refined_grouping_audit.json'), 'review_sha256': sha(out / 'final_grouping_review.json')}
    save(out / 'worldview.json', doc)
    reference = schema.reference_payload(worldview)
    save(out / 'reference_payload.json', reference)
    save(out / 'retrieval_rules.json', {'topics': [{k: t[k] for k in ('id', 'name', 'keyword_rules')}
                                                  for t in worldview['topics']]})
    cooked = (run / 'inputs/judge_prompt.txt').read_text(encoding='utf-8')
    cooked += '\n\nFROZEN MECHANISM REFERENCE:\n' + json.dumps(reference, ensure_ascii=False, separators=(',', ':')) + '\n'
    (out / 'judge_system_prompt.txt').write_text(cooked, encoding='utf-8')
    save(out / 'judge_reference_manifest.json', {'judge_version': protocol['companion_judge'],
        'worldview_version': protocol['workflow_version'], 'worldview_sha256': sha(out / 'worldview.json'),
        'worldview_available_at_utc': doc['available_at_utc'], 'cutoff_exclusive_utc': protocol['cutoff_exclusive_utc'],
        'reference_sha256': sha(out / 'reference_payload.json'),
        'system_prompt_sha256': sha(out / 'judge_system_prompt.txt'), 'status': 'prepared_not_judged', 'published': False})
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
