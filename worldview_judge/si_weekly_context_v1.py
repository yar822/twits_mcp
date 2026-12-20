"""MX weekly prefixes with cumulative post-cutoff Background."""
import hashlib
import json
from pathlib import Path

from .btc_weekly_context_v1_1 import bounds, week_start
from .weekly_context_v1 import instant, observation

VERSION = 'si-cumulative-weekly-context-v1'


def dated_observation(row):
    record = json.loads(observation(row))
    record['date'] = instant(row['publication_time']).date().isoformat()
    return json.dumps(record, ensure_ascii=False, separators=(',', ':')) + '\n'


def build_prefixes(run, base, sources, publication_times, cutoff, descriptor, observations):
    source_weeks = {str(r['source_id']): week_start(publication_times[r['source_id']]) for r in sources}
    folder = Path(run) / 'inputs/weekly_prefixes'
    folder.mkdir(parents=True)
    coverage_start = instant(descriptor['scope']['start_utc'])
    coverage_end = instant(descriptor.get('observed_through_exclusive_utc', descriptor['scope']['end_exclusive_utc']))
    observations = sorted(observations, key=lambda row: (instant(row['publication_time']), str(row['source_id'])))
    weeks = {}
    for week in sorted(set(source_weeks.values())):
        _, end, decision = bounds(week)
        start = instant(cutoff)
        if end < start:
            end = start
        selected = [r for r in observations if start <= instant(r['publication_time']) < end]
        if coverage_start > start or coverage_end < end:
            raise ValueError('SI historical Background coverage is incomplete')
        dates = {'decision_week': week, 'timezone': 'Europe/Istanbul',
                 'worldview_cutoff_exclusive_utc': cutoff,
                 'background_start_utc': start.isoformat(), 'background_end_exclusive_utc': end.isoformat(),
                 'recent_start_utc': bounds(week)[1].isoformat(), 'decision_cutoff_exclusive_utc': decision.isoformat()}
        path = folder / (week + '.txt')
        path.write_text(base.rstrip() + '\n\nHISTORICAL BACKGROUND (chronological JSON lines)\n' +
                        ''.join(dated_observation(row) for row in selected) +
                        '\nCONTEXT WINDOWS\n' + json.dumps(dates) + '\n', encoding='utf-8')
        weeks[week] = dict(prefix=path.relative_to(run).as_posix(), observation_count=len(selected),
                           uncovered_intervals=[], **dates)
    return dict(version=VERSION, source_weeks=source_weeks, weeks=weeks,
                worldview_cutoff_exclusive_utc=cutoff)


def background(run, resolved, paths, world, rows, loaded, profile, resource, project):
    from llm_backend.files import save
    from twits_mcp.message_reader import load_messages
    from worldview_create.background_publication import read_snapshot
    times = {r['source_id']: r['metadata']['publication_time'] for r in rows}
    weeks = {week_start(t) for t in times.values()}
    oldest = instant(world['cutoff_exclusive_utc'])
    newest = max(oldest, max(bounds(w)[1] for w in weeks))
    observations = []
    descriptors = {}
    for source in profile['sources']:
        key = source['background_resource']
        path = resource(run, resolved, key)
        descriptor, _, evidence = read_snapshot(dict(path=resolved['resources'][key]['path'],
                   sha256=hashlib.sha256(path.read_bytes()).hexdigest()), project=project)
        if (descriptor['instrument'], descriptor['channel'], descriptor['channel_id']) != ('USDRUB', source['source'], source['channel_id']):
            raise ValueError('SI Background scope mismatch')
        if instant(descriptor['scope']['start_utc']) > oldest or instant(descriptor.get('observed_through_exclusive_utc', descriptor['scope']['end_exclusive_utc'])) < newest:
            raise ValueError('SI historical Background coverage is incomplete')
        if newest == oldest:
            descriptors[source['source']] = descriptor
            continue
        selected = [r for r in evidence if r['decision'] in ('include', 'uncertain') and oldest <= instant(r['publication_time']) < newest]
        batch = load_messages(project/source['archive_path'], channel_id=source['channel_id'], source_name=source['source'],
               start=oldest.isoformat(), end_exclusive=newest.isoformat(), selected=selected, normalized=True,
               normalizer_id=resolved['asset_settings']['normalizer_id'])
        save(Path(run)/('inputs/background_filter_' + source['source'] + '.json'), batch['provenance'])
        save(Path(run)/('inputs/background_exclusions_' + source['source'] + '.json'), batch['excluded'])
        observations.extend(dict(r, source=source['source']) for r in batch['messages'])
        descriptors[source['source']] = descriptor
    save(Path(run)/'inputs/background_observations.json', observations)
    combined = dict(scope=dict(start_utc=oldest.isoformat(), end_exclusive_utc=newest.isoformat()))
    weekly = build_prefixes(run, paths['prefix'].read_text(encoding='utf-8'), rows, times,
                            world['cutoff_exclusive_utc'], combined, observations)
    weekly.update(background_revisions={k:d['revision'] for k,d in descriptors.items()},
                  availability_mode='retrospective_publication_time', background_sources=descriptors)
    return weekly
