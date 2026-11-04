from twits_mcp.nq_qwen_selection import validate, normalize


def target(text='CPI 3.7% versus 3.6% forecast'):
    return {'id':0,'text':text,'earlier':[{'id':'prior','text':'CPI 3.7%'}]}


def test_repeat_cannot_erase_new_numbers_or_invalid_reference():
    raw={'r':[[0,'R','R','prior','CPI 3.7%','Same print']]}
    assert 0 in validate(raw,[target()])[1]
    raw['r'][0][3]='future'
    assert 0 in validate(raw,[target()])[1]


def test_distinct_release_update_and_verbatim_evidence():
    raw={'r':[[0,'R','U','prior','3.6% forecast','New expectation comparison']]}
    assert validate(raw,[target()])[0][0]['decision']=='U'
    raw['r'][0][4]='invented evidence'
    assert 0 in validate(raw,[target()])[1]


def test_exact_normalization_preserves_negation_numbers_punctuation():
    assert normalize(' Cpi  3.7%\n')==normalize('CPI 3.7%')
    assert normalize('CPI 3.7%')!=normalize('CPI 3.6%')
    assert normalize('Pipeline open')!=normalize('Pipeline not open')
