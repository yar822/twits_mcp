from copy import deepcopy

from twits_mcp.nq_significance_pilot import SAMPLE, release_signature, validate


def fixture():
    t={'id':'T01','text':'NVIDIA reduces credit guarantee from $250B to under $120B.',
       'publication_time':'2026-08-14T23:32:16Z','is_digest':False,
       'earlier':[{'key':'E01','headline_id':'-1001263412188:1',
                   'publication_time':'2026-08-14T23:30:00Z','text':'NVIDIA cuts guarantee.'}]}
    r={'id':'T01','nq_significance':'high','mechanism':'funding_supply','scope':'major_constituent',
       'change_test':'consequential_action','significance_reason':'Reduced contingent credit exposure',
       'evidence':'under $120B','freshness':'material_update',
       'new_delta':'NVIDIA reduces credit guarantee from $250B to under $120B.',
       'prior_refs':['E01'],'freshness_reason':'Adds the changed guarantee amount'}
    return {'targets':[t]}, {'results':[r]}


def test_only_forty_unique_predeclared_targets():
    assert len(SAMPLE)==len(set(SAMPLE))==40


def test_valid_significance_preserves_exact_new_fact_and_prior_id():
    p,r=fixture();v,e=validate(r,p)
    assert not e and v['T01']['nq_significance']=='high'
    assert v['T01']['related_prior_ids']==['-1001263412188:1']
    assert 'id' not in v['T01']
    assert v['T01']['news_clock_at']==p['targets'][0]['publication_time']


def test_future_foreign_and_current_references_are_rejected():
    for ref in ['E99','T01','T02']:
        p,r=fixture();r['results'][0]['prior_refs']=[ref]
        v,e=validate(r,p)
        assert not v and 'reference' in e['T01'].lower()
    p,r=fixture();p['targets'][0]['earlier'][0]['publication_time']='2026-08-15T00:00:00Z'
    assert 'Future' in validate(r,p)[1]['T01']


def test_high_regional_or_tentative_gate_conflicts_stay_validation_pending():
    for field,value in [('scope','regional'),('change_test','routine_or_tentative'),('mechanism','unclear')]:
        p,r=fixture();r['results'][0][field]=value
        assert 'conflicts' in validate(r,p)[1]['T01']


def test_digest_cannot_restart_first_report_clock():
    p,r=fixture();p['targets'][0]['is_digest']=True;r['results'][0]['freshness']='new'
    assert 'Digest' in validate(r,p)[1]['T01']
    r['results'][0].update(freshness='repeat',new_delta='')
    assert not validate(r,p)[1]
    assert validate(r,p)[0]['T01']['news_clock_at'] is None


def test_fabricated_quote_missing_comparison_and_duplicate_rows_rejected():
    p,r=fixture();r['results'][0]['new_delta']='NVIDIA doubled all commitments.'
    assert 'exact' in validate(r,p)[1]['T01']
    p,r=fixture();r['results'][0]['prior_refs']=[]
    assert 'earlier' in validate(r,p)[1]['T01']
    p,r=fixture();r['results'].append(deepcopy(r['results'][0]))
    assert 'duplicate' in validate(r,p)[1]['T01']


def test_release_aliases_match_but_keep_components_separate():
    a=release_signature('US JULY ISM FACTORY INDEX AT FOUR-YEAR HIGH OF 55.6, EST 53.9')
    b=release_signature('US ISM MANUFACTURING PMI ACTUAL 55.6 FORECAST 53.9')
    assert a==b
    assert release_signature('US ISM MFG PRICES PAID ACTUAL 71.1')!=a
    assert release_signature('US ISM SERVICES PMI')!=a


async def test_exports_keep_all_forty_original_ids(tmp_path,monkeypatch):
    import json
    from types import SimpleNamespace
    import twits_mcp.nq_significance_pilot as pilot
    p,r=fixture();payloads=[];targets=[]
    for batch in range(2):
        current=[]
        for j in range(20):
            source_id=f'-1001263412188:{batch*20+j}'
            t={**deepcopy(p['targets'][0]),'id':f'T{j+1:02}','headline_id':source_id,'repost_stats_asof':{}}
            current.append(t)
            targets.append({'id':source_id,'publication_time':t['publication_time'],'text':t['text'],
                            'permalink':'url','event_id':'original'})
        payloads.append({'targets':current})
    frozen={'payloads':payloads,'targets':targets,'input_hash':'test'}
    monkeypatch.setattr(pilot,'freeze',lambda _:frozen)
    class FakeJudge:
        def __init__(self,*a,**k):
            self.budget=SimpleNamespace(cost=0,reserved=0);self.new_calls=self.new_cost=0
        def call(self,payload,phase):
            return {'results':[{**r['results'][0],'id':t['id']} for t in payload['targets']]},{'classification_available_at':'2026-10-20T00:00:00Z'},'cache-key'
    monkeypatch.setattr(pilot,'Judge',FakeJudge)
    await pilot.run(tmp_path,None,True)
    rows=[json.loads(line) for line in (tmp_path/'decisions.jsonl').read_text().splitlines()]
    assert len({row['id'] for row in rows})==40
    assert {row['id'] for row in rows}=={row['id'] for row in targets}
