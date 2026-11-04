import pytest
from research.llm_benchmarks import worldview_inflections_v1 as m


@pytest.mark.parametrize('keyword,text',[
    ('missile','MISSILES'),('missiles','MISSILE'),('drone','DRONES'),
    ('gold fund inflows','GOLD FUNDS INFLOW'),('bank withdrawal','BANKS WITHDRAWALS')])
def test_noun_forms_work_in_both_directions(keyword,text):
    assert m.matches(text,[[[keyword]]])


def test_actual_conflict_case_preserves_actor_and_action_context():
    rules=[[['Kyiv','Ukraine'],['missile','drone']]]
    assert m.matches('RUSSIAN MISSILES AND DRONES TARGET KYIV IN BIGGEST ATTACK IN MONTHS',rules)
    assert not m.matches('DRONES FEATURE AT A TECHNOLOGY EXHIBITION',rules)
    assert not m.matches('KYIV ANNOUNCES A MUSEUM SCHEDULE',rules)


@pytest.mark.parametrize('keyword,text',[
    ('gas','ga'),('news','new'),('US','U'),('missile','missileman'),
    ('bank','bankruptcy'),('fund','fundamental'),('Gold','Goldman'),('drone','droneware')])
def test_no_arbitrary_stemming_or_substring_matching(keyword,text):
    assert not m.matches(text,[[[keyword]]])


def test_literal_punctuation_is_not_regex():
    assert m.matches('gold [funds] rise',[[['gold [fund]']]])
    assert not m.matches('gold funds rise',[[['gold [fund]']]])


def test_plural_fix_does_not_guess_missing_guidance_or_synonyms():
    assert not m.matches('FED EXPECTS RATES WILL BE LOWER',[[['Fed'],['rates to remain high']]])
    assert not m.matches('KYIV TARGETED',[[['Kyiv'],['strike']]])
