from twits_mcp.gold_worldview_rules import facts, annotate, category, validate, repair_representation
from twits_mcp.worldview_harness import Week, make_tasks, Policy

ANNUAL='U.S. CPI: +3.7% YEAR-OVER-YEAR (EST. +3.6%)\nU.S. CORE CPI: +2.6% YEAR-OVER-YEAR (EST. +2.5%)'
FULL='US CPI (SEPT.) CORE: M/M: 0.3% (EXP. 0.2%, PREV. 0.3%) Y/Y: 2.6% (EXP. 2.5%, PREV. 2.4%) HEADLINE M/M: 0.6% (EXP. 0.6%, PREV. 0.4%) Y/Y: 3.7% (EXP. 3.6%, PREV. 3.4%)'


def payload(current, prior=ANNUAL):
    return {'worldview':{'topics':[{'id':'iran_conflict_inflation_rates'}]},
            'targets':[{'i':0,'text':current,'earlier':[{'i':0,'text':prior}]}]}


def verdict(**kw):
    return {'strength':'high','novelty':'new','relation':'supports','topic':'iran_conflict_inflation_rates',
            'impact_kind':'fundamental','prior_aliases':[],**kw}


def test_annual_source_does_not_prove_new_monthly_components_repeat():
    a=facts(ANNUAL);b=facts(FULL)
    assert a['headline:yoy:actual']=='3.7' and a['core:yoy:forecast']=='2.5'
    assert 'core:mom:actual' not in a and b['core:mom:actual']=='0.3'
    assert validate('dedup',{0:{'novelty':'repeat','prior_alias':0}},payload(FULL))
    assert validate('judge',{0:verdict(novelty='repeat',prior_aliases=[0])},payload(FULL))
    assert not validate('judge',{0:verdict(novelty='update',prior_aliases=[0])},payload(FULL))
    assert not validate('dedup',{0:{'novelty':'repeat','prior_alias':0}},payload(FULL,FULL))


def test_remainder_forecast_and_relation_guards_do_not_rewrite_labels():
    remainder='IEA MEMBERS TO RELEASE 100M MORE BARRELS TO COMPLETE 430M TOTAL'
    assert category(remainder)=='existing_release_remainder'
    assert validate('judge',{0:verdict()},payload(remainder))
    assert not validate('judge',{0:verdict(strength='medium')},payload(remainder))
    assert category('IEA FAST-TRACKS RELEASE OF OUTSTANDING 100M BBL') is None
    forecast='CITIGROUP EXPECTS A RATE HIKE VS ITS PRIOR FORECAST OF NO CHANGE'
    assert category(forecast)=='analyst_forecast_context'
    assert validate('judge',{0:verdict()},payload(forecast))
    assert not validate('judge',{0:verdict(strength='low')},payload(forecast))
    row=verdict(relation='challenges')
    assert validate('judge',{0:row},payload('Oil facilities evacuated following missile attacks','Earlier attack report'))
    assert row['relation']=='challenges'  # Error feedback only, never forced supports.
    assert not validate('judge',{0:verdict(relation='unchanged')},payload('Missile attack'))
    assert not validate('judge',{0:row},payload('GOLD ROSE AFTER YIELDS INCREASED','Earlier attack report'))


def test_component_hints_only_use_own_earlier_aliases():
    records=[{'id':f'marketfeed:{i}','publication_time':f'2026-10-14T12:30:{i:02d}Z','text':text,'earlier_ids':[]}
             for i,text in [(1,ANNUAL),(2,FULL)]]
    annotate(records)
    hint=records[1]['source_hints']
    assert 'core:mom:actual' in hint['new_or_changed_fields']
    assert records[1]['earlier_ids'][0]=='marketfeed:1'
    week=Week({'id':'week','start_utc':'2026-10-12T00:00:00Z','end_exclusive_utc':'2026-10-19T00:00:00Z',
               'history':[],'messages':records})
    data={'worldview':{'topics':[{'id':'rates','hypothesis':'Rates affect gold'}]},'gold_source_guards':True}
    task=make_tasks(week,'judge','main',[records[1]],data,Policy())[0]
    wire=task.payload['targets'][0]['source_hints']['earlier_release_facts']
    assert list(wire)==['0'] and wire['0']['headline:yoy:actual']=='3.7'


def test_cached_format_repair_never_guesses_references_or_changes_words():
    text='CORE:\nM/M: 0.3% (EXP. 0.2%)\nY/Y: 2.6% (EXP. 2.5%)'
    raw={'r':[{'i':0,'s':'H','p':['0','17','w0'],'e':text.replace('\n',' ')}]}
    p=payload(text)
    fixed,changes=repair_representation('judge',raw,p)
    assert fixed['r'][0]['p']==[0,'17','w0']
    assert fixed['r'][0]['e']==text and raw['r'][0]['e']!=text
    assert changes[0]
    raw['r'][0]['e']='CORE M/M 0.4% unexpected'
    fixed,_=repair_representation('judge',raw,p)
    assert fixed['r'][0]['e']=='CORE M/M 0.4% unexpected'
    long='US CPI MOM '+('ACTUAL 0.3% FORECAST 0.2% '*10)
    fixed,_=repair_representation('judge',{'r':[{'i':0,'s':'H','p':[],'e':long}]},payload(long))
    assert fixed['r'][0]['e'] in long and len(fixed['r'][0]['e'])<=140


def test_cached_recovery_is_source_bound_and_availability_not_backdated(tmp_path):
    from twits_mcp.gold_cached_repair import repair
    from twits_mcp.worldview_harness import save
    from twits_mcp.storage import parse_utc
    text='US CORE CPI\nMOM ACTUAL 0.3% (FORECAST 0.2%, PREVIOUS 0.3%)'
    p=payload(text,'US CPI YOY ACTUAL 3.7% (FORECAST 3.6%)')
    p['worldview']['topics'][0]['id']='dollar_and_yields'
    p['targets'][0]['at']='2026-10-14T12:30:38Z'
    p['targets'][0]['earlier'][0]['at']='2026-10-14T12:30:37Z'
    save(tmp_path/'inputs.json',{'instrument':'GC1!','gold_source_guards':True,
        'worldview':{'state_as_of_utc':'2026-10-12T00:00:00Z'}})
    save(tmp_path/'recipe.json',{'protocol_version':'test','prompt_hashes':{'judge':'hash'}})
    task={'payload':p,'source_ids':{'0':'marketfeed:2'},'prior_ids':{'0':{'0':'marketfeed:1'}}}
    save(tmp_path/'batches/task/review.json',{'task':task,'model':'cached-model',
        'available_at_utc':'2026-10-21T12:00:00Z','validation_available_at_utc':'2026-10-21T12:00:01Z'})
    save(tmp_path/'requests/task/01.json',{'available_at_utc':'2026-10-21T12:00:00Z',
        'raw':{'r':[{'i':0,'s':'H','t':0,'d':'N','r':'S','k':'F','n':'U','c':'R','p':['0'],
                     'why':'New core monthly print beats expectation','e':text.replace('\n',' ')}]}})
    original={'id':'marketfeed:2','text':text,'publication_time':'2026-10-14T12:30:38Z',
              'strength':'pending','pending':True,'processing_status':'processing_failed',
              'processing_error':{'task_hash':'task','phase':'review','error':'Invalid earlier references'}}
    fixed,repairs=repair(tmp_path,[original])
    assert fixed[0]['strength']=='high' and fixed[0]['novelty']=='update'
    assert fixed[0]['prior_ids']==['marketfeed:1'] and fixed[0]['evidence']==text
    assert parse_utc(fixed[0]['classification_available_at_utc'])>=parse_utc('2026-10-21T12:00:01Z')
    assert original['pending'] and original['processing_status']=='processing_failed'
    again,_=repair(tmp_path,[original])
    assert again[0]['classification_available_at_utc']==fixed[0]['classification_available_at_utc']
