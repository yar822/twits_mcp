"""Freeze and verify the offline Oil Judge request template."""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path

from .btc_weekly_context_v1_1 import bounds, dated_observation, week_start
from .weekly_context_v1 import instant


ROOT = Path(__file__).resolve().parents[1]
AUDIT = ROOT / 'research/reviews/oil/judge_selection_counts_v2_20261207_v1'
OVERLAY = AUDIT / 'supply_demand_overlay_v0_4'
BACKGROUND = ROOT / ('research/worldview_construction/oil/'
                     'oil_brent_worldview_pilots_20261207_v1/bindings/background.json')
PROMPT = ROOT / 'config/worldview_judging/oil_judge_v1_0.txt'
VALIDATOR = ROOT / 'worldview_judge/light_contract_v291.py'


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def lines(path):
    with path.open(encoding='utf-8') as stream:
        yield from map(json.loads, stream)


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def require(condition, message):
    if not condition:
        raise ValueError(message)


def payload(sources):
    return json.dumps({'sources': sources}, ensure_ascii=False).encode('utf-8')


def prepare(output):
    scope = read(AUDIT / 'COUNTS.json')
    selection = read(OVERLAY / 'COUNTS.json')
    seal = read(OVERLAY / 'VALIDATION.json')
    for name, expected in seal['evidence_sha256'].items():
        require(digest(OVERLAY / name) == expected, f'Overlay seal mismatch: {name}')
    require(scope['normalizer_id'] == selection['normalizer_id'] == seal['normalizer_id'],
            'Overlay normalizer mismatch')
    descriptor = read(BACKGROUND)
    require((descriptor['instrument'], descriptor['channel'], descriptor['channel_id']) ==
            ('BRN1!', 'marketfeed', scope['channel_id']), 'Background source mismatch')
    evidence_path = ROOT / descriptor['decisions']['path']
    require(digest(evidence_path) == descriptor['decisions']['sha256'], 'Background seal mismatch')
    observations = []
    for row in lines(evidence_path):
        if row['decision'] in ('include', 'uncertain'):
            require(row['source_text_sha256'] == hashlib.sha256(row['text'].encode()).hexdigest(),
                    'Background text mismatch')
            observations.append((instant(row['publication_time']), row['source_id'], dated_observation(row)))
    observations.sort()
    decisions = {row['source_id']: row for row in lines(OVERLAY / 'decisions.jsonl') if row['keep']}
    require(len(decisions) == selection['scenarios']['balanced']['messages'], 'Selected count mismatch')
    require(len({row[1] for row in observations}) == len(observations), 'Duplicate Background source')
    output.mkdir(parents=True, exist_ok=False)
    (output / 'prefixes').mkdir()
    (output / 'sources').mkdir()
    (output / 'prompt.txt').write_bytes(PROMPT.read_bytes())
    (output / 'validator.py').write_bytes(VALIDATOR.read_bytes())
    prompt = PROMPT.read_text(encoding='utf-8').strip()
    batches = []
    weeks = []
    pilot_index = None
    for segment in scope['segments']:
        cutoff = instant(segment['start_utc'])
        end = instant(segment['end_exclusive_utc'])
        world_path = ROOT / 'worldview_create/results' / segment['worldview_id'] / 'worldview.json'
        require(digest(world_path) == segment['worldview_sha256'], 'Worldview seal mismatch')
        world = read(world_path)
        require(world['asset'] == 'oil' and world['instrument'] == 'BRN1!' and
                instant(world['cutoff_exclusive_utc']) == cutoff, 'Wrong worldview binding')
        topics = [{key: value for key, value in topic.items()
                   if key in {'name', 'scope', 'mechanism', 'observed_strength'}}
                  for topic in world['result']['topics']]
        for topic in topics:
            if isinstance(topic.get('observed_strength'), list):
                topic['observed_strength'] = [
                    {key: value for key, value in item.items() if key != 'evidence_ids'}
                    if isinstance(item, dict) else item for item in topic['observed_strength']]
        reference = {'instrument': 'BRN1!', 'topics': topics}
        groups = defaultdict(list)
        for match in read(AUDIT / segment['cutoff'] / 'matches.json'):
            row = decisions.pop(match['source_id'], None)
            if row is None:
                continue
            stamp = instant(row['publication_time'])
            require(cutoff <= stamp < end and row['publication_time'] == match['publication_time'] and
                    hashlib.sha256(row['text'].encode()).hexdigest() == match['source_text_sha256'],
                    'Frozen source mismatch')
            groups[week_start(row['publication_time'])].append(row)
        for week, rows in sorted(groups.items()):
            _, week_start_utc, week_end_utc = bounds(week)
            background_end = max(cutoff, week_start_utc)
            require(instant(descriptor['scope']['start_utc']) <= cutoff and background_end <=
                    instant(descriptor['scope']['end_exclusive_utc']), 'Incomplete Background coverage')
            history = [line for stamp, _, line in observations if cutoff <= stamp < background_end]
            key = f"{segment['cutoff']}_{week}"
            prefix_path = output / 'prefixes' / f'{key}.txt'
            prefix_path.write_bytes((prompt + '\n\nOIL WORLDVIEW\n' +
                json.dumps(reference, ensure_ascii=False, separators=(',', ':')) +
                '\n\nDATED BACKGROUND\n' + ''.join(history)).encode('utf-8'))
            weeks.append(dict(key=key, worldview_id=segment['worldview_id'],
                              worldview_sha256=segment['worldview_sha256'],
                              worldview_available_at_utc=world['available_at_utc'],
                              week_start_utc=week_start_utc.isoformat(), week_end_utc=week_end_utc.isoformat(),
                              background_end_exclusive_utc=background_end.isoformat(),
                              background_count=len(history), source_count=len(rows),
                              prefix_bytes=prefix_path.stat().st_size))
            ordered = sorted(rows, key=lambda row: (instant(row['publication_time']), row['source_id']))
            current = []
            groups_for_requests = []
            for row in ordered:
                source = {'source_id': row['source_id'], 'text': row['text']}
                require(len(payload([source])) <= 50000, 'Single source exceeds payload limit')
                if current and (len(current) == 20 or len(payload(current + [source])) > 50000):
                    groups_for_requests.append(current)
                    current = []
                current.append(source)
            if current:
                groups_for_requests.append(current)
            for group in groups_for_requests:
                index = len(batches) + 1
                body = output / 'sources' / f'{index:04}.json'
                body.write_bytes(payload(group))
                batches.append(dict(request=index, prefix=prefix_path.relative_to(output).as_posix(),
                                    body=body.relative_to(output).as_posix(), headlines=len(group)))
                if pilot_index is None and len(group) == 20 and history and segment['cutoff'] == '2026-06-20':
                    pilot_index = index
    expected = selection['scenarios']['balanced']
    require(not decisions and len(batches) == expected['initial_batches'] and
            sum(row['headlines'] for row in batches) == expected['messages'], 'Batch plan count mismatch')
    require(pilot_index is not None, 'No full pilot batch with Background')
    manifest = dict(version='light-worldview-judge-oil-v1.0-template', parent='light-worldview-judge-mx-v1.4',
                    status='offline_request_template', source='marketfeed', instrument='BRN1!',
                    availability_mode='retrospective_publication_time', batch_size=20, batch_max_bytes=50000,
                    start_utc=scope['start_utc'], end_exclusive_utc=scope['end_exclusive_utc'],
                    backend='GLM-5.3 Low via shared Relay', normalizer_id=scope['normalizer_id'],
                    output_contract='light-seven-field-contract-v2.9.1-digest-v3',
                    selection_version=selection['version'], selection_sha256=digest(OVERLAY / 'COUNTS.json'),
                    selection_validation_sha256=digest(OVERLAY / 'VALIDATION.json'),
                    background_revision=descriptor['revision'], background_sha256=digest(evidence_path),
                    prior_reports_enabled=False, new_model_calls=0, totals=expected,
                    pilot_request=pilot_index, weeks=weeks, batches=batches,
                    files={file.relative_to(output).as_posix(): digest(file)
                           for file in sorted(output.rglob('*')) if file.is_file()})
    save(output / 'manifest.json', manifest)
    return manifest


def verify(output):
    manifest = read(output / 'manifest.json')
    for name, expected in manifest['files'].items():
        path = (output / name).resolve()
        require(path.is_relative_to(output.resolve()) and digest(path) == expected,
                f'Template hash mismatch: {name}')
    return manifest


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('prepare', 'verify'))
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    result = (prepare if args.action == 'prepare' else verify)(args.output.resolve())
    print(json.dumps({key: result[key] for key in ('status', 'totals', 'pilot_request', 'new_model_calls')}))
