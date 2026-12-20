"""Publish a reviewed Nasdaq-100 Background with exact source and decision lineage."""
import argparse
from collections import Counter
import json
import os
from pathlib import Path
import re

from llm_backend.files import save
from worldview_create import background_publication as store, evidence_selection as selection
from worldview_create.background_job_universal_v14 import verify
from worldview_judge.unattended_state_v2 import run_lock
from . import workflow_settings as settings
from .message_reader import load_messages


JOURNAL = Path('_journal/BACKGROUND_PUBLICATION_CHANGELOG.jsonl')
ORIGINAL = ('text', 'source_text_sha256', 'publication_time', 'permalink')


def reference(path, project):
    return {'path': path.relative_to(project).as_posix(), 'sha256': selection.sha(path)}


def validate(run, reviewed, pilot, project):
    protocol = verify(run)
    if protocol['asset'] != 'ndx' or protocol['source'] != store.NQ_SCOPE[1]:
        raise ValueError('Frozen Nasdaq-100 MarketFeed run required')
    _, manifest, inputs, _ = selection.verified(run / 'selection')
    summary = settings.read(run / 'summary.json')
    decisions = run / 'decisions.jsonl'
    if (summary['pending'] != 0 or selection.sha(decisions) != summary['files']['decisions.jsonl']
            or selection.sha(run / 'pending.jsonl') != summary['files']['pending.jsonl']
            or selection.rows(run / 'pending.jsonl')):
        raise ValueError('Incomplete or changed Nasdaq-100 decisions')
    originals = {row['source_id']: row for row in inputs['sources']}
    raw = selection.rows(decisions)
    rows = {row['source_id']: row for row in raw}
    if (len(rows) != len(raw) or rows.keys() != originals.keys()
            or dict(Counter(row['decision'] for row in raw)) != summary['counts']
            or any(any(row[key] != originals[sid][key] for key in ORIGINAL) for sid, row in rows.items())):
        raise ValueError('Nasdaq-100 decisions differ from sealed original inputs')
    for row in rows.values():
        row['origin_run_id'] = Path(row.get('reused_from', {}).get('run', run.name)).name

    reviewed_summary = settings.read(reviewed / 'summary.json')
    for relative, expected in reviewed_summary['lineage'].items():
        if selection.sha(settings.local_path(project, relative)) != expected:
            raise ValueError('Reviewed Background lineage changed')
    selected_path = reviewed / 'selected_background.jsonl'
    if (selection.sha(selected_path) != reviewed_summary['files'][selected_path.name]
            or reviewed_summary['scope'] != summary['scope']):
        raise ValueError('Reviewed Background scope or selection changed')
    selected = selection.rows(selected_path)
    selected_ids = {row['source_id'] for row in selected}
    if len(selected_ids) != len(selected) or len(selected) != reviewed_summary['selected_count']:
        raise ValueError('Reviewed Background selection count mismatch')
    pilot_protocol = verify(pilot)
    pilot_summary = settings.read(pilot / 'summary.json')
    pilot_path = pilot / 'decisions.jsonl'
    if (pilot_protocol['asset'] != 'ndx' or pilot_summary['pending'] != 0
            or selection.sha(pilot_path) != pilot_summary['files'][pilot_path.name]):
        raise ValueError('Nasdaq-100 review pilot changed')
    pilot_rows = {row['source_id']: row for row in selection.rows(pilot_path)}
    manual = []
    for row in selected:
        sid = row['source_id']
        prior = rows.get(sid)
        if row['decision'] != 'include' or (prior and any(prior[key] != row[key] for key in ORIGINAL)):
            raise ValueError('Reviewed Background original differs from run')
        addition = row.get('addition_source')
        if addition == 'manual_review_original_filter_miss' and prior is None and not row.get('execution_request_id'):
            rows[sid] = {**row, 'origin_run_id': reviewed.name}
            manual.append(row)
        elif addition == 'v3_pilot_confirmed_original_v2_exclusion' and prior and prior['decision'] == 'exclude':
            proof = pilot_rows.get(sid, {})
            if any(proof.get(key) != row.get(key) for key in (*ORIGINAL, 'decision', 'reason',
                    'execution_request_id', 'selection_available_at_utc')):
                raise ValueError('Reviewed decision differs from the frozen Nasdaq-100 pilot')
            rows[sid] = {**row, 'origin_run_id': pilot.parent.name}
        elif not prior or any(prior.get(key) != row.get(key) for key in (
                'decision', 'reason', 'execution_request_id', 'selection_available_at_utc')):
            raise ValueError('Reviewed decision has no matching provenance')
    if {sid for sid, row in rows.items() if row['decision'] == 'include'} != selected_ids:
        raise ValueError('Publication would change the reviewed selection')

    filters = settings.read(run / 'processing/filter_provenance.json')
    if manual:
        _, channel, channel_id = store.NQ_SCOPE
        loaded = load_messages(project / 'data/market_twits.sqlite3', channel_id=channel_id,
            source_name=channel, start=summary['scope']['start_utc'],
            end_exclusive=summary['scope']['end_exclusive_utc'], selected=manual, normalized=False)
        if (len(loaded['messages']) != len(manual)
                or any(loaded['provenance'][key] != filters[key] for key in ('policy_hash', 'build_id'))):
            raise ValueError('Manual additions do not share the frozen MarketFeed eligibility')
    policy = filters['policy']
    filter_meta = {key: filters[key] for key in ('loader_version', 'policy_hash', 'build_id', 'counts')}
    filter_meta.update(digest_version=policy['digest_filter'], threshold_percent=round(policy['threshold'] * 100, 8),
                       window_minutes=policy['window_minutes'], deduplication_enabled=True)
    summary.update(candidate_count=len(rows), counts=dict(Counter(row['decision'] for row in rows.values())),
                   reviewed_source_count=sum(not row.get('execution_request_id') for row in rows.values()),
                   created_at_utc=reviewed_summary['created_at_utc'],
                   prompt='background_explained_response_v2',
                   candidate_preparation=settings.read(run / 'processing/asset_profile.json')['version'],
                   asset_profile_version=manifest['scope']['asset_settings']['version'],
                   rendered_prompt_sha256=manifest['scope']['prompt_sha256'],
                   lineage={'completed_run': reference(run / 'summary.json', project),
                            'review_pilot_decisions': reference(pilot_path, project),
                            'reviewed_summary': reference(reviewed / 'summary.json', project),
                            'reviewed_selection': reference(selected_path, project)})
    return summary, rows.values(), filter_meta


def publish(run, reviewed, pilot, revision, *, reason, expected_index_sha256, project=store.PROJECT):
    project, run, reviewed, pilot = (Path(path).resolve() for path in (project, run, reviewed, pilot))
    if not (all(path.is_relative_to(project) for path in (run, reviewed, pilot))
            and re.fullmatch(r'v4-nq-[a-z0-9-]+', revision) and reason.strip()):
        raise ValueError('In-project source, Nasdaq-100 revision and reason required')
    summary, rows, filters = validate(run, reviewed, pilot, project)
    index_path = project / store.INDEX
    lock = index_path.parent / '.publication-lock'
    lock.mkdir(exist_ok=True)
    with run_lock(lock):
        index, before = store.read_index(project)
        if before != expected_index_sha256:
            raise ValueError('Background publication index changed')
        folder = index_path.parent / revision
        folder.mkdir(exist_ok=True)
        decisions = folder / 'decisions.jsonl'
        content = ''.join(json.dumps(row, ensure_ascii=False) + '\n' for row in rows).encode('utf-8')
        summary['files'] = {'decisions.jsonl': settings.digest(content)}
        summary_path, target = folder / 'summary.json', folder / 'publication.json'
        for path, data in ((decisions, content), (summary_path, settings.encoded(summary))):
            if not path.exists():
                settings.atomic_write(path, data)
            elif path.read_bytes() != data:
                raise ValueError('Immutable Nasdaq-100 publication data already differs')
        instrument, channel, channel_id = store.NQ_SCOPE
        descriptor = dict(schema=store.ASSET_SCHEMA, status='complete', revision=revision,
            instrument=instrument, channel=channel, channel_id=channel_id, scope=summary['scope'],
            published_at_utc=settings.read(target)['published_at_utc'] if target.exists() else settings.now(),
            coverage_note='Frozen locally cached MarketFeed candidates through the exclusive cutoff. The final day is partial.',
            run_id=run.name, pipeline_version=summary['pipeline_version'],
            summary=reference(summary_path, project), decisions=reference(decisions, project), message_filter=filters)
        if not target.exists():
            save(target, descriptor)
        elif settings.read(target) != descriptor:
            raise ValueError('Immutable Nasdaq-100 publication descriptor already differs')
        selected = reference(target, project)
        store.read_snapshot(selected, project=project)
        publications = index.setdefault('asset_publications', {})
        key = '/'.join(store.NQ_SCOPE[:2])
        previous = publications.get(key, {}).get('v4', {})
        if previous.get('snapshot') == selected:
            return descriptor
        history = list(previous.get('historical_revisions', []))
        prior = previous.get('active_revision')
        if prior and prior != revision and prior not in history:
            history.append(prior)
        publications[key] = dict(instrument=instrument, channel=channel, channel_id=channel_id,
            default_version='v4', v4=dict(active_revision=revision, snapshot=selected,
                historical_revisions=[item for item in history if item != revision]))
        event = dict(at_utc=settings.now(), instrument=instrument, channel=channel, revision=revision,
            previous_revision=prior or 'v1-patterns-r4', reason=reason, prior_index_sha256=before, snapshot=selected)
        with (project / JOURNAL).open('a', encoding='utf-8') as journal:
            def record(status, **extra):
                journal.write(json.dumps({**event, 'status': status, **extra}) + '\n')
                journal.flush()
                os.fsync(journal.fileno())
            record('prepared')
            save(index_path, index)
            record('selected', index_sha256=store.read_index(project)[1])
        return descriptor


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', type=Path, required=True)
    parser.add_argument('--reviewed', type=Path, required=True)
    parser.add_argument('--pilot', type=Path, required=True)
    parser.add_argument('--revision', required=True)
    parser.add_argument('--reason', required=True)
    parser.add_argument('--expected-index-sha256', required=True)
    args = parser.parse_args()
    print(json.dumps(publish(args.run, args.reviewed, args.pilot, args.revision, reason=args.reason,
                             expected_index_sha256=args.expected_index_sha256), indent=2))
