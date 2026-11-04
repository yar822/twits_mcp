"""File-only publication of the completed Oil harness; never performs inference."""
from __future__ import annotations

import argparse
import copy
import json
from collections import Counter
from pathlib import Path

from .storage import parse_utc, utc_iso
from .worldview_archive import FILES, OIL_VERSION, jsonbytes, load, sha, validate


def read_rows(path):
    return [json.loads(line) for line in path.read_bytes().splitlines() if line.strip()]


def normalize_ids(value):
    if isinstance(value, str) and value.startswith('marketfeed:'):
        return '-1001263412188:' + value.split(':', 1)[1]
    if isinstance(value, list):
        return [normalize_ids(item) for item in value]
    if isinstance(value, dict):
        return {key: item if key == 'source_headline_id' else normalize_ids(item) for key, item in value.items()}
    return value


def publish(source: Path, output: Path, project_root: Path):
    source, output, project_root = source.resolve(), output.resolve(), project_root.resolve()
    if output == source or source in output.parents or output in source.parents:
        raise ValueError('Publish to a separate directory, outside the analysis source')
    if (output / 'manifest.json').exists() and load(output / 'manifest.json').get('version') != OIL_VERSION:
        raise ValueError('Refusing to replace a different instrument publication')
    complete = load(source / 'backfill_complete.json')
    if complete.get('status') != 'complete' or complete.get('instrument') != 'BRN1!':
        raise ValueError('Oil backfill is not complete')
    for name, digest in complete['files'].items():
        path = (source / Path(name.replace('\\', '/'))).resolve()
        if source not in path.parents or sha(path.read_bytes()) != digest:
            raise ValueError('Oil source snapshot hash mismatch')
    manifest = load(source / 'backfill_manifest.json')
    summary = load(source / 'combined/summary.json')
    inputs = load(source / 'new_weeks/inputs.json')
    recipe = load(source / 'new_weeks/recipe.json')
    worldview = inputs['worldview']
    if worldview['instrument'] != 'BRN1!' or worldview['source_context_hash'] != manifest['worldview_source_context_hash']:
        raise ValueError('Oil worldview source identity mismatch')
    source_context = load(project_root / Path(inputs['provenance']['worldview_file'].replace('\\', '/')))
    context_hash = sha(json.dumps(source_context, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode())
    if context_hash != worldview['source_context_hash']:
        raise ValueError('Oil opening context hash mismatch')
    opening = copy.deepcopy(worldview)
    opening.update(construction_model=source_context['model'],
                   classification_available_at_utc=worldview['constructed_at_utc'])
    drivers = {driver['id']: driver for driver in source_context['drivers']}
    for topic in opening['topics']:
        topic['name'] = drivers[topic['id']]['name']
        topic['sensitivity'] = drivers[topic['id']]['sensitivity']
    rows = read_rows(source / 'combined/judgments.jsonl')
    upstream = read_rows(source / 'combined/topic_pending.jsonl')
    outcomes = {}
    for row in rows:
        row['source_headline_id'] = row['id']
        row['reference_identity_status'] = 'provisional_unverified; prior_ids are not validated event groups'
        if row['processing_status'] != 'processing_failed':
            continue
        error = row['processing_error']
        week = next(w for w in manifest['weeks'] if
                    parse_utc(w['start_utc']) <= parse_utc(row['publication_time']) < parse_utc(w['end_exclusive_utc']))
        root = project_root / Path(week['pilot_source'].replace('\\', '/')) if week['reused'] else source / 'new_weeks'
        key = (str(root), error['task_hash'], error['phase'])
        if key not in outcomes:
            outcomes[key] = (load(root / 'batches' / error['task_hash'] / (error['phase'] + '.json')),
                             load(root / 'recipe.json'))
        outcome, row_recipe = outcomes[key]
        task = outcome['task']
        if row['id'] not in task['source_ids'].values() or task['stage'] != 'judge':
            raise ValueError('Pending judgment does not belong to cached task')
        context = task['payload']['worldview']
        if context['source_context_hash'] != worldview['source_context_hash']:
            raise ValueError('Pending judgment worldview mismatch')
        cutoff = max(parse_utc(t['at']) for t in task['payload']['targets'])
        row.update(model=outcome['model'], prompt_version=row_recipe['protocol_version'],
                   prompt_hash=row_recipe['prompt_hashes']['judge'], source_task_id=error['task_hash'],
                   processing_phase=error['phase'],
                   classification_available_at_utc=outcome['validation_available_at_utc'],
                   model_response_available_at_utc=outcome['available_at_utc'],
                   headline_context_cutoff_utc=utc_iso(cutoff),
                   classification_context_cutoff_utc=utc_iso(max(cutoff, parse_utc(context['state_as_of_utc']))),
                   worldview_as_of_utc=context['state_as_of_utc'],
                   requested_provider=outcome.get('requested_provider'), actual_provider=outcome.get('actual_provider'),
                   advertised_quantization=outcome.get('advertised_quantization'),
                   topic='unknown', direction='unclear', relation='uncertain', impact_kind='uncertain',
                   novelty='unknown', claim_status='unclear', reason=error['error'],
                   metadata_enriched_from_cached_task=True)
    rows, upstream = normalize_ids(rows), normalize_ids(upstream)
    counts = dict(Counter(row['strength'] for row in rows))
    if any(counts.get(level, 0) != summary['counts'][level] for level in ('high', 'medium', 'low', 'pending')):
        raise ValueError('Oil classification summary mismatch')
    metadata = {
        'version': OIL_VERSION, 'instrument': 'BRN1!', 'channel': 'marketfeed', 'channel_id': -1001263412188,
        'start_utc': manifest['start_utc'], 'end_exclusive_utc': manifest['end_exclusive_utc'],
        'counts': counts, 'judged_messages': len(rows), 'upstream_pending_count': len(upstream),
        'model': recipe['policy']['model'], 'provider': recipe['policy']['providers'],
        'batch_size': recipe['policy']['batch_size'], 'pipeline_version': recipe['version'],
        'source_recipe_hash': sha(jsonbytes(recipe)),
        'source_decisions_sha256': sha((source / 'combined/judgments.jsonl').read_bytes()),
        'worldview_construction_model': opening['construction_model'],
        'worldview_source_cutoff_utc': opening['state_as_of_utc'],
        'worldview_classification_available_at_utc': opening['classification_available_at_utc'],
        'worldview_application': 'retrospective_fixed', 'strict_historical_isolation': False,
        'selection_counts': summary['counts'],
        'review_policy': recipe['review_scope'] + ' No inference during publication; failed judgments remain pending.',
        'quality': {'classification_results_provisional': True, 'limitations': summary['limitations'],
                    'audit': normalize_ids(load(source / 'combined/manual_audit.json')),
                    'direction_labels_unreviewed': True, 'event_references_semantically_validated': False},
    }
    validate(metadata, rows, opening, upstream, [])
    content = {'metadata.json': jsonbytes(metadata), 'opening.json': jsonbytes(opening)}
    # One JSON value per physical line, compatible with the existing archive reader.
    for name, items in [('decisions.jsonl', rows), ('upstream_pending.jsonl', upstream)]:
        content[name] = ''.join(json.dumps(row, ensure_ascii=False) + '\n' for row in items).encode('utf8')
    content['groups.json'] = jsonbytes([])
    hashes = {name: sha(content[name]) for name in FILES}
    publication = {'version': OIL_VERSION, 'files': hashes, 'snapshot_id': sha(jsonbytes(hashes))}
    output.mkdir(parents=True, exist_ok=True)
    for name, data in {**content, 'manifest.json': jsonbytes(publication)}.items():
        temp = output / (name + '.tmp')
        temp.write_bytes(data)
        temp.replace(output / name)
    return publication


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--project-root', type=Path, default=Path.cwd())
    args = parser.parse_args()
    print(json.dumps(publish(args.source, args.output, args.project_root), indent=2))
