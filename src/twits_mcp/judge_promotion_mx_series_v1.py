"""Assemble the dated MX series from audited runs and its published October segment."""
import argparse
from collections import Counter
from datetime import timedelta
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from . import judge_promotion as publisher
from .judge_promotion_mx_v1 import CONFIGURATION, derive as derive_run, rows
from .judged_messages import PROJECT, PUBLICATION, instant, local


def evidence(project, run):
    return dict(run=run.relative_to(project).as_posix(), protocol_sha256=publisher.sha(run/'protocol.json'),
                audit_sha256=publisher.sha(run/'FINAL_AUDIT.json'),
                pool_sha256=publisher.sha(run/'processed_pool/SUMMARY.json'))


def derive(project, dataset_id, series, stamp):
    plan_path = local(project, series['plan'])
    if publisher.sha(plan_path) != series['plan_sha256']:
        raise ValueError('MX series plan changed')
    plan = publisher.read(plan_path)
    if len(plan['segments']) != 11 or len(series['runs']) != 11:
        raise ValueError('The full eleven-cutoff MX plan is required')
    parent_path = local(project, series['parent_manifest'])
    if publisher.sha(parent_path) != plan['parent_manifest_sha256']:
        raise ValueError('Carried October publication changed')
    parent = publisher.validate_export(project, parent_path)
    if parent['dataset_id'] != plan['parent_dataset'] or parent['configuration_version'] != CONFIGURATION:
        raise ValueError('Unexpected carried dataset')
    config = parent['configuration']
    segments, exported = [], []
    for window, sealed in zip(plan['segments'], series['runs'], strict=True):
        run = local(project, sealed['run'])
        if run != Path(window['run']).resolve():
            raise ValueError('Run differs from the frozen MX series plan')
        protocol = publisher.read(run/'protocol.json')
        for key, planned in [('start_utc', window['start']), ('end_exclusive_utc', window['end']),
                             ('worldview_sha256', window['worldview_sha256']), ('total_sources', window['selected'])]:
            if protocol[key] != planned:
                raise ValueError(f'MX run differs from plan: {key}')
        manifest, records = derive_run(project, dataset_id, sealed, stamp)
        if manifest['configuration'] != config:
            raise ValueError('MX series changes Judge configuration')
        segment = manifest['segments'][0]
        if segment['worldview_id'] != window['worldview_id']:
            raise ValueError('MX worldview ID differs from plan')
        if any(not instant(window['start']) <= instant(r['publication_time']) < instant(window['end'])
               for r in records):
            raise ValueError('New judgment is outside its exact source interval')
        if len(records) + segment['excluded_digest_count'] != window['selected']:
            raise ValueError('Incomplete series segment accounting')
        if 'carried_until_exclusive' in window:
            old = next(s for s in parent['segments'] if s['segment_id'] == segment['segment_id'])
            if (old['worldview_sha256'] != segment['worldview_sha256'] or
                    instant(old['publication_end_exclusive_utc']) != instant(window['start'])):
                raise ValueError('October carry-forward is not contiguous')
            carried = [dict(r, dataset_id=dataset_id)
                       for r in rows(local(project, parent['messages_path']))
                       if r['segment_id'] == old['segment_id']]
            if len(carried) != old['total_sources']:
                raise ValueError('October carry-forward inventory differs')
            records.extend(carried)
            segment['excluded_digest_count'] += old['excluded_digest_count']
            segment['judgments_available_at_utc'] = max(
                old['judgments_available_at_utc'], segment['judgments_available_at_utc'], key=instant)
        elif instant(window['start']) != instant(segment['publication_start_utc']):
            raise ValueError('Gap between a worldview cutoff and new judgments')
        segment.update(total_sources=len(records), status_counts=dict(Counter(r['status'] for r in records)))
        if segments and instant(segments[-1]['publication_end_exclusive_utc']) != instant(segment['publication_start_utc']):
            raise ValueError('Dated series has a coverage gap or overlap')
        segments.append(segment)
        exported.extend(records)
    if len({r['source_id'] for r in exported}) != len(exported):
        raise ValueError('Original numeric IDs collide in the assembled MX series')
    exported.sort(key=lambda r: (instant(r['publication_time']), r['source_id']))
    manifest = dict(version='light-judge-mcp-snapshot-v2', snapshot_id=dataset_id, dataset_id=dataset_id,
                    configuration_version=CONFIGURATION, configuration=config, **config,
                    asset='mx', instrument='MX1!', source='marketfeed+markettwits', published_at_utc=stamp,
                    publication_start_utc=segments[0]['publication_start_utc'],
                    publication_end_inclusive_utc=(instant(segments[-1]['publication_end_exclusive_utc'])
                                                   - timedelta(microseconds=1)).isoformat(),
                    output_fields=publisher.FIELDS, total_sources=len(exported),
                    status_counts=dict(Counter(r['status'] for r in exported)),
                    strength_counts=dict(Counter(r['strength'] for r in exported if r['strength'] is not None)),
                    kind_counts=dict(Counter(r['kind'] for r in exported if r['kind'] is not None)),
                    excluded_digest_count=sum(s['excluded_digest_count'] for s in segments), segments=segments,
                    application='retrospective_dated_worldview_segments', mx_series_publication=series,
                    parent_snapshot_id=parent['dataset_id'], new_model_calls=0)
    return manifest, exported


def validate_source_export(project, manifest, exported):
    expected, records = derive(project, manifest['dataset_id'], manifest['mx_series_publication'],
                               manifest['published_at_utc'])
    expected.update(messages_path=manifest['messages_path'], messages_sha256=manifest['messages_sha256'])
    if manifest != expected or exported != records:
        raise ValueError('MX series publication differs from its audited inputs')


def build(plan_path, project=PROJECT):
    project, plan_path = Path(project).resolve(), Path(plan_path).resolve()
    plan = publisher.read(plan_path)
    registry = publisher.read(project/PUBLICATION)
    parent = registry['datasets']['mx'][plan['parent_dataset']]
    series = dict(plan=plan_path.relative_to(project).as_posix(), plan_sha256=publisher.sha(plan_path),
                  parent_manifest=parent['manifest_path'],
                  runs=[evidence(project, Path(s['run'])) for s in plan['segments']])
    dataset_id = plan_path.parent.name
    output = project/'worldview_output'/dataset_id
    manifest_path = output/'manifest.json'
    if output.exists():
        existing = publisher.validate_export(project, manifest_path)
        if existing.get('mx_series_publication') != series:
            raise ValueError('Existing MX export belongs to a different series')
        return manifest_path
    manifest, records = derive(project, dataset_id, series, publisher.now())
    with TemporaryDirectory(dir=output.parent, prefix='mx-series-') as temporary:
        stage = Path(temporary)/'snapshot'
        stage.mkdir()
        data = stage/'messages.jsonl'
        with data.open('w', encoding='utf-8', newline='\n') as stream:
            for record in records:
                stream.write(json.dumps(record, ensure_ascii=False) + '\n')
        manifest.update(messages_path=(output/'messages.jsonl').relative_to(project).as_posix(),
                        messages_sha256=publisher.sha(data))
        publisher.write(stage/'manifest.json', manifest)
        stage.rename(output)
    publisher.validate_export(project, manifest_path)
    return manifest_path


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('plan', type=Path)
    print(build(parser.parse_args().plan))
