"""Shared-loader-only candidates and deterministic diagnostic sampling; no inference."""
from collections import Counter
import hashlib
import importlib.util
import json
from pathlib import Path
import re

from twits_mcp import workflow_settings as settings
from .evidence_candidates_v3_2 import instant, utc
from . import evidence_selection as selection

VERSION = 'universal-background-candidates-v1.1-selected-casepack'


def stratum(text, profile):
    for group in profile['candidate_groups']:
        if re.search(group['pattern'], text, re.I):
            return group['name']
    return 'outside_retrieval'


def sample(rows, profile):
    """Diagnostic strata are sampling only, never production eligibility rules."""
    pilot = profile.get('diagnostic_sample')
    if not pilot:
        return [r for r in rows if r['candidate_route'] != 'outside_retrieval']
    targets = pilot['targets']
    ranked = lambda r: hashlib.sha256((pilot['seed'] + ':' + r['source_id'] + ':' + r['source_text_sha256']).encode()).hexdigest()
    selected = []
    for name, count in targets.items():
        selected.extend(sorted((r for r in rows if r['candidate_route'] == name), key=ranked)[:count])
    remaining = pilot['total'] - len(selected)
    if remaining:
        used = {r['source_id'] for r in selected}
        # Fill sparse direct strata from other retrieval candidates, never inflate controls.
        pool = [r for r in rows if r['source_id'] not in used and r['candidate_route'] != 'outside_retrieval']
        selected.extend(sorted(pool, key=ranked)[:remaining])
    if len(selected) != pilot['total']:
        raise ValueError('Insufficient frozen inputs for requested diagnostic sample')
    return sorted(selected, key=lambda r: (instant(r['publication_time']), r['source_id']))


def prepare_from_snapshot(run, *, project=settings.PROJECT):
    run = Path(run).resolve()
    resolved = settings.verify_snapshot(run, project=project)
    if resolved['workflow'] != 'asset_background':
        raise ValueError('Background snapshot required')
    def copied(name):
        entry = resolved['resources'][name]
        if entry['snapshot'] != 'copy':
            raise ValueError('Copied preparation resource required')
        return settings.local_path(run, entry['run_path'])
    if selection.sha(__file__) != selection.sha(copied('background_candidate_harness')):
        raise ValueError('Candidate implementation differs from snapshot')
    profile_path = copied(resolved['asset_settings']['candidate_profile_resource'])
    profile = settings.read(profile_path)
    source = settings.read(copied(resolved['asset_settings']['message_source_resource']))
    if (profile['asset'] != resolved['asset'] or profile['instrument'] != resolved['asset_settings']['instrument']
            or (source['source'], source['channel_id']) != (profile['channel'], profile['channel_id'])):
        raise ValueError('Instrument/source/profile mismatch')
    names = [g['name'] for g in profile['candidate_groups']]
    if len(set(names)) != len(names) or 'outside_retrieval' in names:
        raise ValueError('Invalid candidate group identity')
    for group in profile['candidate_groups']:
        if re.compile(group['pattern'], re.I).search(''):
            raise ValueError('Candidate pattern matches empty text')
    loader_path = copied('message_loader')
    spec = importlib.util.spec_from_file_location('twits_mcp._snapshot_message_loader', loader_path)
    loader = importlib.util.module_from_spec(spec); spec.loader.exec_module(loader)
    scope = resolved['scope']
    selected = settings.read(copied(profile['selected_records_resource'])) if profile.get('selected_records_resource') else None
    loaded = loader.load_messages(settings.local_path(project, source['archive_path']),
        channel_id=source['channel_id'], source_name=source['source'],
        start=scope['start_utc'], end_exclusive=scope['end_exclusive_utc'], selected=selected)
    inventory = [{**r, 'candidate_route': stratum(r['text'], profile)} for r in loaded['messages']]
    candidates = sample(inventory, profile)
    batch_size = resolved['effective_settings']['batch_size']
    if not 1 <= batch_size <= 20:
        raise ValueError('Batch size must be 1..20')
    output = run / 'processing'; output.mkdir(exist_ok=False)
    output.joinpath('asset_profile.json').write_bytes(profile_path.read_bytes())
    selection.write_rows(output / 'candidates.jsonl', candidates)
    # Full originals remain local, including outside-route controls, for recall audits.
    selection.write_rows(output / 'eligible_inventory.jsonl', inventory)
    settings_bytes = {
        'filter_provenance.json': loaded['provenance'], 'filter_exclusions.json': loaded['excluded'],
        'batches.json': [[r['source_id'] for r in candidates[i:i+batch_size]] for i in range(0,len(candidates),batch_size)]}
    for name, value in settings_bytes.items():
        (output / name).write_bytes(settings.encoded(value))
    (output / 'message_loader.py').write_bytes(loader_path.read_bytes())
    summary = dict(pipeline_version=VERSION, asset=profile['asset'], instrument=profile['instrument'],
        channel=profile['channel'], start_utc=utc(instant(scope['start_utc'])), end_exclusive_utc=utc(instant(scope['end_exclusive_utc'])),
        archive_rows_in_window=loaded['provenance']['counts']['input'], eligible_archive_rows=len(inventory),
        candidate_count=len(candidates), candidate_counts=dict(Counter(r['candidate_route'] for r in inventory)),
        sampled_counts=dict(Counter(r['candidate_route'] for r in candidates)), batch_size=batch_size,
        batch_count=(len(candidates)+batch_size-1)//batch_size, new_model_calls=0,
        diagnostic_sample=profile.get('diagnostic_sample'), coverage_note='Local cached eligibility; not proof of complete Telegram history.')
    (output / 'summary.json').write_bytes(settings.encoded(summary))
    manifest = dict(pipeline_version=VERSION, created_at_utc=settings.now(),
        asset_profile_sha256=selection.sha(profile_path), implementation_sha256=selection.sha(__file__),
        start_utc=summary['start_utc'], end_exclusive_utc=summary['end_exclusive_utc'],
        files={p.name:selection.sha(p) for p in output.iterdir()}, new_model_calls=0, published=False)
    (output / 'manifest.json').write_bytes(settings.encoded(manifest))
    return summary
