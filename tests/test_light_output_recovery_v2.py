import copy
from worldview_judge.light_output_recovery_v2 import partition

SOURCE = [{'source_id': 'marketfeed:123', 'text': 'Original headline'}]
ROW = dict(source_id=123, text='Different echo', topics=['Monetary'], reason='Policy information',
           direction='positive', kind='driver_information', strength='high')


def test_text_differences_do_not_change_judgment_or_trigger_retry():
    raw = {'results': [copy.deepcopy(ROW)]}
    good, errors, extras = partition(raw, SOURCE, {'Monetary'})
    assert not errors and not extras
    assert good[0]['judgment'] == {**ROW, 'text': SOURCE[0]['text']}
    assert good[0]['text_echo_recovery']['model_text'] == 'Different echo'
    assert raw['results'][0]['text'] == 'Different echo'


def test_missing_text_is_joined_locally():
    row = {k: v for k, v in ROW.items() if k != 'text'}
    good, errors, _ = partition({'results': [row]}, SOURCE, {'Monetary'})
    assert not errors and good[0]['judgment']['text'] == 'Original headline'
    assert good[0]['text_echo_recovery']['model_text_present'] is False


def test_duplicate_id_still_fails():
    good, errors, _ = partition({'results': [ROW, ROW]}, SOURCE, {'Monetary'})
    assert not good and errors['marketfeed:123'] == 'Missing/duplicate source ID'


def test_wrong_id_is_never_guessed():
    good, errors, extras = partition({'results': [{**ROW, 'source_id': 999}]}, SOURCE, {'Monetary'})
    assert not good and errors and extras


def test_missing_judgment_field_still_fails():
    row = {k: v for k, v in ROW.items() if k != 'reason'}
    good, errors, _ = partition({'results': [row]}, SOURCE, {'Monetary'})
    assert not good and errors


def test_semantic_pending_is_accepted_not_retried():
    row = {**ROW, 'kind': 'uncertain', 'strength': 'pending', 'direction': 'unclear'}
    good, errors, _ = partition({'results': [row]}, SOURCE, {'Monetary'})
    assert len(good) == 1 and not errors
