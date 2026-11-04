from twits_mcp.nq_qwen_two_stage import validate_selection, validate_dedup, SELECT_PROMPT, DEDUP_PROMPT


def test_json_mode_prompts_explicitly_request_json():
    assert 'json' in SELECT_PROMPT.lower()
    assert 'json' in DEDUP_PROMPT.lower()


def test_selection_does_not_require_novelty_and_checks_quotes():
    target={'id':0,'text':'TSMC raises revenue outlook'}
    r={'r':[[0,'A','K','raises revenue outlook','AI earnings transmission']]}
    assert 0 in validate_selection(r,[target])[0]
    r['r'][0][3]='cuts revenue outlook'
    assert 0 in validate_selection(r,[target])[1]


def test_unrelated_duplicate_and_changed_components_are_rejected():
    target={'id':0,'text':'ECB unlikely to act over French bond selloff','earlier':[{'id':'p','text':'China will take action if threatened'}]}
    r={'r':[[0,'R','p','ECB unlikely to act','China will take action','Same policy']]}
    assert 0 in validate_dedup(r,[target])[1]
    target={'id':0,'text':'US CPI 3.7% vs 3.6% forecast','earlier':[{'id':'p','text':'US CPI 3.7%'}]}
    r={'r':[[0,'R','p','US CPI 3.7%','US CPI 3.7%','Same print']]}
    assert 0 in validate_dedup(r,[target])[1]


def test_grounded_repeat_and_real_update():
    target={'id':0,'text':'CoreWeave bonds fall to 82.75 cents','earlier':[{'id':'p','text':'CoreWeave bonds fall to 82.75 cents on dollar'}]}
    r={'r':[[0,'R','p','CoreWeave bonds fall to 82.75 cents','CoreWeave bonds fall to 82.75 cents','Same financing fact']]}
    assert 0 in validate_dedup(r,[target])[0]
    target['text']='CoreWeave bonds fall to 80 cents'
    r['r'][0]=[0,'U','p','CoreWeave bonds fall to 80 cents','CoreWeave bonds fall to 82.75 cents','Further credit deterioration']
    assert 0 in validate_dedup(r,[target])[0]
