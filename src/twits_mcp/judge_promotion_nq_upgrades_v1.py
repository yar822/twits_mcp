"""Publish the NQ v1.1 dataset with its audited v1.2 Medium-to-High upgrades."""

import argparse
from collections import Counter
from copy import deepcopy
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from worldview_judge.job import frozen_protocol
from worldview_judge import light_contract_v291

from . import judge_promotion as publisher
from .judge_promotion_nq_v1 import DATASET as PARENT, inventory
from .judged_messages import PROJECT, PUBLICATION, instant, local


DATASET = 'nq_judge_v11_with_v12_high_upgrades_20261209_mcp_v1'
CONFIGURATION = 'nq-judge-v11-with-v12-high-upgrades-glm53-low'
REVIEW_FILES = ('protocol.json', 'summary.json', 'FINAL_AUDIT.json',
                'judgments.jsonl', 'judgment_provenance.jsonl', 'pending.jsonl')


def derive(project, evidence, stamp):
    parent_path = local(project, evidence['parent_manifest'])
    if publisher.sha(parent_path) != evidence['parent_manifest_sha256']:
        raise ValueError('NQ base manifest changed')
    parent = publisher.validate_export(project, parent_path)
    if parent['dataset_id'] != PARENT or parent['asset'] != 'ndx':
        raise ValueError('Unexpected NQ base dataset')
    base = inventory(local(project, parent['messages_path']))
    run = local(project, evidence['run'])
    if {name: publisher.sha(run / name) for name in REVIEW_FILES} != evidence['review_files']:
        raise ValueError('NQ review evidence changed')
    protocol = frozen_protocol(run)
    summary = publisher.read(run / 'summary.json')
    audit = publisher.read(run / 'FINAL_AUDIT.json')
    if (protocol['asset'] != 'ndx' or protocol['workflow_version'] != 'light-worldview-judge-nq-v1.2'
            or protocol['validator_version'] != light_contract_v291.VERSION
            or summary['status'] != 'completed' or audit['status'] != 'passed'
            or not all(audit['checks'].values())):
        raise ValueError('NQ review is not the completed audited v1.2 run')
    settings = protocol['effective_settings']
    if any(settings[key] != parent[key] for key in ('model', 'backend', 'reasoning')):
        raise ValueError('Unexpected review model settings')
    sources = inventory(run / 'inputs/sources.jsonl')
    judgments = inventory(run / 'judgments.jsonl')
    provenance = inventory(run / 'judgment_provenance.jsonl')
    pending = inventory(run / 'pending.jsonl')
    medium_ids = {sid for sid, row in base.items() if row['status'] == 'judged' and row['strength'] == 'medium'}
    if (sources.keys() != medium_ids or judgments.keys() != provenance.keys()
            or judgments.keys() & pending.keys() or judgments.keys() | pending.keys() != medium_ids
            or (len(sources), len(judgments), len(pending)) !=
            (protocol['total_sources'], summary['accepted'], summary['pending'])):
        raise ValueError('NQ review does not account for the original Medium cohort')
    upgrades = {sid: row for sid, row in judgments.items() if row['strength'] == 'high'}
    if len(upgrades) != summary['strengths']['high'] or len(upgrades) != 397:
        raise ValueError('Unexpected NQ upgrade count')
    with sqlite3.connect((run / 'checkpoint.sqlite3').as_uri() + '?mode=ro', uri=True) as db:
        accepted = dict(db.execute("SELECT id, judgment FROM sources WHERE status='accepted'"))
        stored_provenance = dict(db.execute("SELECT id, provenance FROM sources WHERE status='accepted'"))
    if accepted.keys() != judgments.keys() or any(
        json.loads(accepted[sid]) != judgments[sid] or
        dict(source_id=sid, **json.loads(stored_provenance[sid])) != provenance[sid] for sid in judgments
    ):
        raise ValueError('NQ review exports differ from checkpoint')

    segments = deepcopy(parent['segments'])
    by_segment = {segment['segment_id']: segment for segment in segments}
    for sid, judgment in upgrades.items():
        original = base[sid]
        source = sources[sid]
        metadata = source['metadata']
        if (judgment['text'] != original['text'] or source['text'] != original['text']
                or metadata['publication_time'] != original['publication_time']
                or metadata['worldview_id'] != original['worldview_id']
                or metadata['worldview_sha256'] != original['worldview_sha256']):
            raise ValueError(f'NQ upgraded source changed: {sid}')
        week = protocol['weekly_context']['weeks'][metadata['judge_week']]
        valid, errors, extras = light_contract_v291.partition(
            {'results': [judgment]}, [dict(source_id=str(sid), text=source['text'])], week['topics'])
        if errors or extras or len(valid) != 1 or valid[0]['judgment'] != judgment:
            raise ValueError(f'NQ upgrade failed its dated contract: {sid}')
        available = provenance[sid]['available_at_utc']
        if not available or not instant(original['publication_time']) <= instant(available) <= instant(stamp):
            raise ValueError(f'Invalid NQ review availability: {sid}')
        original.update(judgment, judge_version=protocol['workflow_version'],
                        classification_available_at_utc=available, validation_available_at_utc=available,
                        record_available_at_utc=available)
        segment = by_segment[original['segment_id']]
        segment['judgments_available_at_utc'] = max(segment['judgments_available_at_utc'], available, key=instant)

    rows = [dict(row, dataset_id=DATASET, configuration_version=CONFIGURATION) for row in base.values()]
    config = dict(parent['configuration'], judge_version=protocol['workflow_version'],
                  inherited_judge_versions=[parent['judge_version']])
    manifest = deepcopy(parent)
    del manifest['nq_publication']
    manifest.update(config, snapshot_id=DATASET, dataset_id=DATASET, configuration_version=CONFIGURATION,
                    configuration=config, published_at_utc=stamp, parent_snapshot_id=PARENT,
                    segments=segments, nq_high_upgrade_publication=evidence,
                    strength_counts=dict(Counter(row['strength'] for row in rows if row['strength'] is not None)),
                    kind_counts=dict(Counter(row['kind'] for row in rows if row['kind'] is not None)),
                    new_model_calls=0)
    return manifest, rows


def validate_source_export(project, manifest, rows):
    expected, expected_rows = derive(project, manifest['nq_high_upgrade_publication'], manifest['published_at_utc'])
    expected.update(messages_path=manifest['messages_path'], messages_sha256=manifest['messages_sha256'])
    if manifest != expected or rows != expected_rows:
        raise ValueError('NQ upgrade snapshot differs from its audited inputs')


def build(run, project=PROJECT):
    run, project = Path(run).resolve(), Path(project).resolve()
    entry = publisher.read(project / PUBLICATION)['datasets']['ndx'][PARENT]
    evidence = dict(parent_manifest=entry['manifest_path'], parent_manifest_sha256=entry['manifest_sha256'],
                    run=run.relative_to(project).as_posix(),
                    review_files={name: publisher.sha(run / name) for name in REVIEW_FILES})
    output = project / 'worldview_output' / DATASET
    path = output / 'manifest.json'
    if path.exists():
        if publisher.validate_export(project, path).get('nq_high_upgrade_publication') != evidence:
            raise ValueError('Existing NQ upgrade dataset has different evidence')
        return path
    manifest, rows = derive(project, evidence, publisher.now())
    with TemporaryDirectory(dir=output.parent, prefix='nq-upgrades-') as temporary:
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
    return path


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run', type=Path)
    print(build(parser.parse_args().run))
