"""Publish v2.1 incremental Gold Background with accurate pipeline and lineage tags."""
import argparse
import json
import os
from pathlib import Path
import re

from llm_backend.files import save
from worldview_create import background_publication as store
from worldview_judge.unattended_state_v2 import run_lock
from . import workflow_settings as settings

JOURNAL = Path('_journal/BACKGROUND_PUBLICATION_CHANGELOG.jsonl')


def reference(path, project):
    return {'path': path.relative_to(project).as_posix(), 'sha256': settings.digest(path.read_bytes())}


def publish(run, revision, *, reason, expected_index_sha256=None, project=store.PROJECT, dry_run=False):
    project, run = Path(project).resolve(), Path(run).resolve()
    if not re.fullmatch(r'v4-[a-z0-9-]+', revision) or not reason.strip():
        raise ValueError('Provide a v4 revision ID and publication reason')
    if not run.is_relative_to(project):
        raise ValueError('Background run must be inside the project')
    from worldview_create.background_job_v21 import verify
    verify(run)
    frozen = settings.verify_snapshot(run, project=project)
    if (frozen['asset'], frozen['workflow']) != ('gold', 'asset_background'):
        raise ValueError('A frozen Gold Background run is required')
    result = run / 'consolidated'
    summary_path = result / 'summary.json'
    summary = settings.read(summary_path)
    if (summary['prompt'] != frozen['workflow_version'] or summary['scope'] != frozen['scope']
            or summary['settings_revision'] != frozen['instrument_revision'] or summary['pending'] != 0
            or any(summary[k] != frozen['effective_settings'][k] for k in ('backend', 'model', 'reasoning'))):
        raise ValueError('Completed result does not match frozen Gold settings')
    for name, expected in summary['files'].items():
        if Path(name).name != name or settings.digest((result / name).read_bytes()) != expected:
            raise ValueError('Gold Background output hash mismatch')
    prepared = settings.read(run / 'processing/manifest.json')
    inputs = settings.read(run / 'selection/inputs.json')
    selection = settings.read(run / 'selection/manifest.json')
    from llm_backend.files import digest as object_digest
    if (selection['input_hash'] != object_digest(inputs)
            or selection['prepared_manifest_sha256'] != reference(run / 'processing/manifest.json', project)['sha256']
            or prepared['files']['candidates.jsonl'] != reference(run / 'processing/candidates.jsonl', project)['sha256']):
        raise ValueError('Gold Background candidate seal mismatch')
    candidates = [json.loads(line) for line in (run / 'processing/candidates.jsonl').read_bytes().splitlines()]
    if inputs['sources'] != candidates:
        raise ValueError('Gold Background results must use the sealed candidate inputs')
    originals = {row['source_id']: row for row in candidates}
    decisions_path = result / 'decisions.jsonl'
    decisions = [json.loads(line) for line in decisions_path.read_bytes().splitlines()]
    if (len(originals) != len(candidates) or len(decisions) != len(originals)
            or {row['source_id'] for row in decisions} != set(originals)
            or any(row[key] != originals[row['source_id']][key]
                   for row in decisions for key in ('text', 'source_text_sha256', 'publication_time', 'permalink'))):
        raise ValueError('Gold Background results differ from the sealed original messages')
    from worldview_create.background_reuse_v1 import read_reuse
    cached = read_reuse(run, candidates)
    by_id = {row['source_id']:row for row in decisions}
    for sid, original in cached.items():
        if any(by_id[sid].get(key) != original.get(key) for key in (
                'decision','reason','execution_request_id','selection_available_at_utc','reused_from')):
            raise ValueError('Reused judgment was changed during consolidation')
    if summary['reused_count'] != len(cached) or summary['newly_judged_count'] != len(decisions)-len(cached):
        raise ValueError('Consolidated reuse counts differ')
    filters = prepared['message_filter']
    policy = filters['policy']
    descriptor = {
        'schema': store.SCHEMA, 'status': 'complete', 'revision': revision,
        'instrument': store.SCOPE[0], 'channel': store.SCOPE[1], 'channel_id': store.SCOPE[2],
        'published_at_utc': settings.now(), 'scope': summary['scope'],
        'run_id': run.name, 'pipeline_version': summary['pipeline_version'],
        'lineage': {'reuse': settings.read(run/'reuse/manifest.json'),
                    'newly_judged_count': summary['newly_judged_count']},
        'summary': reference(summary_path, project), 'decisions': reference(decisions_path, project),
        'message_filter': {'loader_version': filters['loader_version'],
            'policy_hash': filters['policy_hash'], 'build_id': filters['build_id'],
            'digest_version': policy['digest_filter'], 'threshold_percent': round(policy['threshold'] * 100, 8),
            'window_minutes': policy['window_minutes'], 'counts': filters['counts']},
    }
    if dry_run:
        return {'status':'validated_not_published','descriptor':descriptor,'new_model_calls':0}
    index_path = project / store.INDEX
    lock = index_path.parent / '.publication-lock'
    lock.mkdir(exist_ok=True)
    with run_lock(lock):
        index, prior_sha = store.read_index(project)
        if prior_sha != expected_index_sha256:
            raise ValueError('Gold Background publication index changed')
        target = index_path.parent / revision / 'publication.json'
        if target.exists():
            saved = settings.read(target)
            descriptor['published_at_utc'] = saved['published_at_utc']
            if descriptor != saved:
                raise ValueError('Gold Background revision already exists with different content')
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            save(target, descriptor)
        selected = reference(target, project)
        store.read_snapshot(selected, project=project)
        if index.get('gold_marketfeed_default') == 'v4' and index.get('v4', {}).get('snapshot') == selected:
            return descriptor
        previous = index.get('v4', {}).get('active_revision') if index.get('gold_marketfeed_default') == 'v4' else store.LEGACY_REVISION
        old_v4 = index.get('v4', {})
        history = old_v4.get('historical_revisions', [])
        prior_v4 = old_v4.get('active_revision')
        if prior_v4 and prior_v4 != revision and prior_v4 not in history:
            history.append(prior_v4)
        index['gold_marketfeed_default'] = 'v4'
        index['v3'].pop('default_for', None)
        index['v4'] = {'active_revision': revision, 'default_for': 'GC1!/marketfeed',
                      'snapshot': selected, 'historical_revisions': [r for r in history if r != revision]}
        event = {'at_utc': settings.now(), 'previous_revision': previous, 'revision': revision,
                 'reason': reason.strip(), 'prior_index_sha256': prior_sha, 'snapshot': selected}
        journal = project / JOURNAL
        journal.parent.mkdir(parents=True, exist_ok=True)
        with journal.open('a', encoding='utf8') as handle:
            handle.write(json.dumps({**event, 'status': 'prepared'}, ensure_ascii=False) + '\n')
            handle.flush()
            os.fsync(handle.fileno())
            save(index_path, index)
            handle.write(json.dumps({**event, 'status': 'selected',
                                     'index_sha256': store.read_index(project)[1]}, ensure_ascii=False) + '\n')
            handle.flush()
            os.fsync(handle.fileno())
    return descriptor


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    actions=parser.add_subparsers(dest='action',required=True)
    actions.add_parser('identity')
    for action in ('validate','publish'):
        p=actions.add_parser(action)
        p.add_argument('--run',required=True,type=Path)
        p.add_argument('--revision',required=True)
        p.add_argument('--reason',default='Offline publication validation')
        p.add_argument('--expected-index-sha256',required=action=='publish')
    args=parser.parse_args()
    if args.action=='identity':print(store.read_index()[1])
    else:print(json.dumps(publish(args.run,args.revision,reason=args.reason,
        expected_index_sha256=args.expected_index_sha256,dry_run=args.action=='validate'),indent=2))


if __name__=='__main__':main()
