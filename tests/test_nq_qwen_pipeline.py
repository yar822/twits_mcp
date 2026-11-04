from twits_mcp.nq_qwen_pipeline import (
    SELECT_PROMPT, DEDUP_PROMPT, finalize, retrieve, validate_selection,
    validate_novelty, quote_in, repeat_problems,
)


def record(ident, time, text):
    return {'id': f'-1001263412188:{ident}', 'publication_time': time, 'text': text}


def selected():
    return {'result': {'topics': 'F', 'decision': 'K', 'reason': 'Concrete credit repricing'},
            'available_at_utc': '2026-10-20T00:00:00Z', 'error': None}


def test_routing_needs_no_quotes_and_does_not_deduplicate():
    targets = [{'id': 0, 'text': 'CoreWeave bonds recover'}]
    valid, errors = validate_selection({'r': [['0', 'F', 'K', 'Financing improves']]}, targets)
    assert not errors and valid[0]['decision'] == 'K'
    assert 0 in validate_selection({'r': [[0, 'F', 'C', 'Already covered elsewhere']]}, targets)[1]
    assert 0 in validate_selection({'r': []}, targets)[1]
    assert 0 in validate_selection({'r': [[0, 'F', 'K', 'x'], [0, 'F', 'K', 'y']]}, targets)[1]


def test_processing_failure_is_separate_from_model_uncertainty():
    source = record(1, '2026-10-12T10:00:00Z', 'CoreWeave bonds recover')
    failed = finalize(source, {'result': None, 'error': 'Missing row'})
    assert failed['processing_status'] == 'processing_failed' and failed['route'] == 'review'
    assert failed['selection_decision'] is None
    uncertain = finalize(source, {'result': {'topics': 'F', 'decision': 'Q', 'reason': 'Scope unknown'},
                                  'available_at_utc': '2026-10-20T00:00:00Z'})
    assert uncertain['processing_status'] == 'completed' and uncertain['relevance_status'] == 'uncertain'


def test_failed_or_uncertain_novelty_never_removes_relevant_headline():
    source = record(1, '2026-10-12T10:00:00Z', 'CoreWeave bonds recover')
    failed = finalize(source, selected(), {'result': None, 'error': 'Invalid reference'})
    assert failed['route'] == 'keep' and not failed['suppressed']
    assert failed['novelty_status'] == 'processing_failed' and failed['review_required']
    uncertain = finalize(source, selected(), {'result': {'novelty': 'Q', 'candidate_alias': None,
                          'reason': 'Cannot establish equivalence', 'proof': None}, 'available_at_utc': 'now'})
    assert uncertain['route'] == 'keep' and uncertain['novelty_status'] == 'uncertain'


def test_updates_need_only_short_reference_not_quote():
    target = {'id': 4, 'text': 'CoreWeave bonds recover',
              'earlier': [{'id': 0, 'text': 'CoreWeave bonds fall'}]}
    valid, errors = validate_novelty({'r': [[4, 'U', 0, 'New financing improvement', None]]}, [target])
    assert not errors and valid[4]['candidate_alias'] == 0
    source = record(2, '2026-10-12T10:00:00Z', target['text'])
    out = finalize(source, selected(), {'result': valid[4], 'available_at_utc': 'now'}, {0: 'real-earlier-id'})
    assert out['related_message_id'] == 'real-earlier-id' and out['route'] == 'keep'
    assert 4 in validate_novelty({'r': [[4, 'R', 99, 'Wrong reference', None]]}, [target])[1]


def test_repeat_proof_cannot_hide_added_clauses_or_new_prints():
    old = "Collins expects inflation above 2% due to energy prices"
    new = old + ', but cooling toward target; data-center buildout pressures inflation and policy depends on data'
    assert repeat_problems(new, old, {'target': old, 'prior': old}) is not None
    assert repeat_problems('US core PPI 0.7%', 'US PPI 1.3%',
                           {'target': 'US core PPI 0.7%', 'prior': 'US PPI 1.3%'})
    assert repeat_problems('Pipeline not reopened', 'Pipeline reopened',
                           {'target': 'Pipeline not reopened', 'prior': 'Pipeline reopened'})


def test_only_grounded_repeats_are_suppressed():
    text = 'IEA agrees to release 100M barrels of oil'
    target = {'id': 0, 'text': text, 'earlier': [{'id': 0, 'text': text}]}
    valid, errors = validate_novelty({'r': [[0, 'R', 0, 'Same agreement', {'target': text, 'prior': text}]]}, [target])
    assert not errors
    out = finalize(record(2, '2026-10-12T10:00:00Z', text), selected(),
                   {'result': valid[0], 'available_at_utc': 'now'}, {0: 'earlier'})
    assert out['suppressed'] and out['related_message_id'] == 'earlier'
    assert validate_novelty({'r': [[0, 'R', 0, 'Same agreement', None]]}, [target])[1]


def test_quote_grounding_accepts_whitespace_not_changed_words():
    assert quote_in('coreweave  bonds', 'COREWEAVE\nBONDS') == 'COREWEAVE\nBONDS'
    assert quote_in('bonds slid', 'bonds sliding') is None


def test_retrieval_anchors_us_release_and_reporting_period():
    target = record(10, '2026-10-15T12:32:00Z', 'US PPI MOM SEPT ACTUAL 1.3% FORECAST 0.6%')
    earlier = record(5, '2026-10-15T12:31:00Z', 'US PPI YOY SEPT ACTUAL 6.3% FORECAST 5.4%')
    foreign = record(4, '2026-10-15T12:30:00Z', 'SWISS PPI MOM SEPT ACTUAL 1.3% FORECAST 0.6%')
    wrong_period = record(3, '2026-10-15T12:30:00Z', 'US PPI MOM AUG ACTUAL 1.3% FORECAST 0.6%')
    future = record(11, '2026-10-15T12:32:00Z', target['text'])
    assert retrieve(target, [foreign, future, wrong_period, earlier]) == [earlier]


def test_retrieval_company_alias_and_no_future_records():
    target = record(10, '2026-10-15T10:00:00Z', '$CRWV default insurance hits record')
    company = record(4, '2026-10-14T20:00:00Z', 'CoreWeave bonds at distressed levels')
    france = record(5, '2026-10-15T09:00:00Z', 'French default insurance hits record')
    assert retrieve(target, [france, company]) == [company]


def test_json_prompts_and_balanced_credit_rules():
    assert 'JSON' in SELECT_PROMPT and 'JSON' in DEDUP_PROMPT
    assert 'improvement' in SELECT_PROMPT and 'deterioration' in SELECT_PROMPT


def test_named_response_fields_and_harmless_wrapper_variants():
    target = {'id': 13, 'text': 'IMF hypothetical AI bust'}
    raw = [{'id': '13', 'topics': ['ai_returns'], 'action': 'context', 'reason': 'Hypothetical scenario'}]
    valid, errors = validate_selection(raw, [target])
    assert not errors and valid[13]['decision'] == 'C' and valid[13]['topics'] == 'A'
    # Actions must never be guessed from a malformed topic field.
    raw[0]['action'] = ['context']
    assert validate_selection(raw, [target])[1]


def test_worldview_topic_synonyms_do_not_become_processing_errors():
    target = {'id': 0, 'text': 'Inflation rises'}
    raw = {'r': [{'id': 0, 'topics': ['inflation_rates'], 'action': 'keep', 'reason': 'Release'}]}
    assert validate_selection(raw, [target])[0][0]['topics'] == 'R'
    raw['r'][0].update(topics=[], action='skip')
    assert validate_selection(raw, [target])[0][0]['decision'] == 'D'


def test_suppression_guard_is_separate_from_protocol_failure():
    out = finalize(record(2, '2026-10-12T10:00:00Z', 'IEA confirms release'), selected(),
                   {'result': None, 'error': 'Proposal changed to confirmed decision: use update/uncertain, never repeat'})
    assert out['route'] == 'keep' and out['novelty_status'] == 'suppression_rejected'


def test_proposal_cannot_be_suppressed_as_same_confirmed_release():
    old = 'IEA seeks release of 20M barrels of diesel'
    new = 'IEA board confirms release of 20M barrels of diesel'
    assert repeat_problems(new, old, {'target': new, 'prior': old})
    target = {'id': 0, 'text': new, 'earlier': [{'id': 1, 'text': old}]}
    response = {'r': [{'id': 0, 'novelty': 'update', 'prior': 1, 'reason': 'Proposal confirmed', 'proof': None}]}
    assert 0 in validate_novelty(response, [target])[0]


def test_named_site_addition_is_not_a_safe_repeat():
    old = 'Coalition tells civilians to leave Yemeni oil company site'
    new = 'Coalition calls civilians to evacuate Yemeni oil company site at Al-Sabaha central station in Sanaa'
    assert repeat_problems(new, old, {'target': new, 'prior': old})


def test_sample_command_refuses_whole_week(monkeypatch, tmp_path):
    import pytest
    from twits_mcp import nq_qwen_pipeline
    monkeypatch.setattr(nq_qwen_pipeline, 'freeze', lambda _: {'targets': [{}] * 25})
    with pytest.raises(ValueError, match='Small examples only'):
        nq_qwen_pipeline.run(tmp_path, None, live=True)
