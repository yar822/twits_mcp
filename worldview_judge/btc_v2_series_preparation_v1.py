"""Offline-only preparation of dated BTC v2 Judge runs; never dispatch inference."""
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
from .btc_weekly_context_v1_1 import bounds, dated_observation, week_start
from .unattended_state_v2 import run_lock

VERSION = 'btc-v2-dated-series-preparation-v1'
FAMILY = 'universal-worldview-v2'
WORKFLOW = 'worldview_judging'
PROJECT = job.PROJECT
MARKER = 'FROZEN MECHANISM AND OBSERVED-STRENGTH REFERENCE:'
CARD_KEYS = ('name', 'scope', 'subtopics', 'mechanism', 'positive_change',
             'negative_change', 'business_as_usual', 'ambiguity', 'evidence_limits')


def read(path):
    return json.loads(Path(path).read_bytes())


def write(path, value):
    settings.atomic_write(path, (json.dumps(value, ensure_ascii=False, indent=2) + '\n').encode())


def write_lines(path, rows):
    settings.atomic_write(path, ''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in rows).encode())


def instant(value):
    value = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if value.tzinfo is None:
        raise ValueError('Timezone required')
    return value


def segments(preferences, end):
    dates = sorted(preferences, key=instant)
    if not dates or instant(end) <= instant(dates[-1]):
        raise ValueError('Archive must extend beyond the final selected cutoff')
    return [dict(cutoff=start[:10], start=start, end=dates[i+1] if i+1 < len(dates) else end,
                 **preferences[start]) for i, start in enumerate(dates)]


def reference(world):
    """Preserve conditional impacts/observations; omit retrieval and evidence IDs."""
    cards = []
    for topic in world['result']['topics']:
        card = {k: deepcopy(topic[k]) for k in CARD_KEYS if k in topic}
        card['observed_strength'] = [
            {k: entry[k] for k in ('event', 'reported_response', 'limits') if k in entry}
            for entry in topic.get('observed_strength', [])]
        cards.append(card)
    return dict(summary=world['result']['summary'], topics=cards,
                coverage_gaps=world['result']['coverage_gaps'])


def coverage(profile, start):
    uri = (PROJECT / profile['archive_path']).as_uri() + '?mode=ro'
    with sqlite3.connect(uri, uri=True) as db:
        ranges = db.execute('select covered_from,covered_to from sync_coverage_ranges where channel_id=?',
                            (profile['channel_id'],)).fetchall()
    ends = [end for begin, end in ranges if instant(begin) <= instant(start) < instant(end)]
    if not ends:
        raise ValueError('No continuous cached source coverage from first worldview cutoff')
    return max(ends, key=instant)


def select(folder, segment, world, profile, normalizer):
    loaded = load_messages(PROJECT/profile['archive_path'], channel_id=profile['channel_id'],
                           source_name=profile['source'], start=segment['start'],
                           end_exclusive=segment['end'], normalizer_id=normalizer)
    topics = compile_rules(world['result']['topics'], normalizer_id=normalizer)
    fallback = world['retrieval_config']['direct_asset_retrieval']
    if fallback['asset'] != 'btc':
        raise ValueError('Wrong direct asset retrieval scope')
    direct = compile_rules([dict(id='btc_direct', keyword_rules=fallback['keyword_rules'])],
                           normalizer_id=normalizer)
    decisions, selected = [], []
    for row in loaded['messages']:
        sid = int(str(row['source_id']).rsplit(':', 1)[-1])
        topic_ids, asset_hit = hits(row, topics), bool(hits(row, direct))
        decisions.append(dict(source_id=sid, topic_ids=topic_ids, direct_asset_match=asset_hit))
        if topic_ids or asset_hit:
            selected.append(dict(source_id=sid, text=row['text'], publication_time=row['publication_time']))
    selected.sort(key=lambda r: (instant(r['publication_time']), r['source_id']))
    write_lines(folder/'sources.jsonl', selected)
    write_lines(folder/'eligible_normalized.jsonl', loaded['messages'])
    write(folder/'selection.json', dict(counts=dict(eligible=len(loaded['messages']),
          excluded=len(loaded['excluded']), selected=len(selected),
          unmatched=len(loaded['messages'])-len(selected),
          fallback_only=sum(not d['topic_ids'] and d['direct_asset_match'] for d in decisions)),
          provenance=loaded['provenance'], decisions=decisions, exclusions=loaded['excluded'],
          compiled_rules=dict(topics=topics, direct_asset=direct)))
    if not selected:
        raise ValueError('No selected headlines')
    return selected


def prepare_binding(folder, segment, world_path, world, baseline):
    """Audited temporary BTC selection, frozen by the standard launcher, then restored."""
    active = settings.load_active()
    if active['instruments']['btc']['workflows'][WORKFLOW] != baseline:
        raise ValueError('Standing BTC Judge selection changed during series preparation')
    workflow = deepcopy(baseline)
    assets = workflow['asset_settings']
    ref, prefix, bundle_path = (folder/name for name in ('reference.json', 'prefix.txt', 'bundle.json'))
    write(ref, reference(world))
    instruction = PROJECT/active['resources'][assets['judge_prompt_resource']]['path']
    prefix.write_text(instruction.read_text('utf-8').rstrip()+'\n\n'+MARKER+'\n'+ref.read_text('utf-8'), encoding='utf-8')
    bundle = read(PROJECT/active['resources'][assets['judge_bundle_resource']]['path'])
    bundle['pending_worldview'].update(selected_version=world['version'],
        selected_reference_path=ref.relative_to(PROJECT).as_posix(), selected_reference_sha256=job.sha(ref))
    bundle['prepared_pair'].update(worldview_version=world['version'], worldview_sha256=job.sha(world_path),
        reference_sha256=job.sha(ref), cutoff_exclusive_utc=world['cutoff_exclusive_utc'],
        worldview_actual_available_at_utc=world['available_at_utc'],
        system_prompt_path=prefix.relative_to(PROJECT).as_posix(), system_prompt_sha256=job.sha(prefix), executed=False)
    write(bundle_path, bundle)
    candidate, mapping = deepcopy(active), {}
    for role, path in dict(worldview=world_path, reference=ref, prefix=prefix, bundle=bundle_path).items():
        old = assets['judge_bundle_resource'] if role == 'bundle' else assets['unattended_bindings'][role]
        name = f'btc_v2_series_{segment["cutoff"].replace("-", "")}_{role}'
        mapping[old] = name
        candidate['resources'][name] = dict(path=path.relative_to(PROJECT).as_posix(), snapshot='copy', sha256=job.sha(path))
        if role == 'bundle':
            assets['judge_bundle_resource'] = name
        else:
            assets['unattended_bindings'][role] = name
    assets.update(prepared_prefix_worldview_sha256=job.sha(world_path),
                  prepared_prefix_cutoff_exclusive_utc=world['cutoff_exclusive_utc'])
    assets.pop('retrospective_authorization', None)
    workflow['resources'] = [mapping.get(k, k) for k in workflow['resources']]
    for contract in workflow['contracts']:
        contract['resource'] = mapping.get(contract['resource'], contract['resource'])
    workflow['validation_status'] = 'dated_v2_pair_prepared_offline_quality_unassessed'
    workflow['notes'] = 'Exact dated BTC v2 binding; unchanged BTC v1.0 prompt, batch20 and weekly context.'
    candidate['instruments']['btc']['workflows'][WORKFLOW] = workflow
    settings.promote(candidate, instrument='btc', reason=f'Prepare offline BTC v2 Judge binding {segment["cutoff"]}',
                     expected_configuration_sha256=settings.configuration_digest(active))
    try:
        subprocess.run([sys.executable, '-m', 'worldview_judge.job', 'prepare', '--instrument', 'btc',
            '--run', str(folder/'run'), '--sources', str(folder/'sources.jsonl'),
            '--start-utc', segment['start'], '--end-exclusive-utc', segment['end']], check=True)
    finally:
        current = settings.load_active()
        if current['instruments']['btc']['workflows'][WORKFLOW] != workflow:
            raise ValueError('External BTC change detected; refusing to overwrite it during restoration')
        restored = deepcopy(current)
        restored['instruments']['btc']['workflows'][WORKFLOW] = baseline
        for key in baseline['resources']:
            restored['resources'][key] = active['resources'][key]
        settings.promote(restored, instrument='btc', reason='Restore standing BTC v7.1 Judge selection after offline snapshot',
                         expected_configuration_sha256=settings.configuration_digest(current))


def verify_segment(folder, segment):
    protocol = job.frozen_protocol(folder/'run')
    resolved = settings.verify_snapshot(folder/'run')
    if (protocol['worldview_sha256'] != segment['worldview_sha256']
            or instant(protocol['cutoff_exclusive_utc']) != instant(segment['start'])
            or instant(protocol['start_utc']) != instant(segment['start'])
            or instant(protocol['end_exclusive_utc']) != instant(segment['end'])
            or protocol['application'] != 'cutoff_compliant'
            or protocol['retrospective_authorization'] is not None):
        raise ValueError('Frozen dated worldview routing mismatch')
    effective = protocol['effective_settings']
    if (effective['model'], effective['reasoning'], effective['batch_size']) != ('GLM-5.3', 'low', 20):
        raise ValueError('Unexpected processing settings')
    if protocol['sonnet_backup'] is not None:
        raise ValueError('Unexpected alternate backend')
    sources = [json.loads(line) for line in (folder/'run/inputs/sources.jsonl').read_text('utf-8').splitlines()]
    observations = read(folder/'run/inputs/background_observations.json')
    by_id = {row['source_id']: row for row in sources}
    if len(by_id) != len(sources) or len(sources) != protocol['total_sources']:
        raise ValueError('Duplicate or mismatched selected sources')
    for row in sources:
        published = instant(row['metadata']['publication_time'])
        if not instant(segment['start']) <= published < instant(segment['end']):
            raise ValueError('Headline outside dated binding')
        if row['metadata']['judge_week'] != week_start(row['metadata']['publication_time']):
            raise ValueError('Unexpected Istanbul week')
    batches = []
    from .btc_unattended_v1_2 import batch_week
    for week, context in protocol['weekly_context']['weeks'].items():
        start, end, _ = bounds(week)
        selected = [r for r in observations if start <= instant(r['publication_time']) < end]
        if len(selected) != context['observation_count'] or context['uncovered_intervals']:
            raise ValueError('Weekly Background selection mismatch or gap')
        text = (folder/'run'/context['prefix']).read_text('utf-8')
        payload = text.split('HISTORICAL BACKGROUND (chronological JSON lines)\n', 1)[1]
        selected.sort(key=lambda r: (instant(r['publication_time']), str(r['source_id'])))
        if payload != ''.join(dated_observation(r) for r in selected):
            raise ValueError('Background prefix contains out-of-window observations')
        ids = [r['source_id'] for r in sources if r['metadata']['judge_week'] == week]
        batches.extend(batch_week(ids, by_id, 20, protocol['batch_max_bytes']))
    if [sid for b in batches for sid in b] != [r['source_id'] for r in sources]:
        raise ValueError('Offline weekly batch plan differs from source inventory')
    status = job.status(folder/'run')
    if status['counts'] != {'untouched': len(sources)} or list((folder/'run').rglob('request.json')):
        raise ValueError('Preparation is no longer inference-free')
    return dict(selected=len(sources), weekly_prefixes=len(protocol['weekly_context']['weeks']),
        initial_batches=len(batches), new_model_calls=0,
        normalizer_id=protocol['normalizer_id'], prompt_sha256=resolved['resources'][resolved['asset_settings']['judge_prompt_resource']]['sha256'],
        checks='snapshot hashes, exact v2 routing, originals, Background windows, batch20, untouched checkpoints',
        selected_ids=list(by_id))


def verify(root):
    plan = read(root/'plan.json')
    all_ids, summaries = set(), []
    for segment in plan['segments']:
        folder = PROJECT/segment['folder']
        for path, digest in segment['artifacts'].items():
            if job.sha(folder/path) != digest:
                raise ValueError('Series artifact changed: '+path)
        report = verify_segment(folder, segment)
        ids = set(report.pop('selected_ids'))
        if ids & all_ids:
            raise ValueError('Headline appears in multiple dated segments')
        all_ids.update(ids)
        summaries.append(dict(cutoff=segment['cutoff'], **report))
    if len({s['prompt_sha256'] for s in summaries}) != 1:
        raise ValueError('Judge instructions changed between dated bindings')
    result = dict(status='prepared_offline_verified', version=VERSION, new_model_calls=0,
        selected=len(all_ids), segments=summaries,
        weekly_prefixes=sum(r['weekly_prefixes'] for r in summaries),
        initial_batches=sum(r['initial_batches'] for r in summaries),
        end_exclusive_utc=plan['end_exclusive_utc'], published=False)
    write(root/'verification.json', result)
    return result


def archive_incomplete_download_preparation(folder):
    run = folder/'run'
    failure = run/'preparation_failure.json'
    if (not failure.exists() or read(failure).get('message') != 'Source download incomplete'
            or list(run.rglob('request.json')) or (run/'checkpoint.sqlite3').exists()):
        raise ValueError('Incomplete frozen preparation preserved; review its failure before retrying')
    archive = folder/'failed_preparations'
    archive.mkdir(exist_ok=True)
    target = archive/f'attempt_{len(list(archive.iterdir()))+1}'
    if not run.resolve().is_relative_to(folder.resolve()) or not target.resolve().is_relative_to(folder.resolve()):
        raise ValueError('Preparation archive path escaped the segment')
    run.rename(target)
    write(target/'recovery_receipt.json', dict(at_utc=settings.now(), new_model_calls=0,
        reason='Concurrent source refresh interrupted a read-only preparation; retry saved selected originals after the source becomes ready.',
        original_location=str(run), preserved_location=str(target)))


def prepare(root):
    active = settings.load_active()
    baseline = deepcopy(active['instruments']['btc']['workflows'][WORKFLOW])
    if baseline['version'] != 'light-worldview-judge-btc-v1.0':
        raise ValueError('Unsupported standing BTC Judge prompt')
    assets = baseline['asset_settings']
    profile = read(PROJECT/active['resources'][assets['message_source_resource']]['path'])
    publication_path = PROJECT/'config/worldview_publication.json'
    publication = read(publication_path)
    preferences = publication['snapshot_preferences']['btc'][FAMILY]
    end = coverage(profile, min(preferences, key=instant))
    if (root/'plan_progress.json').exists():
        plan = read(root/'plan_progress.json')
        if plan['baseline_workflow'] != baseline or plan['snapshot_preferences'] != preferences:
            raise ValueError('Saved preparation inputs changed; use a new version')
    else:
        plan = dict(version=VERSION, prepared_at_utc=settings.now(), status='preparing_offline',
            construction_version=FAMILY, source=profile, start_utc=min(preferences, key=instant),
            end_exclusive_utc=end, snapshot_preferences=preferences, baseline_workflow=baseline,
            publication_sha256=job.sha(publication_path), preparation_module_sha256=job.sha(__file__),
            new_model_calls=0, published=False, segments=[])
        write(root/'plan_progress.json', plan)
    for segment in segments(preferences, plan['end_exclusive_utc']):
        folder = root/segment['cutoff']
        if any(s['cutoff'] == segment['cutoff'] for s in plan['segments']):
            continue
        folder.mkdir(exist_ok=True)
        world_path = PROJECT/'worldview_create/results'/segment['worldview_id']/'worldview.json'
        world = read(world_path)
        if (job.sha(world_path) != segment['worldview_sha256'] or world['prompt_version'] != FAMILY
                or world['asset'] != 'btc' or instant(world['cutoff_exclusive_utc']) != instant(segment['start'])):
            raise ValueError('Accepted v2 snapshot does not match the pinned preference')
        if not (folder/'run/protocol.json').exists():
            if (folder/'run').exists():
                archive_incomplete_download_preparation(folder)
            if (folder/'sources.jsonl').exists() and (folder/'selection.json').exists():
                rows = [json.loads(line) for line in (folder/'sources.jsonl').read_text('utf-8').splitlines()]
            else:
                rows = select(folder, segment, world, profile, assets['normalizer_id'])
            for attempt in range(3):
                try:
                    prepare_binding(folder, segment, world_path, world, baseline)
                    break
                except subprocess.CalledProcessError:
                    if attempt == 2:
                        raise
                    archive_incomplete_download_preparation(folder)
        else:
            rows = [json.loads(line) for line in (folder/'sources.jsonl').read_text('utf-8').splitlines()]
        report = verify_segment(folder, segment)
        report.pop('selected_ids')
        if report['selected'] != len(rows):
            raise ValueError('Shared eligibility changed the saved selection; do not silently rebase it')
        segment.update(folder=folder.relative_to(PROJECT).as_posix(), selected=len(rows),
            counts=read(folder/'selection.json')['counts'], verification=report,
            artifacts={p.name:job.sha(p) for p in folder.iterdir() if p.is_file()})
        plan['segments'].append(segment)
        write(root/'plan_progress.json', plan)
        print(json.dumps(dict(cutoff=segment['cutoff'], **report)), flush=True)
    plan['status'] = 'prepared_offline'
    write(root/'plan.json', plan)
    result = verify(root)
    report_lines = ['BTC v2 Judge series: prepared offline; no LLM calls.', '',
        f"UTC scope: {plan['start_utc']} inclusive to {plan['end_exclusive_utc']} exclusive.",
        f"{result['selected']} selected headlines; {result['initial_batches']} initial batches; batch size20.",
        'GLM-5.3 Low / Relay. Existing BTC v1.0 prompt and seven-field contract unchanged.',
        'Exact accepted v2 snapshot per headline segment; weekly Istanbul Background prefixes frozen.',
        'Retrospective source-bounded study; actual worldview/Background availability remains in 2026.',
        'Cached archive boundary is partial-day coverage, not a claim that the final day is complete.',
        'Standing BTC v7.1 settings restored after each audited preparation; no MCP publication.', '',
        '| Worldview cutoff | Headline end (exclusive UTC) | Selected | Batches |',
        '|---|---|---:|---:|']
    report_lines.extend(f"| {s['cutoff']} | {s['end']} | {s['selected']} | {s['verification']['initial_batches']} |" for s in plan['segments'])
    (root/'REPORT.md').write_text('\n'.join(report_lines)+'\n', encoding='utf-8')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('--verify', action='store_true')
    args = parser.parse_args()
    root = args.root.resolve()
    if not root.is_relative_to(PROJECT/'worldview_judge/results/btc'):
        raise ValueError('Use the canonical BTC Judge results directory')
    root.mkdir(parents=True, exist_ok=True)
    with run_lock(root):
        result = verify(root) if args.verify else prepare(root)
    print(json.dumps({k:v for k,v in result.items() if k != 'segments'}), flush=True)


if __name__ == '__main__':
    main()
