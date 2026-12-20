"""Freeze the audited USD/RUB v4 selection and dated judging context."""
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import sqlite3
import time

from llm_backend.files import save
from twits_mcp import workflow_settings
from twits_mcp.message_matching_v3 import hits
from twits_mcp.message_reader_v4 import load_messages
from worldview_create.background_publication import read_snapshot

from .btc_weekly_context_v1_1 import bounds, week_start
from .si_unattended_pilot_v1 import MARKER, batch_ids, instant, read, sha, write_rows
from .si_weekly_context_v1 import dated_observation

COUNT = Path('research/reviews/si/judge_keyword_refresh_counts_20261209_v1')
TARGET = Path('worldview_judge/results/si/si_judge_v11_all_template_20261209_v1')
SOURCES = {'marketfeed': 0, 'markettwits': 1}
CARDS = ('name', 'scope', 'subtopics', 'mechanism', 'positive_change', 'negative_change',
         'business_as_usual', 'ambiguity', 'evidence_limits', 'observed_strength')


def public_fields(value):
    if isinstance(value, dict):
        return {key: public_fields(item) for key, item in value.items()
                if key not in ('id', 'evidence_ids', 'keyword_rules')}
    if isinstance(value, list):
        return [public_fields(item) for item in value]
    return value


def text_sha(value):
    return hashlib.sha256(value.encode('utf-8')).hexdigest()



def read_stable(*args, **kwargs):
    for attempt in range(24):
        try:
            return load_messages(*args, **kwargs)
        except ValueError as error:
            temporary = str(error) in ('Source download incomplete',
                                       'Source eligibility changed during shared reading; retry against a stable source')
            if not temporary or attempt == 23:
                raise
            time.sleep(5)

def materialize(db_path, profile, name, start, end, matches, identity, rules):
    if not matches:
        return [], None
    ids = list(matches)
    selected = []
    with sqlite3.connect(db_path.resolve().as_uri() + '?mode=ro', uri=True) as db:
        for i in range(0, len(ids), 500):
            chunk = ids[i:i + 500]
            placeholders = ','.join('?' for _ in chunk)
            selected.extend(dict(source_id=sid, text=body,
                                 publication_time=matches[sid]['publication_time'])
                            for sid, body in db.execute(
                                'SELECT message_id,message FROM messages WHERE channel_id=? '
                                f'AND message_id IN ({placeholders})', (profile['channel_id'], *chunk)))
    loaded = read_stable(db_path, channel_id=profile['channel_id'], source_name=name,
                           start=start, end_exclusive=end, selected=selected, normalizer_id=identity)
    if loaded['excluded'] or len(loaded['messages']) != len(matches):
        raise ValueError(f'Selected {name} eligibility changed at {start}')
    rows = []
    for row in loaded['messages']:
        sid = int(str(row['source_id']).rsplit(':', 1)[-1])
        match = matches[sid]
        routes = hits(row, rules)
        if (row['source_text_sha256'] != match['source_text_sha256']
                or text_sha(row['normalized_text']) != match['normalized_text_sha256']
                or instant(row['publication_time']) != instant(match['publication_time'])
                or [route for route in routes if route != 'direct_usdrub'] != match['topic_ids']
                or ('direct_usdrub' in routes) != match['direct_match']):
            raise ValueError(f'Sealed keyword/input mismatch for {name}:{sid}')
        rows.append(dict(source_id=sid * 2 + SOURCES[name], text=row['text'], metadata=dict(
            **match, normalized_text=row['normalized_text'], source=name, channel_id=SOURCES[name],
            origin_source_id=sid)))
    return rows, loaded['provenance']


def build():
    counts = read(COUNT / 'COUNTS.json')
    active = workflow_settings.load_active()
    selected = active['instruments']['si']['workflows']['worldview_judging']
    prompt_res = active['resources'][selected['asset_settings']['judge_prompt_resource']]
    prompt = Path(prompt_res['path'])
    validator = active['resources']['judge_validator']
    if sha(prompt) != prompt_res['sha256'] or sha(validator['path']) != validator['sha256']:
        raise ValueError('Active SI prompt or validator hash mismatch')
    profiles = {name: read(Path(f'config/worldview_construction/usdrub_v1/source_{name}.json'))
                for name in SOURCES}
    descriptors = {}
    evidence = []
    for name in SOURCES:
        reference = active['resources']['si_judge_bg_' + name]
        descriptor, _, rows = read_snapshot(reference)
        profile = profiles[name]
        if (descriptor['instrument'], descriptor['channel'], descriptor['channel_id']) != (
                'USDRUB', name, profile['channel_id']):
            raise ValueError('SI Background scope mismatch')
        descriptors[name] = descriptor
        scope_end = descriptor.get('observed_through_exclusive_utc', descriptor['scope']['end_exclusive_utc'])
        selected_evidence = [row for row in rows if row['decision'] in ('include', 'uncertain')
                             and instant(row['publication_time']) >= instant(counts['start_utc'])]
        eligible = read_stable(Path(profile['archive_path']), channel_id=profile['channel_id'],
            source_name=name, start=counts['start_utc'], end_exclusive=scope_end,
            selected=selected_evidence, normalized=False)
        descriptors[name] = dict(descriptor, judge_eligibility=eligible['provenance'],
                                 judge_exclusions=eligible['excluded'])
        evidence.extend(dict(row, source=name) for row in eligible['messages'])
    evidence.sort(key=lambda row: (instant(row['publication_time']), row['source_id']))
    TARGET.mkdir(parents=True)
    (TARGET / 'prefixes').mkdir()
    (TARGET / 'worldviews').mkdir()
    rows, weeks, segments = [], {}, []
    used_evidence = {}
    for segment in counts['segments']:
        date = segment['cutoff']
        print('Freezing', date, flush=True)
        cutoff = date + 'T00:00:00Z'
        folder = COUNT / date
        world_path = Path('worldview_create/results') / segment['worldview_id'] / 'worldview.json'
        if sha(world_path) != segment['worldview_sha256']:
            raise ValueError('Refreshed worldview changed')
        world_copy = TARGET / 'worldviews' / (date + '.json')
        world_copy.write_bytes(world_path.read_bytes())
        if sha(world_copy) != segment['worldview_sha256']:
            raise ValueError('Worldview changed during copy')
        world = read(world_copy)
        if instant(world['cutoff_exclusive_utc']) != instant(cutoff):
            raise ValueError('Wrong worldview cutoff')
        rules = read(folder / 'compiled_rules.json')['v4']
        if rules['normalizer_id'] != counts['v4_normalizer_id']:
            raise ValueError('Wrong normalizer binding')
        reference = dict(instrument='USDRUB', topics=[
            public_fields({key: card[key] for key in CARDS if key in card})
            for card in world['result']['topics']])
        names = [topic['name'] for topic in reference['topics']]
        if len(set(names)) != len(names):
            raise ValueError('Ambiguous worldview topic name')
        base = (prompt.read_text(encoding='utf-8').rstrip() + '\n\n' + MARKER + '\n'
                + json.dumps(reference, ensure_ascii=False, separators=(',', ':')))
        binding = dict(worldview_id=segment['worldview_id'], worldview_sha256=segment['worldview_sha256'],
                       worldview_cutoff_exclusive_utc=cutoff, worldview_available_at_utc=world['available_at_utc'])
        segment_rows = []
        provenance = {}
        for name, profile in profiles.items():
            source = segment['sources'][name]
            matches = {r['source_id']: r for r in read(folder / f'{name}_matches.json')}
            if len(matches) != source['selected']:
                raise ValueError('Source selection count mismatch')
            part, provenance[name] = materialize(Path(profile['archive_path']), profile, name,
                cutoff, source['end_exclusive_utc'], matches, counts['v4_normalizer_id'], rules)
            segment_rows.extend(part)
        segment_rows.sort(key=lambda r: (instant(r['metadata']['publication_time']), r['source_id']))
        for row in segment_rows:
            metadata = row['metadata']
            week = week_start(metadata['publication_time'])
            key = date + '_' + week
            metadata.update(binding, judge_week=key, worldview_application='cutoff_compliant')
            if key in weeks:
                continue
            _, week_start_utc, week_end_utc = bounds(week)
            begin, end = instant(cutoff), max(instant(cutoff), week_start_utc)
            if end > begin:
                for descriptor in descriptors.values():
                    scope = descriptor['scope']
                    observed_end = descriptor.get('observed_through_exclusive_utc', scope['end_exclusive_utc'])
                    if instant(scope['start_utc']) > begin or instant(observed_end) < end:
                        raise ValueError(f'Background coverage gap at {key}')
            observations = [item for item in evidence if begin <= instant(item['publication_time']) < end]
            used_evidence.update((item['source_id'], item) for item in observations)
            dates = dict(timezone='Europe/Istanbul', background_start_utc=begin.isoformat(),
                         background_end_exclusive_utc=end.isoformat(), week_start_utc=week_start_utc.isoformat(),
                         week_end_exclusive_utc=week_end_utc.isoformat())
            prefix = Path('prefixes') / (key + '.txt')
            (TARGET / prefix).write_text(base + '\n\nHISTORICAL BACKGROUND (chronological JSON lines)\n'
                + ''.join(dated_observation(item) for item in observations) + '\nCONTEXT WINDOWS\n'
                + json.dumps(dates) + '\n', encoding='utf-8')
            weeks[key] = dict(binding, **dates, prefix=prefix.as_posix(), topics=names,
                              observation_count=len(observations),
                              background_source_ids=[item['source_id'] for item in observations])
        rows.extend(segment_rows)
        segments.append(dict(segment, binding=binding, compiled_rules=rules, selected_reader=provenance))
    lookup = {row['source_id']: dict(text=row['text'], metadata=json.dumps(row['metadata'])) for row in rows}
    initial = batch_ids(list(lookup), lookup, counts['batch_size'], counts['batch_max_bytes'])
    if len(rows) != len(lookup) or len(rows) != counts['totals']['selected'] or len(initial) != counts['totals']['initial_requests']:
        raise ValueError('Series inventory or initial request count differs from the offline audit')
    # A full seed first, with chronological order preserved within its week.
    first_by_week = {}
    for batch in initial:
        first_by_week.setdefault(json.loads(lookup[batch[0]]['metadata'])['judge_week'], batch)
    seed_key = next(key for key, batch in first_by_week.items() if len(batch) == counts['batch_size'])
    seed_first = '0_' + seed_key
    weeks[seed_first] = weeks.pop(seed_key)
    for row in rows:
        if row['metadata']['judge_week'] == seed_key:
            row['metadata']['judge_week'] = seed_first
            lookup[row['source_id']]['metadata'] = json.dumps(row['metadata'])
    initial = batch_ids(list(lookup), lookup, counts['batch_size'], counts['batch_max_bytes'])
    if initial[0] != first_by_week[seed_key]:
        raise ValueError('Full seed ordering changed the frozen batches')
    write_rows(TARGET / 'sources.jsonl', rows)
    save(TARGET / 'background.json', dict(descriptors=descriptors, evidence=list(used_evidence.values())))
    save(TARGET / 'initial_batches.json', initial)
    manifest = dict(version='si-judge-all-template-v1', asset='si', start_utc=counts['start_utc'],
                    end_exclusive_utc=max(counts['source_ends_exclusive_utc'].values(), key=instant),
                    source_ends_exclusive_utc=counts['source_ends_exclusive_utc'],
                    segments=segments, weeks=weeks, normalizer_id=counts['v4_normalizer_id'],
                    selection_audit_sha256=sha(COUNT / 'COUNTS.json'), validator_sha256=validator['sha256'],
                    prompt_sha256=prompt_res['sha256'], batch_size=counts['batch_size'],
                    batch_max_bytes=counts['batch_max_bytes'], total_sources=len(rows), initial_requests=len(initial),
                    files={p.relative_to(TARGET).as_posix(): sha(p) for p in TARGET.rglob('*') if p.is_file()})
    save(TARGET / 'manifest.json', manifest)
    print(f'{len(rows)} headlines, {len(initial)} initial batches, {len(weeks)} weekly prefixes')


if __name__ == '__main__':
    build()
