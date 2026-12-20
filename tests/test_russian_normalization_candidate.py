import json

import pytest

from twits_mcp import search_normalization as active, search_normalization_v3 as v3
from twits_mcp import search_normalization_v4_candidate as candidate
from research.normalization.russian_candidate_20261209_v1.evaluation import (
    matches, compile_candidate, FX_RULES, FINANCIAL_RATE_RULES, original,
    BANK_RULES, YUAN_RULES, FEMALE_FULL_NAME_RULES,
)


def literal(phrase):
    return [dict(id='q', keyword_rules=[[[phrase]]])]


@pytest.mark.parametrize('form', ['Банк России','Банка России','Банке России','Банку России','Банком России'])
def test_bank_phrase_disambiguation(form):
    text='Сообщили в '+form+' о решении.'
    assert matches(text,literal('Банк России'),use_candidate=True)==['q']
    assert candidate.normalize_text(form)=='банк россии'


@pytest.mark.parametrize('text', ['банка огурцов','в банке варенье','подошли к банку с водой',
    'банки России','банков России','банкомат России','Супербанк России','Банк Россия','Банк РоссииX',
    'Банк\nРоссии','Банк-России','#Банка России','https://example.test/Банка России'])
def test_bank_noninstitution_and_boundaries(text):
    assert candidate.normalize_text(text)==active.normalize_text(text)
    assert matches(text,literal('Банк России'),use_candidate=True)==[]


@pytest.mark.parametrize('form', ['Набиуллина','Набиуллиной','Набиуллину','Набиуллине'])
def test_bare_unknown_surnames_are_not_guessed(form):
    assert active.normalize_text(form)==form
    assert candidate.normalize_text(form)==form


@pytest.mark.parametrize('form', ['Эльвира Набиуллина','Эльвиры Набиуллиной','Эльвире Набиуллиной',
    'Эльвиру Набиуллину','Эльвирой Набиуллиной','Эльвирою Набиуллиной'])
def test_concordant_female_full_name(form):
    assert matches('Заявление '+form,literal('Эльвира Набиуллина'),use_candidate=True)==['q']


@pytest.mark.parametrize('form', ['Эльвира Набиуллин','Эльвире Набиуллине','Эльвира Набиуллиная',
    'Эльвира НабиуллинаX','Антиэльвира Набиуллина','Эльвира\nНабиуллиной'])
def test_name_gender_and_near_name_negatives(form):
    assert matches(form,literal('Эльвира Набиуллина'),use_candidate=True)==[]


@pytest.mark.parametrize('form', ['юаневая ликвидность','юаневой ликвидности','юаневую ликвидность',
    'юаневой ликвидностью','юаневою ликвидностью'])
def test_yuan_adjective_in_liquidity_phrase(form):
    assert matches('Банк обсуждал '+form,literal('юаневая ликвидность'),use_candidate=True)==['q']


@pytest.mark.parametrize('form', ['юаневой','Юаневой сообщили','неюаневая ликвидность',
    'юаневая','юаневую','юаневой ликвидность',
    'юаневую ликвидностьX','юаневой\nликвидности','юаневое варенье'])
def test_yuan_unknowns_and_boundaries(form):
    assert candidate.normalize_text(form)==active.normalize_text(form)


@pytest.mark.parametrize('form', ['экспортёры','экспортеры','экспортёров','экспортеров',
    'экспортёрам','экспортерам','экспортёрами','экспортерами'])
def test_exporter_yo_e_already_work_without_candidate_override(form):
    assert active.normalize_text(form)=='экспортёр'
    assert candidate.normalize_text(form)=='экспортёр'


@pytest.mark.parametrize('text', ['экспортёрский союз','экспортерия','неэкспортеры','экспортёрX'])
def test_exporter_word_boundary_negatives(text):
    assert matches(text,literal('экспортёр'),use_candidate=True)==[]


@pytest.mark.parametrize('forms,canonical', [
    (['покупка','покупки','покупке','покупок'],'покупка'),
    (['продажа','продажи','продаже','продаж'],'продажа'),
    (['покупать','покупает','покупают'],'покупать'),
    (['купит','купили'],'купить'),
    (['продавать','продаёт','продают'],'продавать'),
    (['продаст'],'продать'),
    (['конвертация','конвертацию'],'конвертация'),
    (['конвертированы'],'конвертировать'),
])
def test_existing_morphology_and_lexical_roots(forms,canonical):
    for form in forms:
        assert active.normalize_text(form)==canonical
        assert candidate.normalize_text(form)==canonical
    if canonical in ('купить','продать','конвертировать'):
        other={'купить':'покупать','продать':'продавать','конвертировать':'конвертация'}[canonical]
        assert matches(forms[0],literal(other),use_candidate=True)==[]


@pytest.mark.parametrize('form,normalized', [('ставка','ставка'),('ставки','ставки'),('ставку','ставку'),
    ('ставкой','ставка'),('ставок','ставок')])
def test_ambiguous_rate_forms_stay_conservative_but_scoped_vocabulary_covers_cases(form,normalized):
    assert candidate.normalize_text(form)==normalized
    assert matches('ЦБ обсуждает '+form,FINANCIAL_RATE_RULES,use_candidate=True)==['rate']


@pytest.mark.parametrize('text', ['ставки на футбол','берег ставка','банка огурцов',
    'ставка на победу команды','ставкой выигрыша гордились'])
def test_nonfinancial_rate_meanings_do_not_match_scoped_example(text):
    assert matches(text,FINANCIAL_RATE_RULES,use_candidate=True)==[]


@pytest.mark.parametrize('text,expected', [
    ('Рубль вырос.',True),('Рубль укрепился к доллару.',True),('Рубль упал.',True),
    ('Прибыль банка выросла до 600 млрд рублей',False),
    ('Выручка компании выросла на 100 млн рублей',False),
    ('Рублей стало больше в кассе',False),('Рубльбанк вырос',False),
    ('Антирубль вырос',False),('Рубль выросший нарисован на плакате',False),
    ('Цифровой рубль вырос в популярности',False),
    ('Цифровой рубль вырос к доллару в игровой модели',False),
    ('Запущена платформа цифрового рубля',False),
    ('Цифровой рубль обсуждается. USD/RUB вырос до 90.',True),
    ('Курс USD/RUB снизился до 88 на фоне обсуждения цифрового рубля',True),
    ('Рубль вырос к доллару, цифровой рубль тестируется',True),
    ('Цифровой рубль вырос в популярности; обсуждалась пара USD/RUB',False),
    ('Прибыль выросла до 600 млрд рублей. USD/RUB неизменен',False),
    ('XUSD/RUB вырос до 90',False),('USD/RUBX вырос до 90',False),
    ('USD/RUB\nвырос до 90',False),
])
def test_original_subject_and_digital_fx_distinction(text,expected):
    for use_candidate in (False,True):
        assert bool(matches(text,FX_RULES,use_candidate=use_candidate))==expected


def test_ruble_unit_remains_normalized_and_broad_rule_is_the_problem():
    text='Прибыль банка выросла до 600 млрд рублей'
    broad=[dict(id='unsafe',keyword_rules=[[['рубль'],['вырос']]])]
    assert active.normalize_text('рублей')=='рубль'
    assert candidate.normalize_text('рублей')=='рубль'
    assert matches(text,broad)==['unsafe']
    assert matches(text,broad,use_candidate=True)==['unsafe']
    assert matches(text,FX_RULES)==[]


def test_candidate_compiler_preserves_regex_objects_and_active_v3():
    identity=active.manifest()['normalizer_id']
    compiled=compile_candidate(FX_RULES)
    assert compiled['normalizer_id']==candidate.manifest()['normalizer_id']
    assert compiled['topics'][0]['rules'][0]['include'][0][0]==FX_RULES[0]['keyword_rules'][0]['include'][0][0]
    assert active.manifest()['normalizer_id']==identity
    assert active.normalize_text('Банке России')=='Банке россия'
    with pytest.raises(ValueError,match='identity mismatch'):
        active.manifest(candidate.manifest()['normalizer_id'])
    assert json.loads(json.dumps(compiled))==compiled


def test_order_negation_identifiers_and_idempotence():
    text='Не в Банке  России; Эльвиры Набиуллиной; юаневую ликвидность.\n$RUB #Банка @user https://t.me/Банка 600 -3,2% USD/RUB M/M AI'
    output=candidate.normalize_text(text)
    assert 'Не в банк  россии' in output
    assert '$RUB #Банка @user https://t.me/Банка 600 -3,2% USD/RUB M/M AI' in output
    assert candidate.normalize_text(output)==output


@pytest.mark.parametrize('text,rules', [
    *[(form,BANK_RULES) for form in ['Банк России','Банка России','Банке России','Банку России','Банком России']],
    *[(form,YUAN_RULES) for form in ['юаневая ликвидность','юаневой ликвидности','юаневую ликвидность']],
    *[(form,FEMALE_FULL_NAME_RULES) for form in ['Эльвира Набиуллина','Эльвиры Набиуллиной','Эльвире Набиуллиной','Эльвиру Набиуллину']],
])
def test_original_predicates_fix_phrases_without_candidate_normalization(text,rules):
    current=active.normalize_text(text)
    assert matches(text,rules)
    assert active.normalize_text(text)==current


@pytest.mark.parametrize('text,rules', [
    ('банка огурцов',BANK_RULES),('Банк Россия',BANK_RULES),('Банк РоссииX',BANK_RULES),
    ('Супербанк России',BANK_RULES),('Банке\nРоссии',BANK_RULES),
    ('Юаневой сообщили',YUAN_RULES),('неюаневая ликвидность',YUAN_RULES),
    ('Эльвира Набиуллин',FEMALE_FULL_NAME_RULES),('Эльвире Набиуллине',FEMALE_FULL_NAME_RULES),
    ('Эльвира НабиуллинаX',FEMALE_FULL_NAME_RULES),
])
def test_original_predicate_boundary_negatives(text,rules):
    assert not matches(text,rules)
