"""Metadata-only MCP discovery over the existing publication registries."""
from collections import defaultdict
import json
from pathlib import Path

from worldview_create import background_evidence, background_judge, background_publication as background
from . import judged_datasets_v2 as judge
from . import worldview_store as worldviews

INSTRUMENTS = {'btc': 'BTCUSD', 'gold': 'GC1!', 'mx': 'MX1!',
               'nq': 'NQ1!', 'oil': 'BRN1!', 'si': 'USDRUB'}
TOOLS = ('background', 'judge', 'worldview')


def _json(path):
    return json.loads(path.read_bytes())


def _background_versions(project, asset, channels):
    index, _ = background.read_index(project)
    gold_scope = background.SCOPE
    legacy = index['v1']
    base = {
        'version': 'v1', 'snapshot_id': legacy['active_revision'], 'status': 'available',
        'created_at_utc': None, 'published_at_utc': None,
        'pipeline': {'method': legacy['method'], 'rule_version': legacy['rule_version']},
    }
    saved = []
    gold_channel = channels.get(gold_scope[1]) == gold_scope[2]
    if gold_channel and asset in (None, 'gold'):
        v2 = _json(project / background_judge.MANIFEST)
        v3 = _json(project / background_evidence.MANIFEST)
        ref = v3['dataset_manifest']
        manifest = json.loads(background.checked_bytes(project, ref, 'v3 manifest'))
        folder = Path(ref['path']).parent
        def legacy_metadata(name):
            return json.loads(background.checked_bytes(project, {
                'path': (folder / name).as_posix(), 'sha256': manifest['files'][name],
            }, f'v3 {name}'))
        summary, coverage = legacy_metadata('summary.json'), legacy_metadata('coverage.json')
        overlay = json.loads(background.checked_bytes(project, v3['message_filter_snapshot'], 'v3 filter'))
        saved.extend([
            {'version': 'v2', 'snapshot_id': index['v2']['active_revision'], 'status': 'partial',
             'created_at_utc': v2.get('created_at_utc'), 'published_at_utc': v2.get('published_at_utc'),
             'coverage': {'start_utc': v2['start_utc'], 'end_exclusive_utc': v2['end_exclusive_utc']},
             'pipeline': {'method': index['v2']['method'], 'prompt_version': v2['judge_protocol'],
                          'bundle_version': v2['judge_bundle']}},
            {'version': 'v3', 'snapshot_id': v3['revision'], 'status': 'complete',
             'created_at_utc': summary.get('created_at_utc'), 'published_at_utc': v3.get('published_at_utc'),
             'coverage': {'start_utc': coverage['processed_start_inclusive_utc'],
                          'end_inclusive_utc': coverage['processed_through_inclusive_utc']},
             'pipeline': {'method': v3['method'], 'prompt_version': summary['prompt'],
                          'runner_version': summary['pipeline'], 'candidate_filter': summary['filter'],
                          'digest_policy': overlay['policy']['digest_version'], 'backend': summary['backend'],
                          'model': summary['model'], 'reasoning': summary['reasoning_effort']},
             'counts': {'candidates': summary['sources'], 'selected': overlay['policy']['counts']['keep']}},
        ])
        if 'v4' in index:
            entry = index['v4']
            descriptor, summary = background.read_metadata(entry['snapshot'], project=project)
            if descriptor['revision'] != entry['active_revision']:
                raise ValueError('Gold Background registry revision mismatch')
            saved.append({
                'version': 'v4', 'snapshot_id': descriptor['revision'], 'status': descriptor['status'],
                'created_at_utc': summary.get('created_at_utc'), 'published_at_utc': descriptor['published_at_utc'],
                'coverage': descriptor['scope'],
                'pipeline': {'method': 'cached_llm_evidence_selection', 'prompt_version': summary['prompt'],
                             'runner_version': descriptor['pipeline_version'], 'candidate_filter': summary['candidate_preparation'],
                             'digest_policy': descriptor['message_filter']['digest_version'],
                             'backend': summary['backend'], 'model': summary['model'], 'reasoning': summary['reasoning']},
                'counts': {'candidates': summary['candidate_count'], 'selected': summary['counts'].get('include', 0)},
            })
    output = []
    for key, instrument in INSTRUMENTS.items():
        if asset is not None and key != asset:
            continue
        for channel, channel_id in sorted(channels.items()):
            scope = (instrument, channel, channel_id)
            default = background.default_version(index, scope)
            versions = [base, *saved] if scope == gold_scope else [base]
            if scope in background.ASSET_SCOPES and background.publication_entry(index, scope):
                entry = background.publication_entry(index, scope)
                descriptor, summary = background.read_metadata(entry['snapshot'], project=project)
                if ((descriptor['instrument'], descriptor['channel'], descriptor['channel_id']) != scope
                        or descriptor['revision'] != entry['active_revision']):
                    raise ValueError('Background registry binding mismatch')
                versions = [base, {
                    'version': 'v4', 'snapshot_id': descriptor['revision'], 'status': descriptor['status'],
                    'created_at_utc': summary.get('created_at_utc'),
                    'published_at_utc': descriptor['published_at_utc'],
                    'coverage': {**descriptor['scope'],
                        'observed_through_exclusive_utc': descriptor.get('observed_through_exclusive_utc'),
                        'note': descriptor.get('coverage_note')},
                    'pipeline': {'method': 'cached_llm_evidence_selection', 'prompt_version': summary['prompt'],
                        'asset_profile_version': summary.get('asset_profile_version'),
                        'runner_version': descriptor['pipeline_version'],
                        'candidate_filter': summary['candidate_preparation'],
                        'digest_policy': descriptor['message_filter']['digest_version'],
                        'backend': summary['backend'], 'model': summary['model'], 'reasoning': summary['reasoning']},
                    'counts': {'candidates': summary['candidate_count'], 'selected': summary['counts'].get('include', 0)},
                }]
            output.append({'asset': key, 'instrument': instrument, 'channel': channel,
                'default_version': default, 'versions': [
                    {**row, 'is_default': row['version'] == default,
                     'read_args': {'instrument': instrument, 'channel': channel, 'version': row['version']}}
                    for row in versions]})
    for instrument, scopes in background.MULTISOURCE_SCOPES.items():
        sources = [r for r in output if r['instrument'] == instrument and r['default_version'] == 'v4']
        if len(sources) != len(scopes):
            continue
        versions = [next(v for v in r['versions'] if v['version']=='v4') for r in sources]
        if len({v['snapshot_id'] for v in versions}) != 1:
            raise ValueError(f'{instrument} source revisions differ')
        merged = {**versions[0], 'counts':{
            key:sum(v['counts'][key] for v in versions) for key in ('candidates','selected')},
            'coverage':{'by_source':{r['channel']:v['coverage'] for r,v in zip(sources,versions)}},
            'read_args':{'instrument':instrument,'channel':'all','version':'v4'}}
        output.append({'asset':sources[0]['asset'],'instrument':instrument,'channel':'all',
                       'default_version':'v4','versions':[merged]})
    return {'read_tool': 'get_asset_background', 'requires': ['start', 'end', 'as_of'], 'assets': output}


def _judge_versions(project, asset):
    registry = judge.registry(_json(project / judge.PUBLICATION), project)
    assets = registry.get('datasets', {}).keys() | registry.get('default_configurations', {}).keys()
    output = []
    for key in sorted(assets):
        if asset is not None and key != asset:
            continue
        default, error = judge.resolve(registry, key, None, None)
        versions = []
        for ident, entry in sorted(registry.get('datasets', {}).get(key, {}).items()):
            manifest = judge.manifest(project, entry)
            judge.validate_entry(registry, key, ident, entry, manifest)
            config = entry['configuration_version']
            versions.append({'version': config, 'snapshot_id': ident, 'status': 'published',
                'is_default': bool(default and ident == default[0]),
                'created_at_utc': manifest.get('created_at_utc'), 'published_at_utc': manifest.get('published_at_utc'),
                'registered_at_utc': entry.get('registered_at_utc'),
                'coverage': {k: manifest.get(k) for k in
                             ('publication_start_utc', 'publication_end_inclusive_utc', 'publication_end_exclusive_utc')},
                'pipeline': {k: manifest.get(k) for k in
                             ('judge_version', 'worldview_construction_version', 'backend', 'model', 'reasoning')},
                'counts': {'sources': manifest.get('total_sources'), 'statuses': manifest.get('status_counts')},
                'read_args': {'asset': key, 'dataset_id': ident}})
        output.append({'asset': key, 'default_configuration_version': registry.get('default_configurations', {}).get(key),
                       'default_snapshot_id': default[0] if default else None, 'default_status': error or 'ok',
                       'versions': versions})
    return {'read_tool': 'get_judged_messages', 'detail_tool': 'list_judge_datasets', 'assets': output}


def _worldview_versions(project, asset):
    grouped = defaultdict(lambda: defaultdict(list))
    for row in worldviews.list_worldviews(asset, project=project):
        version = worldviews.construction_version_of(row, project=project)
        grouped[row['asset']][version].append(row)
    output = []
    for key, versions in sorted(grouped.items()):
        default = worldviews.resolve_default_construction_version(key, project=project)
        entries = []
        for version, rows in sorted(versions.items()):
            pipelines = []
            for row in rows:
                construction = row.get('construction') or {}
                pipeline = {name: construction.get(name) for name in ('backend', 'model', 'reasoning', 'method')}
                if isinstance(pipeline['reasoning'], dict):
                    pipeline['reasoning'] = {name: pipeline['reasoning'][name]
                                             for name in ('enabled', 'effort') if name in pipeline['reasoning']}
                if pipeline not in pipelines:
                    pipelines.append(pipeline)
            entries.append({
                'version': version, 'is_default': version == default, 'snapshot_count': len(rows),
                'snapshots': [{'snapshot_id': row['worldview_id'], 'status': row.get('status'),
                    'created_at_utc': row.get('created_at_utc'), 'published_at_utc': row.get('published_at_utc'),
                    'available_at_utc': row.get('available_at_utc'),
                    'evidence_cutoff_exclusive_utc': row['evidence_end_exclusive_utc']}
                    for row in sorted(rows, key=lambda row: (row['evidence_end_exclusive_utc'], row['worldview_id']))],
                'pipelines': pipelines, 'read_args': {'asset': key, 'construction_version': version},
            })
        output.append({'asset': key, 'default_construction_version': default,
                       'default_snapshot_rule': 'latest eligible evidence cutoff within the construction version',
                       'versions': entries})
    return {'read_tool': 'get_worldview', 'detail_tool': 'list_worldviews',
            'requires': ['as_of'], 'assets': output}


def list_versions(asset=None, tool='all', *, project, channels):
    if tool not in ('all', *TOOLS):
        raise ValueError('Unknown worldview toolkit component')
    if asset is not None:
        asset = worldviews.label(asset.strip().lower())
    project = Path(project).resolve()
    result = {'asset': asset, 'timezone': 'UTC', 'tools': {}}
    if tool in ('all', 'background'):
        result['tools']['background'] = _background_versions(project, asset, channels)
    if tool in ('all', 'judge'):
        result['tools']['judge'] = _judge_versions(project, asset)
    if tool in ('all', 'worldview'):
        result['tools']['worldview'] = _worldview_versions(project, asset)
    return result
