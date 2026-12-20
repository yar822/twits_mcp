"""Prepare and execute the authorized dated MX Judge series."""
import argparse
from copy import deepcopy
from datetime import datetime
import json
from pathlib import Path
import sqlite3
import subprocess
import sys

from twits_mcp import workflow_settings as settings
from twits_mcp.message_matching_v2 import compile_rules, hits
from twits_mcp.message_reader import load_messages
from . import job
from .unattended_state_v2 import run_lock

PROJECT = job.PROJECT
WORKFLOW = 'worldview_judging'
SERIES = PROJECT / 'research/worldview_construction/mx/mx_v63_gold_cutoffs_glm_max_20261206_v1/series_manifest.json'
PARENT = 'mx_judge_v13_worldv63max_glm53low_20250720_20260112_mcp_v1'
MARKER = 'FROZEN MECHANISM AND OBSERVED-STRENGTH REFERENCE:'


def read(path):
    return json.loads(Path(path).read_bytes())


def write(path, value):
    settings.atomic_write(path, (json.dumps(value, ensure_ascii=False, indent=2) + '\n').encode())


def instant(value):
    return datetime.fromisoformat(value.replace('Z', '+00:00'))


def common_coverage(profiles, first):
    coverage = {}
    for source in profiles:
        db = (PROJECT / source['archive_path']).as_uri() + '?mode=ro'
        with sqlite3.connect(db, uri=True) as conn:
            ranges = conn.execute('select covered_from, covered_to from sync_coverage_ranges where channel_id=?',
                                  (source['channel_id'],)).fetchall()
        covering = [end for start, end in ranges if instant(start) <= instant(first) < instant(end)]
        if not covering:
            raise ValueError(f'No continuous archive coverage from {first} for {source["source"]}')
        coverage[source['source']] = max(covering, key=instant)
    return coverage, min(coverage.values(), key=instant)


def select(segment, world, profiles, normalizer, path):
    topics = compile_rules(world['result']['topics'], normalizer_id=normalizer)
    direct = compile_rules([dict(id='mx_direct', keyword_rules=
                           world['retrieval_config']['direct_asset_retrieval']['keyword_rules'])],
                           normalizer_id=normalizer)
    rows = []
    counts = {}
    provenance = {}
    for source in profiles:
        name = source['source']
        loaded = load_messages(PROJECT / source['archive_path'], channel_id=source['channel_id'],
                               source_name=name, start=segment['start'], end_exclusive=segment['end'],
                               normalizer_id=normalizer)
        provenance[name] = loaded['provenance']
        matched = [row for row in loaded['messages'] if hits(row, topics) or hits(row, direct)]
        counts[name] = dict(eligible=len(loaded['messages']), excluded=len(loaded['excluded']), selected=len(matched))
        rows.extend(dict(text=row['text'], publication_time=row['publication_time'], source=name,
                         origin_source_id=int(str(row['source_id']).rsplit(':', 1)[-1]),
                         channel_id=source['wire_channel_id'], source_text_sha256=row['source_text_sha256'])
                    for row in matched)
    rows.sort(key=lambda row: (instant(row['publication_time']), row['source'], row['origin_source_id']))
    path.write_text(''.join(json.dumps(dict(row, source_id=i), ensure_ascii=False) + '\n'
                            for i, row in enumerate(rows, 1)), encoding='utf-8')
    return rows, counts, provenance


def bind_and_prepare(folder, segment, world_path, world, baseline):
    active = settings.load_active()
    workflow = deepcopy(baseline)
    assets = workflow['asset_settings']
    keys = ('name', 'scope', 'subtopics', 'mechanism', 'positive_change', 'negative_change',
            'business_as_usual', 'ambiguity', 'evidence_limits', 'observed_strength')
    cards = []
    for topic in world['result']['topics']:
        card = {key: topic[key] for key in keys if key in topic}
        card['observed_strength'] = [{k: entry[k] for k in ('event', 'reported_response', 'limits') if k in entry}
                                     for entry in card.get('observed_strength', [])]
        cards.append(card)
    reference = dict(summary=world['result']['summary'], topics=cards, coverage_gaps=world['result']['coverage_gaps'])
    ref = folder / 'reference.json'
    prefix = folder / 'prefix.txt'
    bundle_path = folder / 'bundle.json'
    write(ref, reference)
    instruction = PROJECT / active['resources'][assets['judge_prompt_resource']]['path']
    prefix.write_text(instruction.read_text('utf-8').rstrip() + '\n\n' + MARKER + '\n' +
                      ref.read_text('utf-8'), encoding='utf-8')
    bundle = read(PROJECT / active['resources'][assets['judge_bundle_resource']]['path'])
    bundle['pending_worldview'].update(selected_reference_path=ref.relative_to(PROJECT).as_posix(),
                                       selected_reference_sha256=job.sha(ref))
    bundle['prepared_pair'].update(worldview_sha256=job.sha(world_path), reference_sha256=job.sha(ref),
                                   cutoff_exclusive_utc=world['cutoff_exclusive_utc'],
                                   system_prompt_path=prefix.relative_to(PROJECT).as_posix(),
                                   system_prompt_sha256=job.sha(prefix))
    write(bundle_path, bundle)
    candidate = deepcopy(active)
    mapping = {}
    for role, path in dict(worldview=world_path, reference=ref, prefix=prefix, bundle=bundle_path).items():
        old = assets['judge_bundle_resource'] if role == 'bundle' else assets['unattended_bindings'][role]
        name = f'mx_series_{segment["cutoff"].replace("-", "")}_{role}'
        mapping[old] = name
        candidate['resources'][name] = dict(path=path.relative_to(PROJECT).as_posix(),
                                           snapshot='copy', sha256=job.sha(path))
        if role == 'bundle':
            assets['judge_bundle_resource'] = name
        else:
            assets['unattended_bindings'][role] = name
    assets.update(prepared_prefix_worldview_sha256=job.sha(world_path),
                  prepared_prefix_cutoff_exclusive_utc=world['cutoff_exclusive_utc'])
    workflow['resources'] = [mapping.get(key, key) for key in workflow['resources']]
    for contract in workflow['contracts']:
        contract['resource'] = mapping.get(contract['resource'], contract['resource'])
    candidate['instruments']['mx']['workflows'][WORKFLOW] = workflow
    settings.promote(candidate, instrument='mx', reason=f'Freeze authorized MX Judge segment {segment["start"]}',
                     expected_configuration_sha256=settings.configuration_digest(active))
    try:
        subprocess.run([sys.executable, '-m', 'worldview_judge.job', 'prepare', '--instrument', 'mx',
                        '--run', str(folder/'run'), '--sources', str(folder/'sources.jsonl'),
                        '--start-utc', segment['start'], '--end-exclusive-utc', segment['end']], check=True)
    finally:
        current = settings.load_active()
        if current['instruments']['mx']['workflows'][WORKFLOW] != workflow:
            raise ValueError('MX Judge settings changed externally during preparation')
        restored = deepcopy(current)
        restored['instruments']['mx']['workflows'][WORKFLOW] = baseline
        for key in baseline['resources']:
            restored['resources'][key] = active['resources'][key]
        settings.promote(restored, instrument='mx', reason='Restore standing MX Judge selection after segment freeze',
                         expected_configuration_sha256=settings.configuration_digest(current))


def prepare(root):
    active = settings.load_active()
    baseline = active['instruments']['mx']['workflows'][WORKFLOW]
    defaults = baseline['defaults']
    if (baseline['version'], defaults['model'], defaults['reasoning'], defaults['batch_size']) != (
            'light-worldview-judge-mx-v1.3', 'GLM-5.3', 'low', 20):
        raise ValueError('MX Judge v1.3 GLM-5.3 Low batch20 is required')
    assets = baseline['asset_settings']
    profiles = read(PROJECT / active['resources'][assets['message_source_resource']]['path'])['sources']
    snapshots = sorted(read(SERIES)['snapshots'], key=lambda row: row['cutoff'])
    first = snapshots[0]['cutoff'] + 'T00:00:00Z'
    coverage, archive_end = common_coverage(profiles, first)
    parent = PROJECT / 'worldview_output' / PARENT
    parent_manifest = read(parent/'manifest.json')
    parent_end = '2026-01-12T00:00:00Z'
    if instant(parent_manifest['segments'][0]['publication_end_exclusive_utc']) != instant(parent_end):
        raise ValueError('Carried October segment has unexpected coverage')
    plan = dict(archive_coverage=coverage, archive_end_exclusive=archive_end, parent_dataset=PARENT,
                parent_manifest_sha256=job.sha(parent/'manifest.json'), segments=[])
    selected_ids = {(r['channel'], r['source_id']) for r in map(json.loads, (parent/'messages.jsonl').read_bytes().splitlines())
                    if r['segment_id'] == 'cutoff_20251020'}
    for index, snapshot in enumerate(snapshots):
        cutoff = snapshot['cutoff']
        start = cutoff + 'T00:00:00Z'
        end = snapshots[index+1]['cutoff'] + 'T00:00:00Z' if index+1 < len(snapshots) else archive_end
        segment = dict(cutoff=cutoff, start=start, end=end, worldview_id=snapshot['worldview_id'],
                       worldview_sha256=snapshot['worldview_sha256'])
        folder = root / ('mx_judge_v13_series_20261206_' + cutoff)
        folder.mkdir()
        world_path = PROJECT/'worldview_create/results'/snapshot['worldview_id']/'worldview.json'
        world = read(world_path)
        if job.sha(world_path) != snapshot['worldview_sha256'] or instant(world['cutoff_exclusive_utc']) != instant(start):
            raise ValueError('Worldview hash or cutoff differs from the accepted series manifest')
        if cutoff == '2025-10-20':
            if parent_manifest['segments'][0]['worldview_sha256'] != snapshot['worldview_sha256']:
                raise ValueError('October publication differs from the exact selected worldview')
            segment.update(carried_until_exclusive=parent_end, start=parent_end)
        rows, counts, provenance = select(segment, world, profiles, assets['normalizer_id'], folder/'sources.jsonl')
        identities = {(r['source'], r['origin_source_id']) for r in rows}
        if len(identities) != len(rows) or identities & selected_ids:
            raise ValueError('Duplicated original source identity in dated cohort')
        selected_ids.update(identities)
        segment.update(run=str(folder/'run'), counts=counts, selected=len(rows))
        write(folder/'selection.json', dict(segment=segment, source_provenance=provenance,
                                            sources_sha256=job.sha(folder/'sources.jsonl')))
        bind_and_prepare(folder, segment, world_path, world, baseline)
        frozen = job.frozen_protocol(folder/'run')
        if frozen['total_sources'] != len(rows) or frozen['worldview_sha256'] != snapshot['worldview_sha256']:
            raise ValueError('Frozen candidate inventory differs from the dry run')
        plan['segments'].append(segment)
        write(root/'plan_progress.json', plan)
        print(cutoff, counts, flush=True)
    write(root/'plan.json', plan)
    return plan


def execute(root, plan):
    results = {}
    for segment in plan['segments']:
        run = Path(segment['run'])
        if (root/'stop_after_active.json').exists():
            return
        if (run/'dataset_export.json').exists():
            continue
        code = subprocess.run([sys.executable, '-m', 'worldview_judge.job', 'resume', '--run', str(run)]).returncode
        results[segment['cutoff']] = dict(returncode=code, exported=(run/'dataset_export.json').exists())
        write(root/'execution.json', results)
        if code not in (0, 2) or not results[segment['cutoff']]['exported']:
            raise RuntimeError(f'Segment {segment["cutoff"]} needs checkpoint review')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('--execute', action='store_true')
    args = parser.parse_args()
    root = args.root.resolve()
    with run_lock(root):
        plan = read(root/'plan.json') if (root/'plan.json').exists() else prepare(root)
        if args.execute:
            execute(root, plan)


if __name__ == '__main__':
    main()
