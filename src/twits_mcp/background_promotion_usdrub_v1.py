"""Publish the reviewed USD/RUB two-source Background from sealed local decisions."""

import argparse
from collections import Counter
import json
import os
from pathlib import Path
import re

from llm_backend.files import save
from worldview_create import background_publication as store
from worldview_create import evidence_selection as selection
from worldview_create.background import instant
from worldview_judge.unattended_state_v2 import run_lock

from . import workflow_settings as settings
from .background_promotion_mx_v1 import JOURNAL, reference


CASEPACK = Path('research/background_reviews/usdrub_10x_review_20261208_v1/casepack')
EVIDENCE_FIELDS = ('evidence_type', 'benchmark_scope', 'evidence_status')


def validate(base, project):
    summary = settings.read(base / 'summary.json')
    for name, digest in summary['files'].items():
        if selection.sha(settings.local_path(base, name)) != digest:
            raise ValueError(f'Sealed USD/RUB result changed: {name}')
    rows = selection.rows(base / 'decisions.jsonl')
    included = [row for row in rows if row['decision'] == 'include']
    if (summary['technical_pending'] or selection.rows(base / 'pending.jsonl')
            or len({row['source_id'] for row in rows}) != len(rows)
            or len(rows) != summary['candidate_count']
            or dict(Counter(row['decision'] for row in rows)) != summary['new_local_counts']
            or len(included) != summary['selected_count']
            or included != selection.rows(base / 'selected_background.jsonl')):
        raise ValueError('USD/RUB decisions do not reproduce the completed selection')
    overrides = settings.read(base / 'source_review_overrides.json')
    casepack = project / CASEPACK
    coverage = settings.read(casepack / 'summary.json')['provenance']
    data = {}
    for _, source, channel_id in store.USDRUB_SCOPES:
        partition = summary['source_partitions'][source]
        run = settings.local_path(base, partition['path'])
        prompt = run / 'selection/selection_prompt.txt'
        if (selection.sha(run / 'summary.json') != partition['summary_sha256']
                or selection.sha(prompt) != summary['rendered_prompt_sha256']):
            raise ValueError('USD/RUB source judgment lineage changed')
        originals = {row['source_id']: row for row in settings.read(casepack / f'{source}_candidates.json')}
        source_rows = [row for row in rows if row['source_id'].startswith(source + ':')]
        if {row['source_id'] for row in source_rows} != originals.keys():
            raise ValueError('USD/RUB frozen source coverage differs')
        public = []
        for row in source_rows:
            key = row['source_id']
            original_fields = ('publication_time', 'text', 'source_text_sha256', 'permalink')
            if any(row[field] != originals[key][field] for field in original_fields):
                raise ValueError(f'USD/RUB frozen original differs: {key}')
            record = {field: row[field] for field in ('source_id', *original_fields, 'decision', 'reason')}
            if row.get('execution_request_id'):
                record['execution_request_id'] = row['execution_request_id']
            if key in overrides:
                review = overrides[key]
                if any(row[field] != review[field] for field in ('decision', 'reason', 'source_text_sha256')):
                    raise ValueError(f'USD/RUB source review differs: {key}')
                record['source_review'] = True
                if row.get('decision_provenance'):
                    record['decision_provenance'] = row['decision_provenance']
            record['selection_available_at_utc'] = (
                summary['created_at_utc'] if key in overrides else row['selection_available_at_utc']
            )
            if row['decision'] == 'include':
                record.update({field: row[field] for field in EVIDENCE_FIELDS})
            public.append(record)
        filter_record = settings.read(run / 'processing/filter_provenance.json')
        observed = coverage[source]
        for field in ('channel_id', 'source_name', 'policy_hash', 'build_id', 'loader_version'):
            if filter_record[field] != observed[field]:
                raise ValueError(f'USD/RUB frozen coverage disagrees with filter provenance: {source}')
        if filter_record['channel_id'] != channel_id:
            raise ValueError(f'USD/RUB source channel ID differs: {source}')
        policy = filter_record['policy']
        filter_meta = {key: filter_record[key] for key in ('loader_version', 'policy_hash', 'build_id')}
        filter_meta.update(digest_version=policy['digest_filter'],
                           deduplication_enabled=policy.get('deduplication_enabled', True))
        if source == 'marketfeed':
            filter_meta.update(threshold_percent=policy['threshold'] * 100, window_minutes=policy['window_minutes'])
        observed_end = min(instant(observed['end_exclusive_utc']), instant(summary['scope']['end_exclusive_utc']))
        metadata = dict(
            created_at_utc=summary['created_at_utc'], scope=summary['scope'], pending=0,
            candidate_count=len(source_rows), counts=dict(Counter(row['decision'] for row in source_rows)),
            reviewed_source_count=sum(row['source_id'] in overrides for row in source_rows),
            prompt=summary['prompt_version'], asset_profile_version=summary['asset_profile_version'],
            rendered_prompt_sha256=summary['rendered_prompt_sha256'],
            candidate_preparation='usdrub-background-10x-ranked-review-v1',
            backend='zcode_cli', model='GLM-5.3', reasoning='low',
        )
        data[source] = (channel_id, public, metadata, filter_meta, store.utc(observed_end))
    if sum(len(item[1]) for item in data.values()) != len(rows):
        raise ValueError('Unexpected USD/RUB source channel')
    return data


def publish(base, revision, *, reason, expected_index_sha256, project=store.PROJECT):
    project = Path(project).resolve()
    base = Path(base).resolve()
    if not base.is_relative_to(project) or not re.fullmatch(r'v4-usdrub-[a-z0-9-]+', revision) or not reason.strip():
        raise ValueError('In-project source, USD/RUB revision and reason are required')
    sources = validate(base, project)
    index_path = project / store.INDEX
    lock = index_path.parent / '.publication-lock'
    lock.mkdir(exist_ok=True)
    with run_lock(lock):
        index, before = store.read_index(project)
        if before != expected_index_sha256:
            raise ValueError('Background publication index changed')
        references = {}
        for source, (channel_id, rows, summary, filter_meta, observed_end) in sources.items():
            folder = index_path.parent / revision / source
            folder.mkdir(parents=True, exist_ok=True)
            decisions = folder / 'decisions.jsonl'
            payload = ''.join(json.dumps(row, ensure_ascii=False) + '\n' for row in rows).encode('utf-8')
            if decisions.exists() and decisions.read_bytes() != payload:
                raise ValueError('Immutable USD/RUB decisions changed')
            if not decisions.exists():
                decisions.write_bytes(payload)
            summary_path = folder / 'summary.json'
            summary['files'] = {'decisions.jsonl': selection.sha(decisions)}
            write_immutable(summary_path, summary)
            manifest = folder / 'publication.json'
            published_at = settings.read(manifest)['published_at_utc'] if manifest.exists() else settings.now()
            write_immutable(manifest, dict(
                schema=store.ASSET_SCHEMA, status='complete', revision=revision, instrument='USDRUB',
                channel=source, channel_id=channel_id, published_at_utc=published_at, scope=summary['scope'],
                observed_through_exclusive_utc=observed_end,
                coverage_note='Frozen locally cached candidate inventory. Upstream history may be incomplete.',
                run_id=base.name, pipeline_version='usdrub-move-driver-v6-universal-runner-v1.4',
                summary=reference(summary_path, project), decisions=reference(decisions, project), message_filter=filter_meta,
                lineage={'recalculation': reference(base / 'summary.json', project),
                         'source_review': reference(base / 'source_review_overrides.json', project)},
            ))
            references[source] = reference(manifest, project)
            store.read_snapshot(references[source], project=project)
        publications = index.setdefault('asset_publications', {})
        if all(publications.get(f'USDRUB/{source}', {}).get('v4', {}).get('snapshot') == ref
               for source, ref in references.items()):
            return references
        for source, ref in references.items():
            key = f'USDRUB/{source}'
            prior = publications.get(key, {}).get('v4', {})
            history = list(prior.get('historical_revisions', []))
            if prior.get('active_revision') and prior['active_revision'] != revision:
                history.append(prior['active_revision'])
            publications[key] = dict(
                instrument='USDRUB', channel=source, channel_id=sources[source][0], default_version='v4',
                v4=dict(active_revision=revision, snapshot=ref, historical_revisions=list(dict.fromkeys(history))),
            )
        event = dict(at_utc=settings.now(), instrument='USDRUB', channels=list(sources), revision=revision,
                     reason=reason, prior_index_sha256=before, snapshots=references)
        with (project / JOURNAL).open('a', encoding='utf-8') as stream:
            stream.write(json.dumps({**event, 'status': 'prepared'}) + '\n')
            stream.flush()
            os.fsync(stream.fileno())
            save(index_path, index)
            stream.write(json.dumps({**event, 'status': 'selected', 'index_sha256': store.read_index(project)[1]}) + '\n')
            stream.flush()
            os.fsync(stream.fileno())
        return references


def write_immutable(path, value):
    if path.exists():
        if settings.read(path) != value:
            raise ValueError(f'Immutable USD/RUB artifact changed: {path.name}')
    else:
        save(path, value)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--revision', required=True)
    parser.add_argument('--reason', required=True)
    parser.add_argument('--expected-index-sha256', required=True)
    args = parser.parse_args()
    print(json.dumps(publish(args.source, args.revision, reason=args.reason,
                             expected_index_sha256=args.expected_index_sha256), indent=2))
