import copy
import hashlib
import json
from pathlib import Path

import pytest
from twits_mcp.search_normalization import manifest
from twits_mcp.message_matching_v2 import compile_rules,hits
from worldview_create import keyword_design_v1 as design

IDENTITY=manifest()['normalizer_id']


@pytest.fixture
def pack():
    rules=[{'include':[['Банк России','Bank of Russia'],['FX','валюта']]}]
    owners={'dependency:official':rules}
    cases=[]
    for language,state,text,expected in [
      ('ru','activation','Банк России покупает валюту',True),
      ('ru','opposite_or_resolution','Банк России прекратил покупать валюту',True),
      ('ru','wrong_actor_or_sense','Банк Японии покупает валюту',False),
      ('en','activation','Bank of Russia buys FX',True),
      ('en','opposite_or_resolution','Bank of Russia suspends FX purchases',True),
      ('en','wrong_actor_or_sense','Bank of Japan buys FX',False)]:
        cases.append(dict(language=language,state=state,text=text,expected=expected))
    review={'version':design.VERSION,'owners_sha256':design.digest(owners),'regex_reviews':[],
      'classes':[{'id':'official','owner':'dependency:official','branches':[0],
        'scope_groups':{'0':0},'rationale':'Actor-scoped FX operations, both policy directions.', 'cases':cases}]}
    return owners,review


def test_case_review_is_bilingual_and_state_symmetric(pack):
    owners,review=pack
    result=design.check_classes(owners,review,normalizer_id=IDENTITY)
    assert len(result['controls'])==6 and result['branches']==1


@pytest.mark.parametrize('mutation,match',[
    (lambda o,r:r.update(owners_sha256='wrong'),'bind the exact'),
    (lambda o,r:r.update(classes=[]),'Unreviewed owner'),
    (lambda o,r:r['classes'][0].update(scope_groups={}),'Every OR branch'),
    (lambda o,r:r['classes'][0].update(rationale=''),'Explain'),
    (lambda o,r:r['classes'][0]['cases'].pop(),'every configured language'),
    (lambda o,r:r['classes'][0]['cases'][0].update(expected=False),'control failed'),
    (lambda o,r:r['classes'][0].update(branches=[4]),'Unknown branch'),
    (lambda o,r:r['classes'].append(copy.deepcopy(r['classes'][0])),'Unique class'),
])
def test_incomplete_or_wrong_reviews_fail(pack,mutation,match):
    owners,review=pack;mutation(owners,review)
    with pytest.raises(ValueError,match=match):design.check_classes(owners,review,normalizer_id=IDENTITY)


def test_additional_or_branch_cannot_bypass_review(pack):
    owners,review=pack
    owners['dependency:official'].append({'include':[['rate decision']]})
    review['owners_sha256']=design.digest(owners)
    with pytest.raises(ValueError,match='Unreviewed owner'):
        design.check_classes(owners,review,normalizer_id=IDENTITY)


def test_regex_scope_cannot_replace_dependency_literal_actor(pack):
    owners,review=pack
    owners['dependency:official'][0]['include'][0]=[{'kind':'regex','pattern':r'\bRussia\b','field':'original'}]
    review['owners_sha256']=design.digest(owners)
    with pytest.raises(ValueError,match='literal actor'):
        design.check_classes(owners,review,normalizer_id=IDENTITY)


def test_every_regex_is_reviewed_on_originals(pack):
    owners,review=pack
    pattern=r'\b(?:FX|валют[ауы])\b'
    owners['dependency:official'][0]['include'][1]=[{'kind':'regex','pattern':pattern,'field':'original'}]
    review['owners_sha256']=design.digest(owners)
    with pytest.raises(ValueError,match='Unreviewed regex'):
        design.check_classes(owners,review,normalizer_id=IDENTITY)
    review['regex_reviews']=[{'pattern':pattern,'reason':'Finite original forms.',
      'positive_examples':['FX','валюта'],'negative_examples':['FXOPTION','валютный']}]
    design.check_classes(owners,review,normalizer_id=IDENTITY)
    review['regex_reviews'][0]['negative_examples']=['FX']
    with pytest.raises(ValueError,match='regex control failed'):
        design.check_classes(owners,review,normalizer_id=IDENTITY)


def test_original_predicate_preserves_ruble_subject_vs_amount_unit():
    literal=compile_rules([{'id':'bad','keyword_rules':[[['рубль'],['вырос']]]}],normalizer_id=IDENTITY)
    row=design.probe('Прибыль банка выросла до 600 млрд рублей',IDENTITY)
    assert hits(row,literal)==['bad']
    typed=compile_rules([{'id':'fx','keyword_rules':[[[{'kind':'regex','pattern':r'\bрубль\b','field':'original'}],['вырос']]]}],normalizer_id=IDENTITY)
    assert hits(row,typed)==[]
    assert hits(design.probe('РУБЛЬ вырос',IDENTITY),typed)==['fx']


def replay_fixture():
    before=[{'id':'topic','keyword_rules':[[['old']]]}]
    after=[{'id':'topic','keyword_rules':[[['old','new']]]}]
    direct=[[['USD/RUB']]]
    row={'source_id':'marketfeed:1',**design.probe('new',IDENTITY)}
    decision={'source_text_sha256':hashlib.sha256(b'new').hexdigest(),'before':[], 'after':['topic'],
      'direct_before':False,'direct_after':False,'decision':'accept_gain','reason':'Reviewed new event wording.'}
    return before,after,direct,[row],{'marketfeed:1':decision}


def test_real_gain_requires_exact_original_review():
    before,after,direct,rows,decisions=replay_fixture()
    with pytest.raises(ValueError,match='Every changed original'):
        design.compare(before,after,direct,direct,rows,normalizer_id=IDENTITY,decisions={})
    result=design.compare(before,after,direct,direct,rows,normalizer_id=IDENTITY,decisions=decisions)
    assert result['counts']['before']==0 and result['counts']['after']==1


@pytest.mark.parametrize('change',[{'source_text_sha256':'wrong'},{'decision':'accept_removal'},{'after':[]}])
def test_changed_hash_route_or_disposition_is_rejected(change):
    before,after,direct,rows,decisions=replay_fixture();decisions['marketfeed:1'].update(change)
    with pytest.raises(ValueError,match='Every changed original'):
        design.compare(before,after,direct,direct,rows,normalizer_id=IDENTITY,decisions=decisions)


def test_duplicate_ids_and_extra_reviews_fail():
    before,after,direct,rows,decisions=replay_fixture()
    with pytest.raises(ValueError,match='Unique channel'):
        design.compare(before,after,direct,direct,rows+rows,normalizer_id=IDENTITY,decisions=decisions)
    decisions['unknown']=decisions['marketfeed:1']
    with pytest.raises(ValueError,match='unknown or unchanged'):
        design.compare(before,after,direct,direct,rows,normalizer_id=IDENTITY,decisions=decisions)


def test_usdrub_catalogue_and_original_regex_controls():
    path=Path('config/worldview_construction/usdrub_v2')
    catalogue=json.loads((path/'catalogue.json').read_bytes())
    review=json.loads((path/'catalogue_review.json').read_bytes())
    owners={'dependency:'+entry['id']:entry['keyword_rules'] for entry in catalogue['entries']}
    report=design.check_classes(owners,review,normalizer_id=IDENTITY)
    assert report['classes']==13 and len(report['controls'])==78 and len(report['regex_controls'])==22


def test_scoped_profile_union_guards_and_direct_price_cases():
    path=Path('config/worldview_construction/usdrub_v2')
    catalogue=json.loads((path/'catalogue_r2.json').read_bytes())
    review=json.loads((path/'catalogue_review_r2.json').read_bytes())
    owners={'dependency:'+entry['id']:entry['keyword_rules'] for entry in catalogue['entries']}
    report=design.check_classes(owners,review,normalizer_id=IDENTITY)
    assert len(report['controls'])==82
    direct=json.loads((path/'direct_retrieval_v2.json').read_bytes())
    review=json.loads((path/'direct_review_v2.json').read_bytes())
    report=design.check_classes({'direct':direct['direct_asset_retrieval']['keyword_rules']},review,normalizer_id=IDENTITY)
    assert len(report['controls'])==17 and len(report['regex_controls'])==7


def test_background_replayed_profile_and_official_speaker_aliases():
    path=Path('config/worldview_construction/usdrub_v2')
    catalogue=json.loads((path/'catalogue_r3.json').read_bytes())
    review=json.loads((path/'catalogue_review_r3.json').read_bytes())
    report=design.check_classes({'dependency:'+e['id']:e['keyword_rules'] for e in catalogue['entries']},review,normalizer_id=IDENTITY)
    assert report['classes']==15 and len(report['controls'])==104
    entries={e['id']:e for e in catalogue['entries']}
    for key,text in [
      ('official_fx_transactions','Минфин возобновляет операции с валютой по бюджетному правилу в России'),
      ('cbr_monetary_policy','Набиуллина предупредила о жесткой ДКП'),
      ('cbr_official_guidance','Набиуллиной объяснено снижение курса рубля'),
      ('trade_balance','Профицит торгового баланса России снизился из-за сокращения экспорта'),
      ('fx_market_structure','Банк России изменил порядок расчета официального курса евро к рублю')]:
        assert hits(design.probe(text,IDENTITY),compile_rules([entries[key]],normalizer_id=IDENTITY))==[key]


def test_finite_russian_cases_include_genitive_plurals_without_suffix_noise():
    path=Path('config/worldview_construction/usdrub_v2')
    catalogue=json.loads((path/'catalogue_r4.json').read_bytes())
    review=json.loads((path/'catalogue_review_r4.json').read_bytes())
    report=design.check_classes({'dependency:'+e['id']:e['keyword_rules'] for e in catalogue['entries']},review,normalizer_id=IDENTITY)
    assert len(report['controls'])==109 and len(report['regex_controls'])==29


def test_new_pipeline_dependencies_include_mandatory_gate():
    from worldview_create import construction_v31 as runner
    closure=runner.dependencies(Path('.').resolve(),['worldview_create/construction_v31.py','worldview_create/review_acceptance_v11.py'])
    assert 'worldview_create/keyword_design_gate_v1.py' in closure
    assert 'worldview_create/keyword_design_v1.py' in closure
    assert runner.VERSION!='worldview-construction-runner-v2.9-two-source-vocabulary'


def test_both_new_acceptance_paths_call_gate_before_saving():
    for path in ('worldview_create/construction_v31.py','worldview_create/review_acceptance_v11.py'):
        text=Path(path).read_text(encoding='utf-8')
        assert 'validate_keyword_design(' in text


def test_missing_or_changed_keyword_review_blocks_acceptance(tmp_path,monkeypatch):
    from worldview_create import construction_v31 as runner,keyword_design_gate_v1 as gate
    mapping={
      'resolved_settings.json':{'asset_settings':{'construction_bindings':{'bundle':'bundle'}}},
      'bundle':{'keyword_design':{'policy_resource':'policy'}},
      'policy':{'languages':['ru','en']},
    }
    monkeypatch.setattr(runner,'verify',lambda run:None)
    monkeypatch.setattr(runner,'load',lambda path:mapping[Path(path).name])
    monkeypatch.setattr(runner,'resource',lambda run,resolved,key:Path(key))
    with pytest.raises(ValueError,match='mandatory before acceptance'):
        gate.validate(tmp_path,{},base={},dependencies=[],view={},direct={})
    p=tmp_path/'review.json';p.write_text('{}')
    with pytest.raises(ValueError,match='hash mismatch'):
        gate.validate(tmp_path,{'keyword_design_review':{'path':str(p),'sha256':'wrong'}},
                      base={},dependencies=[],view={},direct={})
