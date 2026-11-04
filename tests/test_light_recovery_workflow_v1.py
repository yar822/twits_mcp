import json
from pathlib import Path
import pytest

from worldview_judge.light_output_recovery_v1 import decode, partition, recover
from worldview_judge.light_retry_workflow_v1 import assert_plan_complete, correct_remaining


def source(sid=1):
    return {'source_id': f'marketfeed:{sid}', 'text': 'Original complete source.'}


def row(sid=1, **changes):
    result = dict(source_id=sid, text=source()['text'], topics=['Rates'],
                  reason='Source claim; possible mechanism.', direction='positive',
                  kind='driver_information', strength='medium')
    result.update(changes)
    return result


def test_text_relaxed_by_exact_id_but_not_labels():
    good, errors, _ = partition({'results': [row(text='rewritten')]}, [source()], {'Rates'})
    assert not errors and good[0]['judgment']['text'] == source()['text']
    assert good[0]['text_echo_recovery']['model_text'] == 'rewritten'
    assert good[0]['judgment']['strength'] == 'medium'
    assert partition({'results': [row(text='rewritten', strength='bogus')]}, [source()], {'Rates'})[1]


def test_missing_text_and_correction_bad_echo_remain_pending():
    item = row(); del item['text']
    assert partition({'results': [item]}, [source()], {'Rates'})[1]
    assert partition({'results': [row(text='other source')]}, [source()], {'Rates'}, require_echo_match=True)[1]


def test_one_unknown_id_does_not_discard_other_rows_or_guess_identity():
    raw, proof = decode(json.dumps([row(), row(756)]))
    good, errors, extras = partition(raw, [source(), source(810756)], {'Rates'})
    assert len(good) == 1 and list(errors) == ['marketfeed:810756']
    assert extras[0]['source_id'] == 756


@pytest.mark.parametrize('sid', ['1', True, 2])
def test_no_id_coercion(sid):
    assert partition({'results': [row(sid)]}, [source()], {'Rates'})[1]


def test_duplicate_id_not_accepted():
    assert partition({'results': [row(), row()]}, [source()], {'Rates'})[1]


@pytest.mark.parametrize('text', [
    '{"results":[],"results":[]}', '{"results":[] } trailing',
    '{"results":[{"source_id":NaN}]}', '{"results": [',
])
def test_ambiguous_or_truncated_json_not_guessed(text):
    with pytest.raises(ValueError): decode(text)


def test_specific_text_key_repair_does_not_change_values():
    text = json.dumps({'results': [row()]}).replace('"text":', '" "text":', 1)
    raw, proof = decode('```json\n' + text + '\n```')
    assert raw == {'results': [row()]}
    assert [x['kind'] for x in proof['edits']] == ['remove_markdown_fence', 'malformed_text_key']


def test_valid_quoted_text_not_touched():
    item = row(reason='The literal token " "text": is data, not a key.')
    raw, proof = decode(json.dumps({'results': [item]}))
    assert raw['results'][0] == item and not proof['edits']


def test_initial_plan_barrier():
    with pytest.raises(ValueError): assert_plan_complete([0, 1], [0])
    assert_plan_complete([0, 1], [1, 0])


def test_round_barrier_only_remaining_and_max_three():
    events = []; calls = []
    def correction(sid, attempt, error):
        calls.append((sid, attempt))
        return None if sid == 1 or sid == 2 and attempt == 2 else 'still failed'
    remaining = correct_remaining({1:'a', 2:'b', 3:'c'}, correction,
                                  lambda n, state, pending: events.append((n, state, list(pending))))
    assert remaining == {3:'still failed'}
    assert calls.count((1, 1)) == 1 and not any(sid == 1 and n > 1 for sid,n in calls)
    assert not any(sid == 2 and n > 2 for sid,n in calls)
    assert max(n for _,n in calls) == 3
    assert [(n,s) for n,s,_ in events] == [(1,'started'),(1,'completed'),(2,'started'),(2,'completed'),(3,'started'),(3,'completed')]


def test_transport_or_unknown_delivery_stops_instead_of_semantic_retry():
    calls = []
    def fail(sid, number, error):
        calls.append((sid, number)); raise RuntimeError('Unknown delivery')
    with pytest.raises(RuntimeError): correct_remaining({1:'a'}, fail, lambda *args: None)
    assert calls == [(1,1)]


def test_retry_budget_rejects_unbounded_and_empty_does_not_send():
    with pytest.raises(ValueError): correct_remaining({}, None, None, max_corrections=4)
    assert correct_remaining({}, None, None) == {}


def test_real_frozen_failures_recover_579_without_changing_originals():
    root = Path(__file__).resolve().parents[1] / 'worldview_judge/results/gold/gold_light_judge28_world254reviewed_same600_low_20261028_v1'
    if not root.exists(): pytest.skip('Local research artifact not available')
    load = lambda p: json.loads(p.read_text(encoding='utf8'))
    names = {t['name'] for t in load(root/'reference_payload.json')['topics']}
    total = 0; errors = {}
    for path in (root/'validated').glob('*.json'):
        saved = load(path)
        sources = [{'source_id':f"marketfeed:{s['source_id']}", 'text':s['text']}
                   for s in load(root/'batches'/f"{saved['batch']:04d}.json")['sources']]
        text = (root/'execution/requests'/saved['request_id']/'attempt/response_text.txt').read_text(encoding='utf8')
        result = recover(text, sources, names)
        total += len(result['valid']); errors.update(result['errors'])
    assert total == 579 and len(errors) == 21
    assert errors['marketfeed:810756'] == 'Missing/duplicate source ID'
