"""Publish the audited BTC Judge run using the existing MCP v2 wire contract."""
import argparse
from collections import Counter
from datetime import timedelta
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from . import judge_promotion as publisher
from .judged_messages import PROJECT, PUBLICATION, instant, local
from .judged_datasets_v2 import registry, manifest as published_manifest

CONFIGURATION = 'btc-judge-v1-worldv71-glm53-low'
WARMUP_MODE = 'btc_exact_scope_retrospective'


def rows(path):
    return [json.loads(line) for line in Path(path).read_bytes().splitlines() if line.strip()]


def audited_source(project, evidence):
    from worldview_judge.job import frozen_protocol
    from worldview_judge.sonnet_backup_v1 import audited
    from worldview_judge.btc_warmup_v1 import validate

    run = local(project, evidence['run'])
    if publisher.sha(run/'protocol.json') != evidence['protocol_sha256']:
        raise ValueError('BTC publication protocol hash differs')
    protocol = frozen_protocol(run)
    if protocol['asset'] != 'btc' or protocol['sonnet_backup'] is not None:
        raise ValueError('BTC publication requires the single-backend audited run')
    validate(protocol['retrospective_authorization'], 'btc', protocol['start_utc'],
             protocol['end_exclusive_utc'], protocol['worldview_sha256'], protocol['cutoff_exclusive_utc'])
    summary, inputs, checkpoint = audited(run, protocol)
    pool = publisher.read(run/'processed_pool/SUMMARY.json')
    if (pool['status'] != 'completed' or pool['error'] or summary['untouched']
            or pool['primary_protocol_sha256'] != evidence['protocol_sha256']
            or pool['backup_protocol_sha256'] is not None
            or publisher.sha(run/'FINAL_AUDIT.json') != evidence['audit_sha256']
            or publisher.sha(run/'processed_pool/SUMMARY.json') != evidence['pool_sha256']):
        raise ValueError('BTC publication requires the completed bound pool')
    for name, digest in pool['files'].items():
        if publisher.sha(run/'processed_pool'/name) != digest:
            raise ValueError('BTC publication pool file changed')
    judgments = {r['source_id']: r for r in rows(run/'processed_pool/judgments.jsonl')}
    accepted = {r['id']: json.loads(r['judgment']) for r in checkpoint if r['status'] == 'accepted'}
    pending = rows(run/'processed_pool/pending.jsonl')
    if (judgments != accepted or pool['accepted'] != len(judgments)
            or {r['source_id'] for r in pending} != {r['id'] for r in checkpoint if r['status'] != 'accepted'}
            or len(judgments) + len(pending) != len(inputs)):
        raise ValueError('BTC pool differs from its original checkpoint')
    origin = {r['source_id']: r for r in rows(run/'processed_pool/judgment_provenance.jsonl')}
    config = protocol['effective_settings']
    binding = {k: config[k] for k in ('backend', 'model', 'reasoning')}
    if origin.keys() != judgments.keys() or any(
        any(record[k] != value for k, value in binding.items()) for record in origin.values()
    ):
        raise ValueError('BTC model provenance differs from the frozen binding')
    return protocol, inputs, {r['id']: r for r in checkpoint}, judgments


def derive(project, dataset_id, evidence, stamp, anchor_dataset_id=None):
    protocol, inputs, checkpoint, judgments = audited_source(project, evidence)
    resolved = publisher.read(local(project, evidence['run'])/'settings/resolved_settings.json')
    resource = resolved['asset_settings']['unattended_bindings']['worldview']
    world = publisher.read(local(project, evidence['run'])/resolved['resources'][resource]['run_path'])
    config = dict(judge_version=protocol['workflow_version'],
                  worldview_construction_version=world['prompt_version'],
                  backend=protocol['effective_settings']['backend'], model=protocol['effective_settings']['model'],
                  reasoning=protocol['effective_settings']['reasoning'], output_contract=protocol['validator_version'])
    cutoff = protocol['cutoff_exclusive_utc']
    available = publisher.read(local(project, evidence['run'])/'FINAL_AUDIT.json')['at_utc']
    identity = dict(worldview_id=f"btc/{world['version']}_cutoff_{cutoff[:10]}_{protocol['worldview_sha256'][:12]}",
                    worldview_version=world['version'], worldview_sha256=protocol['worldview_sha256'],
                    worldview_cutoff_exclusive_utc=cutoff, worldview_available_at_utc=world['available_at_utc'])
    main = dict(segment_id='cutoff_'+cutoff[:10].replace('-', ''), publication_start_utc=cutoff,
                publication_end_exclusive_utc=protocol['end_exclusive_utc'],
                judgments_available_at_utc=available, **identity)
    warmup = None
    if anchor_dataset_id:
        reg = registry(publisher.read(project/PUBLICATION), project)
        entry = reg['datasets'].get('btc', {}).get(anchor_dataset_id)
        if not entry or entry['configuration_version'] != CONFIGURATION:
            raise ValueError('BTC warmup requires the registered main-segment anchor')
        anchor = published_manifest(project, entry)
        if (anchor['configuration'] != config or anchor.get('warmup_segments')
                or anchor['btc_publication']['source'] != evidence
                or anchor['segments'][0]['worldview_sha256'] != protocol['worldview_sha256']):
            raise ValueError('BTC warmup anchor differs from the exact source run')
        warmup = dict(main, segment_id='authorized_btc_warmup',
                      publication_start_utc=protocol['start_utc'], publication_end_exclusive_utc=cutoff,
                      application='retrospective_legacy_warmup', warmup_source_mode=WARMUP_MODE,
                      configuration_version=CONFIGURATION, configuration=config,
                      **{k: config[k] for k in ('judge_version', 'backend', 'model', 'reasoning')},
                      parent_dataset_id=anchor_dataset_id, parent_manifest_sha256=entry['manifest_sha256'],
                      retrospective_authorization=protocol['retrospective_authorization'])
    exported = []
    excluded = Counter()
    for source in inputs:
        sid = source['source_id']
        at = source['metadata']['publication_time']
        before_cutoff = instant(at) < instant(cutoff)
        if before_cutoff and not warmup:
            continue
        segment = warmup if before_cutoff else main
        row = checkpoint[sid]
        if sid in judgments:
            judgment = judgments[sid]
            if judgment['text'] != source['text']:
                raise ValueError('BTC source text differs from the accepted judgment')
            if judgment['kind'] == 'excluded':
                excluded[segment['segment_id']] += 1
                continue
            result = dict(judgment, status='judged', technical_error=None,
                          classification_available_at_utc=available, validation_available_at_utc=available)
        else:
            if row['status'] not in ('held', 'exhausted'):
                raise ValueError('BTC publication includes unfinished work')
            result = dict(source_id=sid, text=source['text'], topics=[], reason=None, direction=None,
                          kind=None, strength=None, status='held', technical_error=None,
                          hold_scope='output_validation_exhausted' if row['status'] == 'exhausted' else row['scope'],
                          held_reason=row['error'], classification_available_at_utc=None, validation_available_at_utc=None)
        result.update(publication_time=at, record_available_at_utc=available, channel='marketfeed',
                      segment_id=segment['segment_id'], dataset_id=dataset_id, configuration_version=CONFIGURATION,
                      judge_version=config['judge_version'], **identity,
                      **{k: config[k] for k in ('backend', 'model', 'reasoning')})
        exported.append(result)
    exported.sort(key=lambda r: (instant(r['publication_time']), r['source_id']))
    for segment in [main] + ([warmup] if warmup else []):
        selected = [r for r in exported if r['segment_id'] == segment['segment_id']]
        segment.update(total_sources=len(selected), status_counts=dict(Counter(r['status'] for r in selected)),
                       excluded_digest_count=excluded[segment['segment_id']])
    manifest = dict(version='light-judge-mcp-snapshot-v2', snapshot_id=dataset_id, dataset_id=dataset_id,
                    configuration_version=CONFIGURATION, configuration=config, **config,
                    asset='btc', instrument='BTCUSD', source='marketfeed', published_at_utc=stamp,
                    publication_start_utc=protocol['start_utc'] if warmup else cutoff,
                    publication_end_inclusive_utc=(instant(protocol['end_exclusive_utc'])-timedelta(microseconds=1)).isoformat(),
                    output_fields=publisher.FIELDS, total_sources=len(exported),
                    status_counts=dict(Counter(r['status'] for r in exported)),
                    strength_counts=dict(Counter(r['strength'] for r in exported if r['strength'] is not None)),
                    kind_counts=dict(Counter(r['kind'] for r in exported if r['kind'] is not None)),
                    excluded_digest_count=sum(excluded.values()), segments=[main],
                    application='retrospective_dated_worldview_segments',
                    btc_publication=dict(version='btc-judge-publication-v1', source=dict(evidence),
                                         anchor_dataset_id=anchor_dataset_id),
                    new_model_calls=0)
    if warmup:
        manifest.update(warmup_segments=[warmup], warmup_sources=warmup['total_sources'],
                        warmup_start_utc=protocol['start_utc'], warmup_end_exclusive_utc=cutoff,
                        application='retrospective_dated_worldview_segments_with_authorized_lookahead_warmup')
    return manifest, exported


def validate_source_export(project, manifest, exported):
    evidence = manifest['btc_publication']
    expected, expected_rows = derive(project, manifest['dataset_id'], evidence['source'],
                                     manifest['published_at_utc'], evidence['anchor_dataset_id'])
    for key in ('messages_path', 'messages_sha256'):
        expected[key] = manifest[key]
    if manifest != expected or exported != expected_rows:
        raise ValueError('BTC MCP export differs from the audited source run')


def build(run, dataset_id, anchor_dataset_id=None, project=PROJECT):
    project, run = Path(project).resolve(), Path(run).resolve()
    evidence = dict(run=run.relative_to(project).as_posix(), protocol_sha256=publisher.sha(run/'protocol.json'),
                    audit_sha256=publisher.sha(run/'FINAL_AUDIT.json'), pool_sha256=publisher.sha(run/'processed_pool/SUMMARY.json'))
    manifest, exported = derive(project, dataset_id, evidence, publisher.now(), anchor_dataset_id)
    if not re.fullmatch(r'[A-Za-z0-9_-]+', dataset_id):
        raise ValueError('Unsafe BTC MCP dataset ID')
    output = project/'worldview_output'/dataset_id
    if output.exists():
        raise FileExistsError('Immutable BTC MCP publication already exists')
    with TemporaryDirectory(dir=output.parent, prefix='btc-publication-') as temporary:
        stage = Path(temporary)/'snapshot'
        stage.mkdir()
        data = stage/'messages.jsonl'
        data.write_text(''.join(json.dumps(r, ensure_ascii=False)+'\n' for r in exported), encoding='utf-8')
        manifest.update(messages_path=(output/'messages.jsonl').relative_to(project).as_posix(), messages_sha256=publisher.sha(data))
        publisher.write(stage/'manifest.json', manifest)
        publisher.write(stage/'publication_audit.json', dict(source=evidence,
                        warmup_wire_marker_note='Existing retrospective_legacy_warmup wire marker; new BTC exact-scope source evidence retained',
                        exhausted_public_status='held; original exhausted processing status preserved in the source checkpoint',
                        new_model_calls=0))
        publisher.write(stage/'artifact_hashes.json', {name: publisher.sha(stage/name) for name in ('manifest.json','messages.jsonl','publication_audit.json')})
        stage.rename(output)
    publisher.validate_export(project, output/'manifest.json')
    return output/'manifest.json'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', required=True, type=Path)
    parser.add_argument('--dataset-id', required=True)
    parser.add_argument('--anchor-dataset-id')
    print(json.dumps(dict(manifest=str(build(**vars(parser.parse_args()))))))


if __name__ == '__main__':
    main()
