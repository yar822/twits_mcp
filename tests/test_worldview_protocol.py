import pytest

from twits_mcp import worldview_protocol as p


def payload():
    return {'worldview':{'topics':[{'id':'synthetic_driver'}]},'earlier_evidence_updates':[],
        'targets':[{'i':0,'at':'2026-01-02T00:00:00Z','text':'synthetic fact changed',
            'earlier':[{'i':0,'at':'2026-01-01T00:00:00Z','text':'synthetic fact'}]}]}


def high():
    return {'i':0,'s':'H','t':0,'d':'U','r':'C','k':'F','n':'U','c':'U','p':[0],
            'e':'synthetic fact changed','why':'Synthetic changed fact'}


def test_high_keeps_materiality_direction_credibility_and_relation_separate():
    good,errors=p.decode('judge',{'r':[high()]},payload())
    assert not errors
    assert good[0]['strength']=='high' and good[0]['direction']=='unclear'
    assert good[0]['claim_status']=='unconfirmed' and good[0]['relation']=='challenges'
    assert good[0]['impact_kind']=='fundamental'


@pytest.mark.parametrize('change',[
    {'n':'R'},{'n':'Q'},{'k':'C'},{'t':-2},{'p':['historical-worldview-id']},
    {'p':[True]},{'p':[]},{'e':'paraphrased quote'},{'why':'x'*121},
])
def test_invalid_high_or_unverifiable_citation_is_failed_not_forced_low(change):
    good,errors=p.decode('judge',{'r':[{**high(),**change}]},payload())
    assert not good and 0 in errors


def test_future_references_rejected_in_both_novelty_and_judgment():
    data=payload();data['targets'][0]['earlier'][0]['at']='2026-01-03T00:00:00Z'
    assert p.decode('judge',{'r':[high()]},data)[1][0]=='Future earlier reference'
    assert p.decode('dedup',{'r':[{'i':0,'n':'U','p':0}]},data)[1][0]=='Future earlier reference'


def test_repeat_proof_only_for_repeat_and_successful_uncertainty_is_not_error():
    raw={'r':[{'i':0,'n':'R','p':0,'q':['synthetic fact','synthetic fact']}]}
    good,errors=p.decode('dedup',raw,payload())
    assert not errors and good[0]['novelty']=='repeat'
    raw['r'][0]['q'][0]='invented'
    assert p.decode('dedup',raw,payload())[1]
    good,errors=p.decode('dedup',{'r':[{'i':0,'n':'Q','p':None}]},payload())
    assert not errors and good[0]['novelty']=='uncertain'


def test_short_low_output_does_not_require_explanations_or_quotes():
    low={'i':0,'s':'L','t':0,'d':'U','r':'U','k':'C','n':'N','c':'R','p':[]}
    good,errors=p.decode('judge',{'r':[low]},payload())
    assert not errors and not good[0]['reason'] and not good[0]['evidence']
    assert p.decode('judge',{'r':[{**low,'why':'Unnecessary analysis'}]},payload())[1]


def test_short_topic_codes_expand_locally_and_extra_analysis_is_rejected():
    good,errors=p.decode('selection',{'r':[{'i':0,'a':'K','t':[0]}]},payload())
    assert not errors and good[0]['topics']==['synthetic_driver']
    assert p.decode('selection',{'r':[{'i':0,'a':'K','t':[0],'why':'Unnecessary'}]},payload())[1]
    good,errors=p.decode('selection',{'r':[{'i':0,'a':'Q','t':[-1],'why':'Uncertain scope'}]},payload())
    assert not errors and good[0]['action']=='Q'
