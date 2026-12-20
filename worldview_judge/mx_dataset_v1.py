"""Export a completed MX Judge pool with separate temporal provenance."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from .job import frozen_protocol
from .sonnet_backup_v1 import audited
from .weekly_context_v1 import instant

VERSION = 'mx-judge-dataset-v1'


def read(path):
    return json.loads(Path(path).read_bytes())


def rows(path):
    return [json.loads(line) for line in Path(path).read_bytes().splitlines() if line.strip()]


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def build(run, output):
    run, output = Path(run).resolve(), Path(output).resolve()
    protocol = frozen_protocol(run)
    if protocol['asset'] != 'mx' or protocol['sonnet_backup'] is not None:
        raise ValueError('This export requires the MX single-backend pool')
    primary, inputs, checkpoint = audited(run, protocol)
    pool = run / 'processed_pool'
    summary = read(pool / 'SUMMARY.json')
    if (summary['status'] != 'completed' or summary['error']
            or summary['primary_protocol_sha256'] != sha(run / 'protocol.json')
            or summary['backup_protocol_sha256'] is not None):
        raise ValueError('MX pool must have completed its audited workflow')
    for name, digest in summary['files'].items():
        if sha(pool / name) != digest:
            raise ValueError('MX pool export hash mismatch')
    judgments = {r['source_id']: r for r in rows(pool / 'judgments.jsonl')}
    pending = rows(pool / 'pending.jsonl')
    origins = {r['source_id']: r for r in rows(pool / 'judgment_provenance.jsonl')}
    accepted = {r['id']: json.loads(r['judgment']) for r in checkpoint if r['status'] == 'accepted'}
    if (judgments != accepted or judgments.keys() != origins.keys()
            or len(judgments) + len(pending) != len(inputs)
            or {r['source_id'] for r in pending} != {r['id'] for r in checkpoint if r['status'] != 'accepted'}):
        raise ValueError('MX pool differs from its audited checkpoint')
    if not re.fullmatch(r'[A-Za-z0-9_-]+', output.name):
        raise ValueError('Unsafe MX dataset name')
    if output.exists():
        raise FileExistsError('MX dataset already exists; preserve its immutable export')
    metadata = []
    public = []
    excluded = []
    cutoff = protocol['cutoff_exclusive_utc']
    config = protocol['effective_settings']
    statuses = {row['id']: row['status'] for row in checkpoint}
    for original in inputs:
        sid = original['source_id']
        source = original['metadata']
        at = source['publication_time']
        warmup = instant(at) < instant(cutoff)
        record = dict(source_id=sid, source=source['source'], origin_source_id=source['origin_source_id'],
                      channel_id=source['channel_id'], publication_time=at, decision_week=source['judge_week'],
                      worldview_application='retrospective_warmup' if warmup else 'cutoff_compliant',
                      status='judged' if sid in judgments else statuses[sid],
                      **{k: config[k] for k in ('backend', 'model', 'reasoning')})
        if sid in judgments:
            judgment = judgments[sid]
            if judgment['text'] != original['text']:
                raise ValueError('MX original text differs from the accepted judgment')
            record['provenance'] = origins[sid]
            (excluded if judgment['kind'] == 'excluded' else public).append(judgment)
        metadata.append(record)
    data = {'judgments.jsonl': public, 'policy_exclusions.jsonl': excluded,
            'pending.jsonl': pending, 'provenance.jsonl': metadata}
    manifest = dict(version=VERSION, dataset_id=output.name, asset='mx', instrument='MX1!',
                    created_at_utc=datetime.now(timezone.utc).isoformat(),
                    judge_version=protocol['workflow_version'], harness_version=protocol['version'],
                    worldview_version=protocol['worldview_version'], worldview_sha256=protocol['worldview_sha256'],
                    worldview_cutoff_exclusive_utc=cutoff, worldview_available_at_utc=protocol['worldview_available_at_utc'],
                    normalizer_id=protocol['normalizer_id'], start_utc=protocol['start_utc'],
                    backend=config['backend'], model=config['model'], reasoning=config['reasoning'],
                    end_exclusive_utc=protocol['end_exclusive_utc'], requested=len(inputs), judged=len(public),
                    policy_exclusions=len(excluded), technical_pending=len(pending),
                    strengths=dict(Counter(r['strength'] or 'ungraded' for r in public)),
                    temporal_segments=dict(Counter(r['worldview_application'] for r in metadata)),
                    retrospective_authorization=protocol['retrospective_authorization'],
                    source_run=str(run), protocol_sha256=sha(run / 'protocol.json'),
                    primary_summary_sha256=sha(run / 'summary.json'),
                    new_model_calls=0,
                    published=False)
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent, prefix='mx-export-') as temporary:
        stage = Path(temporary) / 'dataset'
        stage.mkdir()
        for name, records in data.items():
            (stage / name).write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in records), encoding='utf-8')
        manifest['files'] = {name: sha(stage / name) for name in data}
        (stage / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        stage.rename(output)
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    print(json.dumps(build(**vars(parser.parse_args()))))


if __name__ == '__main__':
    main()
