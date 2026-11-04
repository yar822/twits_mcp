"""Recovery must remove formatting failures without accepting invented evidence."""
import json
from concurrent.futures import ThreadPoolExecutor

import pytest

from llm_backend.parsing import recover_json_object, recover_redundant_source_id_prefix, recover_numeric_id_quote
from worldview_create.evidence_selection import (decode_selection, partition_selection,
                                                reanchor_whitespace_quote, prepare_selection, run_selection)


@pytest.mark.parametrize('decision', ['uncertain', 'exclude'])
@pytest.mark.parametrize('quote', ['GLOBAL STOCKS SLID...', '', {'unused': 'data'}, 123, None])
def test_noninclude_decision_is_sufficient_regardless_of_unused_quote(decision, quote):
    source = {'source_id': 'm:1', 'text': 'Gold fell.'}
    raw = {'results': [{'source_id': 'm:1', 'decision': decision, 'evidence_quote': quote}]}
    original = json.loads(json.dumps(raw))
    canonical = decode_selection(raw, [source])
    assert canonical == [{'source_id': 'm:1', 'decision': decision, 'evidence_quote': None}]
    valid, pending, anomalies = partition_selection(raw, [source])
    assert not pending and not anomalies
    assert valid[0]['decision'] == decision and valid[0]['evidence_quote'] is None
    if quote is not None:
        assert valid[0]['selection_normalization']['original_model_selection'] == original['results'][0]
    assert raw == original


@pytest.mark.parametrize('decision', ['uncertain', 'exclude'])
def test_noninclude_without_quote_accepted_but_missing_include_quote_rejected(decision):
    source = {'source_id': 'm:1', 'text': 'Gold fell.'}
    row = {'source_id': 'm:1', 'decision': decision}
    assert decode_selection({'results': [row]}, [source])[0]['evidence_quote'] is None
    with pytest.raises(ValueError, match='Include requires'):
        decode_selection({'results': [{**row, 'decision': 'include'}]}, [source])


def test_ignored_quote_does_not_relax_identity_or_extra_field_validation():
    source = {'source_id': 'm:1', 'text': 'Gold fell.'}
    row = {'source_id': 'm:1', 'decision': 'uncertain', 'evidence_quote': 'irrelevant'}
    for bad in ({**row, 'source_id': 'm:99'}, {**row, 'extra': True}, {**row, 'decision': 'guess'}):
        with pytest.raises(ValueError):
            decode_selection({'results': [bad]}, [source])
    with pytest.raises(ValueError):
        decode_selection({'results': [row, row]}, [source])


def test_uncertain_seed_with_quote_opens_gate_and_preserves_audit_in_cache(tmp_path):
    from test_evidence_selection import prepared, config
    inputs = prepared(tmp_path)
    root = tmp_path / 'run'
    prepare_selection(inputs, root, config(), batch_size=1)
    calls = []

    def transport(job):
        source = json.loads(job[0]['messages'][1]['content'])['sources'][0]
        calls.append(source['source_id'])
        decision = 'uncertain' if source['source_id'] == 1 else 'exclude'
        return {'raw': {'results': [{'source_id': source['source_id'], 'decision': decision,
                                     'evidence_quote': 'irrelevant quote' if decision == 'uncertain' else None}]}}

    result = run_selection(root, backend='zcode_cli', transport=transport, executor_factory=ThreadPoolExecutor)
    assert result['status'] == 'completed' and len(calls) == 2
    assert result['scheduling']['gate_status'] == 'open' and result['ignored_noninclude_quotes'] == 1
    first = json.loads((root / 'decisions.jsonl').read_text(encoding='utf8').splitlines()[0])
    assert first['decision'] == 'uncertain' and first['evidence_quote'] is None
    assert first['selection_normalization']['original_model_selection']['evidence_quote'] == 'irrelevant quote'
    reuse_root = tmp_path / 'reuse'
    prepare_selection(inputs, reuse_root, config(), cache_root=root / 'cache', batch_size=1)
    cached = run_selection(reuse_root, backend='zcode_cli', transport=transport, executor_factory=ThreadPoolExecutor)
    assert cached['source_cache_hits'] == 2 and len(calls) == 2
    assert cached['ignored_noninclude_quotes'] == 1


def test_exact_redundant_id_prefix_repair_preserves_evidence_string():
    evidence = 'An example "source_id":"m":"m:1" must stay untouched.'
    row = '{"source_id":"m":"m:1","decision":"include","evidence_quote":' + json.dumps(evidence) + '}'
    text = '{"results":[' + row + ']}'
    raw, audit = recover_redundant_source_id_prefix(text, ['m:1'])
    assert raw['results'][0]['source_id'] == 'm:1'
    assert raw['results'][0]['evidence_quote'] == evidence
    assert len(audit['repairs']) == 1
    repair = audit['repairs'][0]
    assert text[repair['start_offset']:repair['end_offset']] == '"source_id":"m":"m:1"'
    assert repair['replacement'] == '"source_id":"m:1"'


def test_numeric_id_quote_repair_changes_only_exact_supplied_id_field():
    reason = 'Literal "id":2" inside this reason stays unchanged.'
    text = '{"results":[{"id":1","reason":' + json.dumps(reason) + ',"decision":"include"},{"id":2,"reason":"Only price","decision":"exclude"}]}'
    raw, audit = recover_numeric_id_quote(text, [1, 2])
    assert [r['id'] for r in raw['results']] == [1, 2]
    assert raw['results'][0]['reason'] == reason
    assert len(audit['repairs']) == 1 and audit['repairs'][0]['replacement'] == '"id":1'


def test_extra_unknown_numeric_row_is_quarantined_not_mapped_to_a_source():
    from worldview_create.evidence_selection import REASON_LAYOUT
    text='{"results":[{"id":1","reason":"Only price","decision":"exclude"},{"id":9,"reason":"Extra row","decision":"exclude"}]}'
    raw, audit = recover_numeric_id_quote(text, [1])
    assert audit['unknown_output_ids'] == [9]
    valid, pending, anomalies = partition_selection(raw, [{'source_id':'m:1','text':'Gold rose.'}], output_layout=REASON_LAYOUT)
    assert len(valid)==1 and valid[0]['source_id']=='m:1' and not pending
    assert anomalies==[{'error_type':'unknown_or_unidentified_output_row'}]


@pytest.mark.parametrize('text,expected', [
    ('{"results":[{"id":9"}]}', [1]),
    ('{"results":[{"id":1"}]}', [1, 2]),
    ('{"results":[{"id":1"},{"id":1}]}', [1, 2]),
    ('{"results":[{"id":1"},{"id":9}]}', [1, 2]),
    ('{"results":[{"id":1","decision":invalid}]}', [1]),
    ('{"results":[{"id":1"}]} {"results":[]}', [1]),
    ('{"results":[{"id":1"}', [1]),
    ('{"results":[{"id":8776...,"reason":"","decision":""}]}', [877601]),
])
def test_numeric_repair_never_invents_missing_ids_or_decisions(text, expected):
    with pytest.raises(ValueError):
        recover_numeric_id_quote(text, expected)


@pytest.mark.parametrize('text,expected', [
    ('{"results":[{"source_id":"m":"m:9"}]}', ['m:1']),
    ('{"results":[{"source_id":"other":"m:1"}]}', ['m:1']),
    ('{"results":[{"source_id":"m":"m:1"}]}', ['m:1', 'm:2']),
    ('{"results":[{"source_id":"m":"m:1"},{"source_id":"m:1"}]}', ['m:1']),
    ('{"results":[{"source_id":"m":"m:1"},{"source_id":"m:9"}]}', ['m:1', 'm:2']),
    ('{"results":[{"source_id":"m":"m:1","decision":broken}]}', ['m:1']),
    ('{"results":[{"source_id":"m":"m:1"}]} {"results":[]}', ['m:1']),
    ('{"results":[{"source_id":"m":"m:1"}', ['m:1']),
])
def test_id_repair_does_not_guess_ids_or_repair_other_syntax(text, expected):
    with pytest.raises(ValueError):
        recover_redundant_source_id_prefix(text, expected)


def test_compact_payload_keeps_only_ids_and_complete_untouched_text():
    from worldview_create.evidence_selection import headline_payload
    source = {'source_id': 'm:1', 'text': 'Headline\n\nFull digest: Gold rose after a Fed cut.',
              'publication_time': '2026-01-01T00:00:00Z', 'channel': 'private',
              'source_text_sha256': 'unused-hash', 'permalink': 'https://example.test/1'}
    assert headline_payload([source]) == {'sources': [{'source_id': 1, 'text': source['text']}]}
    assert source['publication_time'] == '2026-01-01T00:00:00Z'


def test_numeric_wire_ids_restore_to_exact_local_ids_without_mutating_reply():
    from worldview_create.evidence_selection import restore_source_ids
    sources = [{'source_id': 'marketfeed:1', 'text': 'Gold rose.'},
               {'source_id': 'marketfeed:2', 'text': 'Gold fell.'}]
    raw = {'results': [{'source_id': 1, 'decision': 'exclude'},
                       {'source_id': '2', 'decision': 'uncertain'}]}
    original = json.loads(json.dumps(raw))
    restored = restore_source_ids(raw, sources)
    assert [r['source_id'] for r in restored['results']] == ['marketfeed:1', 'marketfeed:2']
    assert raw == original
    assert len(decode_selection(restored, sources)) == 2


@pytest.mark.parametrize('identifier', [99, True, 1.0, '01', 'other:1'])
def test_numeric_mapping_does_not_guess_unknown_or_invalid_reply_ids(identifier):
    from worldview_create.evidence_selection import restore_source_ids
    sources = [{'source_id': 'marketfeed:1', 'text': 'Gold rose.'}]
    raw = {'results': [{'source_id': identifier, 'decision': 'uncertain'}]}
    with pytest.raises(ValueError):
        decode_selection(restore_source_ids(raw, sources), sources)


def test_numeric_payload_refuses_unintentional_channel_mixing():
    from worldview_create.evidence_selection import headline_payload
    with pytest.raises(ValueError, match='Mixed channels'):
        headline_payload([{'source_id': 'a:1', 'text': 'one'}, {'source_id': 'b:2', 'text': 'two'}])
    with pytest.raises(ValueError, match='unique'):
        headline_payload([{'source_id': 'a:1', 'text': 'one'}, {'source_id': 'a:1', 'text': 'duplicate'}])


def test_compact_request_retains_metadata_locally_for_matching(tmp_path):
    from test_evidence_selection import prepared, config
    inputs = prepared(tmp_path)
    root = tmp_path / 'compact'
    prepare_selection(inputs, root, config(), batch_size=2)
    sent = []

    def transport(job):
        payload = json.loads(job[0]['messages'][1]['content'])
        sent.append(payload)
        assert set(payload) == {'sources'}
        assert all(set(s) == {'source_id', 'text'} for s in payload['sources'])
        return {'raw': {'results': [{'source_id': s['source_id'], 'decision': 'exclude'} for s in payload['sources']]}}

    result = run_selection(root, backend='zcode_cli', transport=transport, executor_factory=ThreadPoolExecutor)
    assert result['completed_sources'] == 2 and len(sent) == 1
    full = json.loads((root / 'inputs.json').read_text(encoding='utf8'))['sources']
    assert all('publication_time' in s and 'source_text_sha256' in s for s in full)
    decisions = [json.loads(s) for s in (root / 'decisions.jsonl').read_text(encoding='utf8').splitlines()]
    assert all('publication_time' in s for s in decisions)
    mapping = json.loads((root / 'source_id_maps.json').read_text(encoding='utf8'))
    assert list(mapping.values()) == [{'1': 'marketfeed:1', '2': 'marketfeed:2'}]
    assert [r['source_id'] for r in decisions] == ['marketfeed:1', 'marketfeed:2']


def test_intact_nested_object_with_commentary_has_auditable_span():
    text = 'Here is the result.\n```json\n{"results":[{"note":"brace } inside string"}]}\n```\nDone.'
    raw, audit = recover_json_object(text)
    assert raw == {'results': [{'note': 'brace } inside string'}]}
    assert json.loads(text[audit['start_offset']:audit['end_offset']]) == raw


@pytest.mark.parametrize('text', [
    'first {"results":[]} second {"results":[]}',
    '{"results":[]} trailing [1]',
    'broken { junk {"results":[]}',
    '{"results":[',
    '[{"results":[]}]',
    '{"results":[],"results":[]}',
    '{"results":[{"x":1,"x":2}]}',
    '{"results":[],"extra":NaN}',
])
def test_ambiguous_incomplete_or_non_json_objects_not_repaired(text):
    with pytest.raises(ValueError):
        recover_json_object(text)


def test_whitespace_match_saves_exact_source_and_offsets():
    text = 'Lead. Gold\u00a0rose\t after\n\nthe Fed cut rates. End.'
    quote = 'Gold rose after the Fed cut rates.'
    exact, audit = reanchor_whitespace_quote(text, quote)
    assert exact == 'Gold\u00a0rose\t after\n\nthe Fed cut rates.'
    assert text[audit['start_offset']:audit['end_offset']] == exact
    assert audit['original_model_evidence_quote'] == quote


@pytest.mark.parametrize('text,quote', [
    ('Gold\u00a0rose. Gold\trose.', 'Gold rose.'),
    ('Gold fell after the Fed cut rates.', 'Gold rose after the Fed cut rates.'),
    ('Gold rose. Other news. Fed cuts rates.', 'Gold rose...Fed cuts rates.'),
    ('Gold’s rise followed the Fed cut.', "Gold's rise followed the Fed cut."),
])
def test_quote_recovery_does_not_join_rewrite_or_resolve_ambiguity(text, quote):
    with pytest.raises(ValueError):
        reanchor_whitespace_quote(text, quote)


def test_recovered_json_still_requires_source_schema_identity_and_quote():
    source = {'source_id': 'm:1', 'text': 'Gold fell after a Fed hike.'}
    raw, _ = recover_json_object('Result: {"results":[{"source_id":"m:9","decision":"include","evidence_quote":"Gold fell after a Fed hike."}]}')
    valid, pending, anomalies = partition_selection(raw, [source], allow_whitespace_recovery=True)
    assert not valid and pending[0]['processing_status'] == 'missing_source_decision' and anomalies


def test_whitespace_recovery_still_requires_asset_reference():
    source = {'source_id': 'm:1', 'text': 'Silver\u00a0fell after the Fed hike.'}
    raw = {'results': [{'source_id': 'm:1', 'decision': 'include', 'evidence_quote': source['text'].replace('\u00a0', ' ')}]}
    valid, pending, _ = partition_selection(raw, [source], allow_whitespace_recovery=True)
    assert not valid and pending[0]['processing_status'] == 'invalid_evidence'


def test_recovered_seed_opens_gate_cache_preserves_raw_quote_and_exact_source(tmp_path):
    from test_evidence_selection import prepared, config
    inputs = prepared(tmp_path)
    path = inputs / 'candidates.jsonl'
    source_rows = [json.loads(s) for s in path.read_text(encoding='utf8').splitlines()]
    import hashlib
    from llm_backend.files import save
    for source in source_rows:
        source['text'] = source['text'].replace('Gold ', 'Gold\u00a0')
        source['source_text_sha256'] = hashlib.sha256(source['text'].encode()).hexdigest()
    path.write_text(''.join(json.dumps(s, ensure_ascii=False) + '\n' for s in source_rows), encoding='utf8')
    manifest = json.loads((inputs / 'manifest.json').read_text(encoding='utf8'))
    manifest['files']['candidates.jsonl'] = hashlib.sha256(path.read_bytes()).hexdigest()
    save(inputs / 'manifest.json', manifest)
    root = tmp_path / 'run'
    prepare_selection(inputs, root, config(), batch_size=1)
    calls = []

    def transport(job):
        source = json.loads(job[0]['messages'][1]['content'])['sources'][0]
        calls.append(source['source_id'])
        return {'raw': {'results': [{'source_id': source['source_id'], 'decision': 'include',
                                     'evidence_quote': source['text'].replace('\u00a0', ' ')}]}}

    result = run_selection(root, backend='zcode_cli', transport=transport, executor_factory=ThreadPoolExecutor)
    assert result['status'] == 'completed' and len(calls) == 2
    assert result['scheduling']['gate_status'] == 'open' and result['quote_recoveries'] == 2
    cached = tmp_path / 'cached'
    prepare_selection(inputs, cached, config(), batch_size=1, cache_root=root / 'cache')
    reuse = run_selection(cached, backend='zcode_cli', transport=transport, executor_factory=ThreadPoolExecutor)
    assert reuse['source_cache_hits'] == 2 and reuse['quote_recoveries'] == 2 and len(calls) == 2
    decisions = [json.loads(s) for s in (root / 'decisions.jsonl').read_text(encoding='utf8').splitlines()]
    for row in decisions:
        assert row['evidence_quote'] in row['text']
        assert '\u00a0' in row['evidence_quote']
        assert '\u00a0' not in row['evidence_recovery']['original_model_evidence_quote']
        decode_selection({'results': [{k: row[k] for k in ('source_id', 'decision', 'evidence_quote')}]}, [row])
