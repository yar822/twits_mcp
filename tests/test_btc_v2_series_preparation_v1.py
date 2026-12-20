import json
from copy import deepcopy

import pytest

from worldview_judge.btc_v2_series_preparation_v1 import instant, reference, segments


def test_dated_segments_are_contiguous_and_switch_at_utc_cutoff():
    preferences = {cutoff: dict(worldview_id=cutoff, worldview_sha256='pinned') for cutoff in (
        '2024-07-01T00:00:00Z', '2024-03-01T00:00:00Z', '2024-11-01T00:00:00Z')}
    result = segments(preferences, '2025-01-01T00:00:00Z')
    assert result[0]['start'] == '2024-03-01T00:00:00Z'
    assert all(a['end'] == b['start'] for a, b in zip(result, result[1:]))
    at = instant('2024-07-01T00:00:00Z')
    matching = [r for r in result if instant(r['start']) <= at < instant(r['end'])]
    assert len(matching) == 1 and matching[0]['cutoff'] == '2024-07-01'


def test_no_future_or_empty_tail_segment():
    with pytest.raises(ValueError, match='Archive'):
        segments({'2026-10-20T00:00:00Z': {}}, '2026-10-20T00:00:00Z')


def test_compact_reference_preserves_conditional_impacts_and_removes_ids():
    topic = dict(id='internal', name='Access', scope='BTC', mechanism='Conditional access effect',
        positive_change=dict(scenario='Access broadens', effect='Demand can rise', basis='inferred'),
        negative_change=dict(scenario='Access narrows', effect='Demand can fall', basis='supported'),
        observed_strength=[dict(event='Decision', reported_response='BTC rose', limits='Shared attribution', evidence_ids=[42])],
        keyword_rules=[[['bitcoin']]], evidence_ids=[42])
    world = dict(result=dict(summary='Summary', topics=[topic], coverage_gaps=['Gap']))
    result = reference(world)
    assert result['topics'][0]['positive_change'] == topic['positive_change']
    assert result['topics'][0]['negative_change'] == topic['negative_change']
    assert result['topics'][0]['observed_strength'][0]['limits'] == 'Shared attribution'
    assert 'keyword_rules' not in json.dumps(result) and 'evidence_ids' not in json.dumps(result)
    assert world['result']['topics'][0]['evidence_ids'] == [42]


@pytest.mark.parametrize('prepare_fails', [False, True])
def test_temporary_binding_restores_resources_pruned_by_promotion(tmp_path, monkeypatch, prepare_fails):
    from worldview_judge import btc_v2_series_preparation_v1 as module
    world = dict(version='v2', cutoff_exclusive_utc='2024-07-01T00:00:00Z',
        available_at_utc='2026-12-06T00:00:00Z', result=dict(summary='BTC', topics=[], coverage_gaps=[]))
    (tmp_path/'world.json').write_text(json.dumps(world))
    (tmp_path/'prompt.txt').write_text('Judge instructions')
    (tmp_path/'bundle.json').write_text(json.dumps(dict(pending_worldview={}, prepared_pair={})))
    baseline = dict(asset_settings=dict(judge_prompt_resource='prompt', judge_bundle_resource='bundle',
        unattended_bindings=dict(worldview='world', reference='ref', prefix='prefix')),
        resources=['prompt', 'bundle', 'world', 'ref', 'prefix'], contracts=[dict(resource='bundle')])
    active = dict(instruments=dict(btc=dict(workflows=dict(worldview_judging=deepcopy(baseline)))),
        resources={k:dict(path=v) for k,v in dict(prompt='prompt.txt', bundle='bundle.json',
            world='world.json', ref='old.json', prefix='old.txt').items()})
    original_resources = deepcopy(active['resources'])

    def promote(candidate, **kwargs):
        names = candidate['instruments']['btc']['workflows']['worldview_judging']['resources']
        assert all(k in candidate['resources'] for k in names)
        active.clear()
        active.update(deepcopy(candidate))
        active['resources'] = {k:v for k,v in active['resources'].items() if k in names}

    def child(*args, **kwargs):
        if prepare_fails:
            raise RuntimeError('Offline child failed')

    monkeypatch.setattr(module, 'PROJECT', tmp_path)
    monkeypatch.setattr(module.settings, 'load_active', lambda: deepcopy(active))
    monkeypatch.setattr(module.settings, 'configuration_digest', lambda value: 'identity')
    monkeypatch.setattr(module.settings, 'promote', promote)
    monkeypatch.setattr(module.subprocess, 'run', child)
    folder = tmp_path/'binding'
    folder.mkdir()
    args = (folder, dict(cutoff='2024-07-01', start='2024-07-01T00:00:00Z', end='2024-11-01T00:00:00Z'),
            tmp_path/'world.json', world, baseline)
    if prepare_fails:
        with pytest.raises(RuntimeError, match='Offline child failed'):
            module.prepare_binding(*args)
    else:
        module.prepare_binding(*args)
    assert active['instruments']['btc']['workflows']['worldview_judging'] == baseline
    assert active['resources'] == original_resources


def test_source_refresh_recovery_preserves_failed_snapshot(tmp_path):
    from worldview_judge.btc_v2_series_preparation_v1 import archive_incomplete_download_preparation
    run = tmp_path/'run'
    run.mkdir()
    (run/'preparation_failure.json').write_text(json.dumps(dict(message='Source download incomplete')))
    (run/'frozen_input.txt').write_text('Saved originals')
    archive_incomplete_download_preparation(tmp_path)
    assert not run.exists()
    assert (tmp_path/'failed_preparations/attempt_1/frozen_input.txt').read_text() == 'Saved originals'
    assert json.loads((tmp_path/'failed_preparations/attempt_1/recovery_receipt.json').read_text())['new_model_calls'] == 0


def test_source_refresh_recovery_refuses_a_started_checkpoint(tmp_path):
    from worldview_judge.btc_v2_series_preparation_v1 import archive_incomplete_download_preparation
    run = tmp_path/'run'
    run.mkdir()
    (run/'preparation_failure.json').write_text(json.dumps(dict(message='Source download incomplete')))
    (run/'checkpoint.sqlite3').touch()
    with pytest.raises(ValueError, match='preserved'):
        archive_incomplete_download_preparation(tmp_path)
    assert run.exists()
