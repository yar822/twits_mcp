"""Export the audited USD/RUB Judge series with original source identities."""
import argparse
from collections import Counter
from datetime import timedelta
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from . import judge_promotion as publisher
from .judge_promotion_nq_v1 import inventory
from .judged_messages import PROJECT, instant, local

DATASET = 'si_judge_v11_all_cutoffs_glm53low_20261209_mcp_v1'
CONFIGURATION = 'si-judge-v11-worldv1-glm53-low'
FILES = ('protocol.json', 'FINAL_AUDIT.json', 'summary.json', 'judgments.jsonl',
         'pending.jsonl', 'judgment_provenance.jsonl')
CHANNELS = {'marketfeed': 0, 'markettwits': 1}


def derive(project, dataset_id, evidence, stamp):
    from worldview_judge.job import frozen_protocol
    from worldview_judge import light_contract_v291 as contract

    run = local(project, evidence['run'])
    if any(publisher.sha(run / name) != evidence['files'][name] for name in FILES):
        raise ValueError('USD/RUB export evidence changed')
    protocol = frozen_protocol(run)
    audit = publisher.read(run / 'FINAL_AUDIT.json')
    summary = publisher.read(run / 'summary.json')
    if (protocol['asset'] != 'si' or protocol['validator_version'] != contract.VERSION
            or summary['status'] != 'completed' or summary['untouched'] or summary['technical']
            or audit['status'] != 'passed' or not all(audit['checks'].values())):
        raise ValueError('USD/RUB run did not pass final validation')
    sources = inventory(run / 'inputs/sources.jsonl')
    judged = inventory(run / 'judgments.jsonl')
    pending = inventory(run / 'pending.jsonl')
    provenance = inventory(run / 'judgment_provenance.jsonl')
    if (judged.keys() != provenance.keys() or judged.keys() & pending.keys()
            or judged.keys() | pending.keys() != sources.keys()
            or (len(sources), len(judged), len(pending)) !=
            (protocol['total_sources'], summary['accepted'], summary['pending'])):
        raise ValueError('USD/RUB run inventory mismatch')
    with sqlite3.connect((run / 'checkpoint.sqlite3').as_uri() + '?mode=ro', uri=True) as db:
        checkpoint = {sid: (status, text, json.loads(metadata), output, proof)
                      for sid, status, text, metadata, output, proof in db.execute(
                          'SELECT id,status,text,metadata,judgment,provenance FROM sources')}
    if checkpoint.keys() != sources.keys():
        raise ValueError('USD/RUB checkpoint inventory mismatch')

    template = publisher.read(run / 'inputs/template_manifest.json')
    construction = 'usdrub-worldview-v1-two-source'
    settings = protocol['effective_settings']
    config = dict(judge_version=protocol['workflow_version'], worldview_construction_version=construction,
                  output_contract=contract.VERSION,
                  **{key: settings[key] for key in ('backend', 'model', 'reasoning')})
    segments = []
    for window in template['segments']:
        binding = window['binding']
        date = window['cutoff']
        registered = local(project, 'worldview_create/results/' + binding['worldview_id'] + '/worldview.json')
        frozen = run / 'inputs/worldviews' / (date + '.json')
        world = publisher.read(frozen)
        if (publisher.sha(frozen) != binding['worldview_sha256']
                or publisher.sha(registered) != binding['worldview_sha256']
                or world['asset'] != 'si' or world['prompt_version'] != construction
                or world['available_at_utc'] != binding['worldview_available_at_utc']
                or instant(world['cutoff_exclusive_utc']) != instant(binding['worldview_cutoff_exclusive_utc'])):
            raise ValueError('Registered USD/RUB worldview differs from frozen binding')
        segments.append(dict(segment_id=date, publication_start_utc=binding['worldview_cutoff_exclusive_utc'],
                             worldview_version=world['version'], **binding))
    if len(segments) != 11 or instant(segments[0]['publication_start_utc']) != instant(protocol['start_utc']):
        raise ValueError('Expected the complete eleven-cutoff USD/RUB series')
    for index, segment in enumerate(segments):
        segment['publication_end_exclusive_utc'] = (segments[index + 1]['publication_start_utc']
            if index + 1 < len(segments) else protocol['end_exclusive_utc'])
    by_world = {segment['worldview_id']: segment for segment in segments}
    counts = {segment['segment_id']: Counter() for segment in segments}
    dates, records, seen = {}, [], set()
    for sid, source in sources.items():
        metadata = source['metadata']
        status, text, saved_metadata, output, proof = checkpoint[sid]
        if text != source['text'] or saved_metadata != metadata:
            raise ValueError('Checkpoint differs from frozen original')
        at, channel, original = (metadata[key] for key in ('publication_time', 'source', 'origin_source_id'))
        segment = by_world[metadata['worldview_id']]
        week = protocol['weekly_context']['weeks'][metadata['judge_week']]
        if (original in seen or sid != original * 2 + CHANNELS[channel]
                or metadata['channel_id'] != CHANNELS[channel]
                or week['worldview_id'] != segment['worldview_id']
                or metadata['worldview_sha256'] != segment['worldview_sha256']
                or not instant(segment['publication_start_utc']) <= instant(at) < min(
                    instant(segment['publication_end_exclusive_utc']),
                    instant(template['source_ends_exclusive_utc'][channel]))):
            raise ValueError('Invalid original identity or dated USD/RUB binding')
        seen.add(original)
        segment_id = segment['segment_id']
        bucket = counts[segment_id]
        if sid in judged:
            judgment = judged[sid]
            if (status != 'accepted' or json.loads(output) != judgment
                    or dict(json.loads(proof), source_id=sid) != provenance[sid]):
                raise ValueError('Accepted USD/RUB judgment or provenance changed')
            valid, errors, extras = contract.partition({'results': [judgment]},
                [dict(source_id=str(sid), text=text)], week['topics'])
            if errors or extras or len(valid) != 1 or valid[0]['judgment'] != judgment:
                raise ValueError('USD/RUB judgment fails dated contract')
            available = provenance[sid]['available_at_utc']
            if not instant(at) <= instant(available) <= instant(stamp):
                raise ValueError('Invalid USD/RUB judgment availability')
            dates[segment_id] = max(dates.get(segment_id, available), available, key=instant)
            if judgment['kind'] == 'excluded':
                bucket['excluded'] += 1
                continue
            row = dict(judgment, status='judged', classification_available_at_utc=available,
                       validation_available_at_utc=available, record_available_at_utc=available)
        else:
            unresolved = pending[sid]
            if (status not in ('held', 'exhausted') or unresolved['status'] != status
                    or unresolved['text'] != text or unresolved['metadata'] != metadata):
                raise ValueError('Unresolved USD/RUB inventory changed')
            row = dict(text=text, topics=[], reason=None, direction=None, kind=None, strength=None,
                       status='held', held_reason=unresolved['reason'],
                       hold_scope=unresolved['scope'] or 'output_validation_exhausted',
                       classification_available_at_utc=None, validation_available_at_utc=None,
                       record_available_at_utc=stamp)
        row.update(source_id=original, channel=channel, publication_time=at, technical_error=None,
                   segment_id=segment_id, dataset_id=dataset_id, configuration_version=CONFIGURATION,
                   **{key: value for key, value in segment.items() if key.startswith('worldview_')},
                   **{key: config[key] for key in ('judge_version', 'backend', 'model', 'reasoning')})
        records.append(row)
        bucket[row['status']] += 1
    for segment in segments:
        bucket = counts[segment['segment_id']]
        segment.update(excluded_digest_count=bucket.pop('excluded', 0), status_counts=dict(bucket),
                       total_sources=sum(bucket.values()), judgments_available_at_utc=dates[segment['segment_id']])
    excluded = sum(segment['excluded_digest_count'] for segment in segments)
    if len(records) + excluded != len(sources):
        raise ValueError('USD/RUB export accounting mismatch')
    records.sort(key=lambda row: (instant(row['publication_time']), row['source_id']))
    manifest = dict(version='light-judge-mcp-snapshot-v2', snapshot_id=dataset_id, dataset_id=dataset_id,
        configuration_version=CONFIGURATION, configuration=config, **config, asset='si', instrument='USDRUB',
        source='marketfeed+markettwits', published_at_utc=stamp, publication_start_utc=protocol['start_utc'],
        publication_end_inclusive_utc=(instant(protocol['end_exclusive_utc']) - timedelta(microseconds=1)).isoformat(),
        source_ends_exclusive_utc=template['source_ends_exclusive_utc'],
        output_fields=publisher.FIELDS, total_sources=len(records),
        status_counts=dict(Counter(row['status'] for row in records)),
        strength_counts=dict(Counter(row['strength'] for row in records if row['strength'] is not None)),
        kind_counts=dict(Counter(row['kind'] for row in records if row['kind'] is not None)),
        excluded_digest_count=excluded, segments=segments, application='retrospective_dated_worldview_segments',
        si_publication=evidence, new_model_calls=0)
    return manifest, records


def validate_source_export(project, manifest, rows):
    expected, records = derive(project, manifest['dataset_id'], manifest['si_publication'],
                               manifest['published_at_utc'])
    expected.update(messages_path=manifest['messages_path'], messages_sha256=manifest['messages_sha256'])
    if manifest != expected or rows != records:
        raise ValueError('USD/RUB MCP export differs from the audited source run')


def build(run, project=PROJECT):
    run, project = Path(run).resolve(), Path(project).resolve()
    evidence = dict(run=run.relative_to(project).as_posix(),
                    files={name: publisher.sha(run / name) for name in FILES})
    output = project / 'worldview_output' / DATASET
    path = output / 'manifest.json'
    if output.exists():
        if publisher.validate_export(project, path).get('si_publication') != evidence:
            raise ValueError('USD/RUB dataset already belongs to another export')
        return path
    manifest, records = derive(project, DATASET, evidence, publisher.now())
    with TemporaryDirectory(dir=output.parent, prefix='si-judge-') as temporary:
        stage = Path(temporary) / 'snapshot'
        stage.mkdir()
        data = stage / 'messages.jsonl'
        with data.open('w', encoding='utf-8', newline='\n') as stream:
            for record in records:
                stream.write(json.dumps(record, ensure_ascii=False) + '\n')
        manifest.update(messages_path=(output / 'messages.jsonl').relative_to(project).as_posix(),
                        messages_sha256=publisher.sha(data))
        publisher.write(stage / 'manifest.json', manifest)
        stage.rename(output)
    publisher.validate_export(project, path)
    return path


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run', type=Path)
    print(build(parser.parse_args().run))
