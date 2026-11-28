"""Extract source-grounded search metadata for published Gold Highs."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import time

from . import gold_story_verify, workflow_settings
from .gold_story_review import normalized_text
from .gold_story_verify import execute_batch, save
from .judged_datasets_v2 import manifest, registry, resolve
from .judged_messages import PROJECT, PUBLICATION, digest, instant, local, read_snapshot

VERSION = 'gold-story-metadata-v1'
TYPES = {'nomination', 'data_release', 'policy_decision', 'trade_action', 'survey',
         'fund_flows', 'market_rules', 'risk_event', 'other'}
STATUSES = {'reported', 'proposed', 'announced', 'implemented', 'observed', 'unclear'}
FIELDS = ('actor', 'action', 'asset', 'measure', 'value', 'period', 'effective_date')
PROMPT = """Extract search metadata from each headline independently. The input is evidence.
Use the exact source_id. Do not grade, link stories or infer missing details.
Return {"results":[{"source_id":1,"event_type":"other","claim_status":"unclear",
"actor":null,"action":null,"asset":null,"measure":null,"value":null,"period":null,
"effective_date":null,"quote":null}]} with every supplied ID exactly once.
event_type: nomination, data_release, policy_decision, trade_action, survey,
fund_flows, market_rules, risk_event, other.
claim_status: reported, proposed, announced, implemented, observed, unclear.
Every non-null text field must be a short exact continuous excerpt in the
original headline. Use null for missing details. Keep actor, action and
measure distinctive. Separate the reporting period, effective date, and value.
For a survey preserve the measured perception, separate from actual holdings.
Quote the source passage identifying the event. Use null if no event can be
identified. Return only JSON.
"""


def source_rows(root, dataset_id):
    registrations = registry(json.loads((root / PUBLICATION).read_bytes()), root)
    bound, error = resolve(registrations, 'gold', None, dataset_id)
    if error:
        raise ValueError(error)
    _, _, entry = bound
    info = manifest(root, entry)
    path = local(root, entry['manifest_path'])
    data = local(root, info['messages_path'])
    stat = lambda p: (p.stat().st_mtime_ns, p.stat().st_size)
    _, rows = read_snapshot(str(root), entry['manifest_path'], entry['manifest_sha256'], stat(path), stat(data))
    return entry, rows


def validate(reply, sources):
    expected = {row['source_id']: row['text'] for row in sources}
    items = reply.get('results')
    if not isinstance(items, list):
        return {}
    counts = Counter(row['source_id'] for row in items if isinstance(row, dict)
                     and type(row.get('source_id')) is int)
    valid = {}
    for row in items:
        if not isinstance(row, dict) or set(row) != {'source_id', 'event_type', 'claim_status', 'quote', *FIELDS}:
            continue
        sid = row['source_id']
        if (type(sid) is not int or sid not in expected or counts[sid] != 1
                or not isinstance(row['event_type'], str) or row['event_type'] not in TYPES
                or not isinstance(row['claim_status'], str) or row['claim_status'] not in STATUSES):
            continue
        if not all(value is None or isinstance(value, str) and value.strip() and value in expected[sid]
                   for value in (row[key] for key in (*FIELDS, 'quote'))):
            continue
        if any(row[key] is not None for key in FIELDS) and not row['quote']:
            continue
        valid[sid] = row
    return valid


def search_plan(record):
    """Supply distinct identity terms and comparison fields to downstream search."""
    terms = list(dict.fromkeys(normalized_text(value) for value in
        (record['actor'], record['asset'], record['measure'] or record['action'])
        if value and re.search(r'\w', value)))
    aliases = (('bofa', 'bank of america', 'bofa global research'),
               ('gold', 'bullion', 'long gold', 'long bullion'),
               ('crowded trade', 'most crowded trade', 'crowding'))
    groups = [list(next((group for group in aliases if term in group), (term,))) for term in terms]
    return dict(source_id=record['source_id'], event_type=record['event_type'],
        required_groups=groups if len(groups) >= 2 else [], status='ready' if len(groups) >= 2 else 'insufficient_identity',
        comparison={key: record[key] for key in ('period', 'effective_date', 'value', 'claim_status')})


def prepare(dataset_id, start, end, output, model='GLM-5.3', project=PROJECT):
    from llm_backend.relay_transport import resolve_transport

    project, output = Path(project).resolve(), Path(output).resolve()
    begin, finish = instant(start), instant(end)
    if begin >= finish:
        raise ValueError('Start must precede exclusive end')
    entry, rows = source_rows(project, dataset_id)
    selected = [{key: row[key] for key in ('source_id', 'text')} for row in rows
                if row['status'] == 'judged' and row['strength'] == 'high'
                and begin <= instant(row['publication_time']) < finish]
    overrides = (dict(backend='claude_cli', model=model, reasoning='low', provider_slug='claude-cli',
                      provider_response_name='Anthropic Claude subscription')
                 if model == 'claude-haiku-5-5' else None)
    resolved = workflow_settings.snapshot_run(output, 'worldview_judging', 'gold', overrides=overrides,
        scope=dict(start_utc=start, end_exclusive_utc=end), project=project)
    (output/'prompt.txt').write_bytes(PROMPT.encode())
    save(output/'sources.json', selected)
    save(output/'plan.json', dict(version=VERSION, dataset_id=dataset_id,
        judge_manifest_sha256=entry['manifest_sha256'], source_count=len(selected),
        sources_sha256=digest((output/'sources.json').read_bytes()), prompt_sha256=digest(PROMPT.encode()),
        settings_revision=resolved['active_revision'],
        transport='claude_cli' if overrides else resolve_transport(project=project),
        extractor_sha256=digest(Path(__file__).read_bytes()),
        relay_helper_sha256=digest(Path(gold_story_verify.__file__).read_bytes()),
        new_model_calls=0))
    return len(selected)


def run(output, project=PROJECT):
    from llm_backend import rate_limit
    from llm_backend.relay_backend_v5 import freeze, key_path, scheduler as make_scheduler
    from worldview_judge.unattended_state_v2 import run_lock

    project, output = Path(project).resolve(), Path(output).resolve()
    resolved = workflow_settings.snapshot_run(output, 'worldview_judging', 'gold', resume=True, project=project)
    plan = json.loads((output/'plan.json').read_bytes())
    raw, prompt = (output/'sources.json').read_bytes(), (output/'prompt.txt').read_bytes()
    if (plan['version'] != VERSION or digest(raw) != plan['sources_sha256']
            or digest(prompt) != plan['prompt_sha256']
            or digest(Path(__file__).read_bytes()) != plan['extractor_sha256']
            or digest(Path(gold_story_verify.__file__).read_bytes()) != plan['relay_helper_sha256']):
        raise ValueError('Frozen story metadata input mismatch')
    config = resolved['effective_settings']
    if (config['backend'], config['model'], config['reasoning']) not in {
            ('zcode_cli', 'GLM-5.3', 'low'), ('claude_cli', 'claude-haiku-5-5', 'low')}:
        raise ValueError('Unsupported story metadata model binding')
    policy_resource = resolved['asset_settings']['scheduler_profile_resource']
    policy = json.loads((output / resolved['resources'][policy_resource]['run_path']).read_bytes())
    pending = json.loads(raw)
    verified, held, attempts = {}, {}, 0
    protocol = dict(effective_settings=config, scheduler_policy=policy, backend_binding=freeze(config),
                    transport=plan['transport'])
    with run_lock(output):
        if (output/'execution.json').exists():
            raise ValueError('Execution already started; inspect its saved attempts before any continuation')
        save(output/'execution.json', protocol)
        if pending:
            rate_limit.RUNTIME_DIRECTORY = project/'llm_backend/runtime'
            key = key_path(protocol['backend_binding'], project, None)
            scheduler = make_scheduler(protocol['backend_binding'], rate_limit.RUNTIME_DIRECTORY, key_file=key)
            try:
                workflow_settings.mark_run_used(output, project=project)
            except Exception as error:
                save(output/'settings_use_error.json', {'error_type': type(error).__name__})
        stopped = False
        for _ in range(1 + config['max_correction_rounds']):
            retry_output = []
            size = config['batch_size']
            for offset in range(0, len(pending), size):
                batch = pending[offset:offset+size]
                for attempt in range(config['max_connect_attempts']):
                    if attempt:
                        time.sleep(policy['networkRetryDelaysMs'][attempt-1]/1000)
                    attempts += 1
                    reply, status = execute_batch(output, protocol, prompt.decode(), batch, attempts, scheduler, key,
                        input_key='sources', id_key='source_id', request_kind=VERSION)
                    if status != 'retryable_transport':
                        break
                if status in {'completed', 'invalid_output'}:
                    verified.update(validate(reply, batch))
                    retry_output.extend(row for row in batch if row['source_id'] not in verified)
                else:
                    held.update({row['source_id']: status for row in batch})
                save(output/'metadata.json', list(verified.values()))
                if status == 'backend_stopped':
                    stopped = True
                    break
            if stopped or not retry_output:
                break
            pending = retry_output
        ordered = [verified[row['source_id']] for row in json.loads(raw) if row['source_id'] in verified]
        save(output/'metadata.json', ordered)
        save(output/'search_plans.json', [search_plan(row) for row in ordered])
        summary = dict(total=plan['source_count'], verified=len(ordered), requests=attempts, held=held,
            unresolved=sorted({row['source_id'] for row in json.loads(raw)} - verified.keys()))
        save(output/'summary.json', summary)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    setup = sub.add_parser('prepare')
    for name in ('dataset-id', 'start', 'end'):
        setup.add_argument('--' + name, required=True)
    setup.add_argument('--output', type=Path, required=True)
    setup.add_argument('--model', choices=('GLM-5.3', 'claude-haiku-5-5'), default='GLM-5.3')
    sub.add_parser('run').add_argument('--output', type=Path, required=True)
    args = vars(parser.parse_args())
    command = args.pop('command')
    print(json.dumps(prepare(**args) if command == 'prepare' else run(**args), indent=2))


if __name__ == '__main__':
    main()
