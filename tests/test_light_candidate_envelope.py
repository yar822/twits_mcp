import pytest
from worldview_judge.light_candidate_envelope import array_envelope

def test_complete_array_wrapped_without_changing_rows():
    raw,proof=array_envelope('[{"source_id":1,"text":"original"}]',[1])
    assert raw=={'results':[{'source_id':1,'text':'original'}]}
    assert not proof['semantic_changes']
@pytest.mark.parametrize('text',[
 '[{"source_id":1},{"source_id":1}]',
 '[{"source_id":2}]',
 '[{"source_id":"1"}]',
 '[{"source_id":1,"source_id":1}]',
 '[{"source_id":1}] trailing',
 '[{"source_id":1',
 '[{"source_id":1,"value":NaN}]',
 '{"results":[{"source_id":1}]}',
])
def test_no_guessing_partial_duplicate_or_unknown_array(text):
    with pytest.raises((ValueError,TypeError)):array_envelope(text,[1])
