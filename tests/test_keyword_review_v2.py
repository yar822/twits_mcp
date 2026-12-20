import copy
import pytest
from worldview_create import keyword_review_v2 as review
from twits_mcp.search_normalization import manifest


def test_wrong_topic_cannot_pass_via_an_unrelated_topic_and_all_branches_traced():
    identity = manifest()['normalizer_id']
    view = {'topics': [{'id': 'oil', 'keyword_rules': [{'include': [['oil']], 'exclude': [[['palm oil']]]}, [['oil production']]]}, {'id': 'cbr', 'keyword_rules': [[['Fed']]]}]}
    direct = {'direct_asset_retrieval': {'keyword_rules': [[['IMOEX']]]}}
    policy = {'cases': [{'id': 'palm', 'text': 'Palm oil production rises.', 'forbidden_topics': ['oil']}, {'id': 'fed', 'text': 'Fed cuts rates.', 'forbidden_topics': ['cbr']}]}
    rows = review.evaluate(view, direct, policy, identity)
    assert not any(x['passed'] for x in rows)
    assert rows[0]['matched_branches'] == [{'topic_id': 'oil', 'rule_index': 1}]


def story_case():
    archive = {1: {'source_text_sha256': 'a'}, 2: {'source_text_sha256': 'b'}}
    updates = [{'source_id': i, 'source_text_sha256': h, 'reviewed_text_sha256': h, 'state': state, 'assessment': 'include', 'reason': 'Material reported update.', 'stage_trace': {'eligibility': 'eligible', 'background': 'context', 'retrieval': 'candidate', 'topic_assignment': 'exchange', 'packet': 'retained'}} for i, h, state in [(1, 'a', 'supporting'), (2, 'b', 'restriction')]]
    return {'stories': [{'story_id': 'exchange', 'updates': updates}]}, archive


def test_supporting_and_rebutting_updates_survive():
    data, archive = story_case()
    assert review.validate_stories(data, archive, {1, 2}, {1, 2})['updates'] == 2


@pytest.mark.parametrize('bad', ['candidate_loss', 'packet_loss', 'gap_label', 'hash', 'no_reversal'])
def test_lost_counterevidence_cannot_be_cleared_by_acknowledging_gap(bad):
    data, archive = story_case(); candidates = {1, 2}; packet = {1, 2}
    if bad == 'candidate_loss': candidates.remove(2)
    if bad == 'packet_loss': packet.remove(2)
    if bad == 'gap_label':
        data['stories'][0]['updates'][1].update(assessment='exclude', exclusion_stage='coverage_gap')
    if bad == 'hash': data['stories'][0]['updates'][1]['source_text_sha256'] = 'changed'
    if bad == 'no_reversal': data['stories'][0]['updates'][1]['state'] = 'supporting'
    with pytest.raises(ValueError): review.validate_stories(data, archive, candidates, packet)
