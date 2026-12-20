"""Export the recovered Oil Judge cohort as an immutable MCP dataset."""
import argparse
from collections import Counter
from datetime import timedelta
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from . import judge_promotion as publisher
from .judged_messages import PROJECT, instant, local


CONFIGURATION = 'oil-judge-v1-worldv2-glm53-low'
DATASET = 'oil_judge_v1_worldv2_glm53low_20261208_mcp_v1'
CONSTRUCTION = 'oil-brent-worldview-v2-marketfeed'


def inventory(path):
    with path.open(encoding='utf-8') as stream:
        rows = [json.loads(line) for line in stream if line.strip()]
    indexed = {row['source_id']: row for row in rows}
    if len(indexed) != len(rows):
        raise ValueError(f'Duplicate source in {path.name}')
    return indexed


def derive(project, dataset_id, evidence, stamp):
    from worldview_judge.job import frozen_protocol

    run = local(project, evidence['run'])
    recovered = local(project, evidence['recovered'])
    for path, key in [(run / 'protocol.json', 'protocol_sha256'),
                      (run / 'FINAL_AUDIT.json', 'audit_sha256'),
                      (recovered / 'summary.json', 'recovery_sha256')]:
        if publisher.sha(path) != evidence[key]:
            raise ValueError(f'Oil publication evidence changed: {path.name}')
    protocol = frozen_protocol(run)
    audit = publisher.read(run / 'FINAL_AUDIT.json')
    recovery = publisher.read(recovered / 'summary.json')
    if (protocol['asset'] != 'oil' or audit['status'] != 'passed' or not all(audit['checks'].values())
            or recovery['parent_protocol_sha256'] != evidence['protocol_sha256']):
        raise ValueError('Oil recovery does not match an audited parent')
    for name, expected in recovery['files'].items():
        if publisher.sha(local(recovered, name)) != expected:
            raise ValueError(f'Oil recovery output changed: {name}')
    sources = inventory(run / 'inputs/sources.jsonl')
    judged = inventory(recovered / 'judgments.jsonl')
    pending = inventory(recovered / 'pending.jsonl')
    provenance = inventory(recovered / 'judgment_provenance.jsonl')
    if (judged.keys() != provenance.keys() or judged.keys() & pending.keys()
            or judged.keys() | pending.keys() != sources.keys()
            or (len(sources), len(judged), len(pending)) !=
            (protocol['total_sources'], recovery['accepted'], recovery['pending'])):
        raise ValueError('Oil publication inventory differs from the frozen cohort')
    recovered_ids = set()
    for stream in recovery['stream_evidence']:
        if publisher.sha(local(run, stream['stream'])) != stream['stream_sha256']:
            raise ValueError('Changed Oil recovery stream')
        for sid in stream['recovered_ids']:
            row = provenance[sid]
            if (row.get('recovery') != 'saved_interrupted_stream' or
                any(row[key] != stream[key] for key in ('request_token', 'request_id', 'stream_sha256'))
                    or sid in recovered_ids):
                raise ValueError('Oil recovered row provenance mismatch')
            recovered_ids.add(sid)
    if len(recovered_ids) != recovery['locally_recovered']:
        raise ValueError('Oil recovery source count mismatch')
    settings = protocol['effective_settings']
    config = dict(judge_version=protocol['workflow_version'], worldview_construction_version=CONSTRUCTION,
                  output_contract=protocol['validator_version'],
                  **{key: settings[key] for key in ('backend', 'model', 'reasoning')})
    bindings = {}
    for week in protocol['weekly_context']['weeks'].values():
        world_id = week['worldview_id']
        identity = (week['worldview_sha256'], week['worldview_available_at_utc'])
        if bindings.setdefault(world_id, identity) != identity:
            raise ValueError('Inconsistent dated Oil worldview binding')
    segments = []
    for world_id, (expected, available) in bindings.items():
        path = local(project, f'worldview_create/results/{world_id}/worldview.json')
        world = publisher.read(path)
        if (publisher.sha(path) != expected or world['asset'] != 'oil' or world['instrument'] != 'BRN1!'
                or world['prompt_version'] != CONSTRUCTION or world['available_at_utc'] != available):
            raise ValueError('Oil worldview differs from the frozen run')
        cutoff = world['cutoff_exclusive_utc']
        segments.append(dict(segment_id=cutoff[:10], publication_start_utc=cutoff,
            worldview_cutoff_exclusive_utc=cutoff, worldview_available_at_utc=available,
            worldview_id=world_id, worldview_sha256=expected, worldview_version=world['version']))
    segments.sort(key=lambda segment: instant(segment['publication_start_utc']))
    if len(segments) != 11 or instant(segments[0]['publication_start_utc']) != instant(protocol['start_utc']):
        raise ValueError('Oil publication must cover all eleven frozen cutoffs')
    by_world = {}
    for index, segment in enumerate(segments):
        segment['publication_end_exclusive_utc'] = (segments[index + 1]['publication_start_utc']
            if index + 1 < len(segments) else protocol['end_exclusive_utc'])
        by_world[segment['worldview_id']] = segment
    counts = {segment['segment_id']: Counter() for segment in segments}
    dates = {}
    exported = []
    for sid, source in sources.items():
        metadata = source['metadata']
        at = metadata['publication_time']
        segment = by_world[metadata['worldview_id']]
        if (metadata['channel'] != 'marketfeed' or metadata['worldview_sha256'] != segment['worldview_sha256']
                or not instant(segment['publication_start_utc']) <= instant(at) <
                instant(segment['publication_end_exclusive_utc'])):
            raise ValueError('Oil message is outside its dated worldview')
        segment_id = segment['segment_id']
        bucket = counts[segment_id]
        if sid in judged:
            judgment = judged[sid]
            if judgment['text'] != source['text'] or set(judgment) != set(publisher.FIELDS):
                raise ValueError('Oil judgment differs from its original or contract')
            available = provenance[sid]['available_at_utc']
            if not available or instant(available) < instant(at) or instant(available) > instant(stamp):
                raise ValueError('Invalid Oil judgment availability')
            dates[segment_id] = max(dates.get(segment_id, available), available, key=instant)
            if judgment['kind'] == 'excluded':
                bucket['excluded'] += 1
                continue
            row = dict(judgment, status='judged', classification_available_at_utc=available,
                       validation_available_at_utc=available, record_available_at_utc=available)
        else:
            unresolved = pending[sid]
            if unresolved['text'] != source['text'] or unresolved['status'] not in ('held', 'exhausted'):
                raise ValueError('Oil publication includes an unaccounted source')
            row = dict(source_id=sid, text=source['text'], topics=[], reason=None, direction=None,
                kind=None, strength=None, status='held', held_reason=unresolved['reason'],
                hold_scope=unresolved['scope'] or 'output_validation_exhausted',
                classification_available_at_utc=None, validation_available_at_utc=None,
                record_available_at_utc=stamp)
        row.update(publication_time=at, channel='marketfeed', technical_error=None,
            segment_id=segment_id, dataset_id=dataset_id, configuration_version=CONFIGURATION,
            **{key: segment[key] for key in segment if key.startswith('worldview_')},
            **{key: config[key] for key in ('judge_version', 'backend', 'model', 'reasoning')})
        bucket[row['status']] += 1
        exported.append(row)
    for segment in segments:
        bucket = counts[segment['segment_id']]
        segment.update(excluded_digest_count=bucket.pop('excluded', 0), status_counts=dict(bucket),
                       total_sources=sum(bucket.values()), judgments_available_at_utc=dates[segment['segment_id']])
    exported.sort(key=lambda row: (instant(row['publication_time']), row['source_id']))
    manifest = dict(version='light-judge-mcp-snapshot-v2', snapshot_id=dataset_id, dataset_id=dataset_id,
        configuration_version=CONFIGURATION, configuration=config, **config, asset='oil', instrument='BRN1!',
        source='marketfeed', published_at_utc=stamp, publication_start_utc=protocol['start_utc'],
        publication_end_inclusive_utc=(instant(protocol['end_exclusive_utc']) - timedelta(microseconds=1)).isoformat(),
        output_fields=publisher.FIELDS, total_sources=len(exported),
        status_counts=dict(Counter(row['status'] for row in exported)),
        strength_counts=dict(Counter(row['strength'] for row in exported if row['strength'] is not None)),
        kind_counts=dict(Counter(row['kind'] for row in exported if row['kind'] is not None)),
        excluded_digest_count=sum(s['excluded_digest_count'] for s in segments), segments=segments,
        application='retrospective_dated_worldview_segments', oil_publication=evidence, new_model_calls=0)
    return manifest, exported


def validate_source_export(project, manifest, rows):
    expected, exported = derive(project, manifest['dataset_id'], manifest['oil_publication'],
                                manifest['published_at_utc'])
    expected.update(messages_path=manifest['messages_path'], messages_sha256=manifest['messages_sha256'])
    if manifest != expected or rows != exported:
        raise ValueError('Oil MCP export differs from the audited source run')


def build(run, recovered, project=PROJECT):
    run, recovered, project = Path(run).resolve(), Path(recovered).resolve(), Path(project).resolve()
    evidence = dict(run=run.relative_to(project).as_posix(), recovered=recovered.relative_to(project).as_posix(),
        protocol_sha256=publisher.sha(run / 'protocol.json'), audit_sha256=publisher.sha(run / 'FINAL_AUDIT.json'),
        recovery_sha256=publisher.sha(recovered / 'summary.json'))
    output = project / 'worldview_output' / DATASET
    path = output / 'manifest.json'
    if output.exists():
        if publisher.validate_export(project, path).get('oil_publication') != evidence:
            raise ValueError('Oil dataset ID belongs to another export')
        return path
    manifest, rows = derive(project, DATASET, evidence, publisher.now())
    with TemporaryDirectory(dir=output.parent, prefix='oil-judge-') as temporary:
        stage = Path(temporary) / 'snapshot'
        stage.mkdir()
        data = stage / 'messages.jsonl'
        with data.open('w', encoding='utf-8', newline='\n') as stream:
            for row in rows:
                stream.write(json.dumps(row, ensure_ascii=False) + '\n')
        manifest.update(messages_path=(output / data.name).relative_to(project).as_posix(),
                        messages_sha256=publisher.sha(data))
        publisher.write(stage / path.name, manifest)
        stage.rename(output)
    publisher.validate_export(project, path)
    return path


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run', type=Path)
    parser.add_argument('recovered', type=Path)
    args = parser.parse_args()
    print(build(args.run, args.recovered))
