import json

import pytest
from worldview_create import construction_v29 as runner


def test_single_channel_payload_is_minimal_and_preserves_originals():
    rows = [dict(source_id='evidence:17', model_channel_id=0,
                 text='Original\ncomplete text', decision='include', secret_audit='local'),
            dict(source_id='evidence:19', model_channel_id=0,
                 text='Uncertain original', decision='uncertain')]
    assert runner.payload(rows) == {
        'include': [{'source_id': 17, 'text': 'Original\ncomplete text'}],
        'uncertain': [{'source_id': 19, 'text': 'Uncertain original'}]}


def test_single_source_layout_rejects_mixed_channels_and_duplicate_ids():
    row = dict(source_id='evidence:17', model_channel_id=1, text='x', decision='include')
    with pytest.raises(ValueError, match='one source'):
        runner.payload([row])
    row['model_channel_id'] = 0
    with pytest.raises(ValueError, match='Unique'):
        runner.payload([row, row])


def test_construct_request_does_not_send_catalogue_or_a_previous_worldview(tmp_path):
    (tmp_path/'inputs').mkdir()
    (tmp_path/'inputs/system_prompt.txt').write_text('Original evidence only', encoding='utf-8')
    messages = runner.messages_for(tmp_path, 'construct')
    assert messages[0]['content'] == 'Original evidence only'
    assert set(json.loads(messages[1]['content'])) == {'task'}
