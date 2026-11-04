"""Versioned reason-first output without quote extraction or metadata leakage."""
from concurrent.futures import ThreadPoolExecutor
import json

import pytest

from worldview_create.evidence_selection import (PROJECT, REASON_LAYOUT, decode_selection,
    partition_selection, prepare_selection, run_selection, verified)


def sources():
    return [{'source_id': 'm:1', 'text': 'Gold fell after the Fed raised rates.'},
            {'source_id': 'm:2', 'text': 'Gold rose 1%.'}]


def response():
    return {'results': [{'id': 1, 'reason': 'Reports Gold falling after a Fed rate increase.', 'decision': 'include'},
                        {'id': 2, 'reason': 'Reports only a price change without a catalyst.', 'decision': 'exclude'}]}


def test_reason_first_maps_ids_and_does_not_require_quotes():
    raw = response()
    saved = json.loads(json.dumps(raw))
    decoded = decode_selection(raw, sources(), output_layout=REASON_LAYOUT)
    assert decoded[0] == {'source_id': 'm:1', 'reason': raw['results'][0]['reason'], 'decision': 'include'}
    assert all('evidence_quote' not in r for r in decoded)
    assert raw == saved


@pytest.mark.parametrize('change', [
    lambda raw: raw['results'].pop(),
    lambda raw: raw['results'].append(raw['results'][0]),
    lambda raw: raw['results'][0].update(id=99),
    lambda raw: raw['results'][0].update(id=True),
    lambda raw: raw['results'][0].update(reason='  '),
    lambda raw: raw['results'][0].update(reason=None),
    lambda raw: raw['results'][0].pop('reason'),
    lambda raw: raw['results'][0].update(decision='maybe'),
    lambda raw: raw['results'][0].update(evidence_quote='obsolete field'),
])
def test_reason_schema_identity_and_nonempty_reason_validation(change):
    raw = response()
    change(raw)
    with pytest.raises(ValueError):
        decode_selection(raw, sources(), output_layout=REASON_LAYOUT)


def test_reason_bad_row_isolated_and_key_order_does_not_reject_valid_decision():
    raw = response()
    raw['results'][0] = {'decision': 'include', 'id': 1, 'reason': raw['results'][0]['reason']}
    raw['results'][1]['reason'] = ''
    valid, pending, anomalies = partition_selection(raw, sources(), output_layout=REASON_LAYOUT)
    assert len(valid) == 1 and valid[0]['source_id'] == 'm:1'
    assert pending[0]['source_id'] == 'm:2' and pending[0]['processing_status'] == 'source_schema_failure'
    assert not anomalies


def test_v6_1_changes_ending_only_and_requests_reason_before_decision():
    v6 = (PROJECT / 'config/worldview_construction/asset_evidence_select_v6_draft.txt').read_text(encoding='utf8')
    v61 = (PROJECT / 'config/worldview_construction/asset_evidence_select_v6_1_draft.txt').read_text(encoding='utf8')
    assert v61.startswith(v6.split('Before include, check for the asset')[0])
    assert 'evidence_quote' not in v61 and 'Copy ONE exact' not in v61
    example = json.loads(v61[v61.index('{"results":'):])
    assert list(example['results'][0]) == ['id', 'reason', 'decision']


def test_reason_pipeline_seed_cache_and_reports_preserve_reasons(tmp_path):
    from test_evidence_selection import prepared, config
    inputs = prepared(tmp_path)
    root = tmp_path / 'reason'
    policy = json.loads((PROJECT / 'config/worldview_construction/gold_evidence_asset_v1.json').read_text(encoding='utf8'))
    options = {'prompt_template': PROJECT / 'config/worldview_construction/asset_evidence_select_v6_1_draft.txt',
               'asset_settings': policy, 'output_layout': REASON_LAYOUT, 'batch_size': 1}
    manifest = prepare_selection(inputs, root, config(), **options)
    verified(root)
    assert manifest['scope']['output_layout'] == REASON_LAYOUT
    assert not manifest['scope']['output_recovery']['unique_whitespace_quote']
    calls = []

    def transport(job):
        payload = json.loads(job[0]['messages'][1]['content'])
        source = payload['sources'][0]
        assert set(source) == {'source_id', 'text'} and type(source['source_id']) is int
        calls.append(source['source_id'])
        return {'raw': {'results': [{'id': source['source_id'], 'reason': 'Short source-grounded explanation.',
                                     'decision': 'include' if source['source_id'] == 1 else 'uncertain'}]}}

    result = run_selection(root, backend='zcode_cli', transport=transport, executor_factory=ThreadPoolExecutor)
    assert result['status'] == 'completed' and result['counts'] == {'include': 1, 'exclude': 0, 'uncertain': 1}
    assert result['scheduling']['gate_status'] == 'open' and calls == [1, 2]
    decisions = [json.loads(s) for s in (root / 'decisions.jsonl').read_text(encoding='utf8').splitlines()]
    assert [r['source_id'] for r in decisions] == ['marketfeed:1', 'marketfeed:2']
    assert all(r['reason'] == 'Short source-grounded explanation.' and 'evidence_quote' not in r for r in decisions)
    report = (root / 'REPORT.md').read_text(encoding='utf8')
    assert 'Selected reasons' in report and 'Selected exact passages' not in report
    reuse = tmp_path / 'reuse'
    prepare_selection(inputs, reuse, config(), cache_root=root / 'cache', **options)
    cached = run_selection(reuse, backend='zcode_cli', transport=transport, executor_factory=ThreadPoolExecutor)
    assert cached['source_cache_hits'] == 2 and len(calls) == 2
    assert 'Short source-grounded explanation.' in (reuse / 'decisions.jsonl').read_text(encoding='utf8')
