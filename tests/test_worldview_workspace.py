import copy
import json
from pathlib import Path

import pytest

from twits_mcp import worldview_store as s
from twits_mcp.worldview_timing import check_cutoff, refresh_windows, bind_windows


def document():
    return {'source_cutoff_exclusive_utc':'2026-10-12T00:00:00Z',
            'available_at_utc':'2026-10-23T00:00:00Z',
            'result':{'asset':'GD','summary':'Synthetic rates story.'},
            'evidence':{'test:1':{'id':'test:1','publication_time':'2026-10-11T23:59:59Z','text':'Synthetic evidence.'}}}


def imported(tmp_path, **kwargs):
    source=tmp_path/'source.json';s.write(source,document())
    return s.import_worldview('gold','v2',source,project=tmp_path,**kwargs)


def test_exact_boundary_is_clean_but_later_construction_not_historically_available():
    result=check_cutoff('2026-10-12T03:00:00+03:00','2026-10-12T00:00:00Z',available_at='2026-10-23T00:00:00Z')
    assert result['cutoff_check']=='passed' and not result['strict_historical_isolation']
    with pytest.raises(ValueError,match='not available'):
        check_cutoff('2026-10-12T00:00:00Z','2026-10-12T00:00:00Z',mode='as_available')
    with pytest.raises(ValueError,match='overlaps'):
        check_cutoff('2026-10-13T00:00:00Z','2026-10-12T00:00:00Z')
    assert check_cutoff('2026-10-13T00:00:00Z','2026-10-12T00:00:00Z',test_override=True)['cutoff_check']=='failed'
    with pytest.raises(ValueError,match='timezone'):
        check_cutoff('2026-10-12','2026-10-13')


def test_import_is_idempotent_and_original_unchanged(tmp_path):
    manifest=imported(tmp_path)
    original=(tmp_path/'source.json').read_bytes()
    assert imported(tmp_path)['worldview_id']==manifest['worldview_id']
    doc,checked=s.get_worldview(manifest['worldview_id'],project=tmp_path)
    assert doc==document() and checked['worldview_sha256']==s.sha(tmp_path/'source.json')
    assert (tmp_path/'source.json').read_bytes()==original
    assert len(s.list_worldviews('gold',project=tmp_path))==1
    public=s.public_worldview(manifest['worldview_id'],project=tmp_path)
    assert 'evidence' not in public['worldview'] and public['new_model_calls']==0
    assert len(s.public_worldview(manifest['worldview_id'],'evidence',project=tmp_path)['worldview']['evidence'])==1


@pytest.mark.parametrize('field,wrapped', [('stories',True),('topics',False),('drivers',False),('driver_cards',False)])
def test_evidence_supports_saved_story_layouts_without_altering_examples(tmp_path,field,wrapped):
    examples=[{'role':'example','published_at_utc':'2026-06-18T00:26:41Z',
               'lesson':'Hawkish guidance and gold weakness.','shared_observation':'gold-headline-979510'},
              {'role':'counterexample_or_limit','published_at_utc':'2026-09-16T20:11:11Z',
               'lesson':'An actual hike accompanied only a modest decline.','reported_move':{'value':-0.5,'unit':'percent'}}]
    cards=[{'id':'us_rates_treasury_yields','examples':examples}]
    d={'source_cutoff_exclusive_utc':'2026-10-12T00:00:00Z'}
    if wrapped:d['result']={field:cards}
    else:d[field]=cards
    source=tmp_path/'cards.json';s.write(source,d)
    m=s.import_worldview('gold','v3',source,project=tmp_path)
    evidence=s.public_worldview(m['worldview_id'],'evidence',project=tmp_path)
    assert evidence['worldview']['stories']==cards
    assert evidence['worldview']['stories'][0]['examples']==examples
    assert s.public_worldview(m['worldview_id'],'full',project=tmp_path)['worldview']==d
    assert s.sha(source)==m['worldview_sha256']
    assert evidence['new_model_calls']==evidence['telegram_fetches']==0


def test_tamper_detected_and_unsafe_identifiers_rejected(tmp_path):
    m=imported(tmp_path)
    base=s.root_for('create',tmp_path)/'results'/m['worldview_id']
    (base/'worldview.json').write_text('{}')
    with pytest.raises(ValueError,match='changed'):
        s.get_worldview(m['worldview_id'],project=tmp_path)
    with pytest.raises(ValueError):s.get_worldview('../bad',project=tmp_path)
    with pytest.raises(ValueError):s.list_worldviews('../gold',project=tmp_path)


def test_source_and_parent_cutoffs_are_enforced(tmp_path):
    m=imported(tmp_path)
    source=tmp_path/'child.json';child=document()
    child['source_cutoff_exclusive_utc']='2026-10-11T00:00:00Z';child['evidence']={}
    s.write(source,child)
    with pytest.raises(ValueError,match='Parent'):
        s.import_worldview('gold','v3',source,parent=m['worldview_id'],project=tmp_path)
    child=document();child['evidence']['test:1']['publication_time']='2026-10-12T00:00:00Z';s.write(source,child)
    with pytest.raises(ValueError,match='at/after'):
        s.import_worldview('gold','v3',source,project=tmp_path)


def test_judge_binding_fails_closed_without_test_override(tmp_path):
    m=imported(tmp_path)
    with pytest.raises(ValueError,match='overlaps'):
        s.bind_judgment(m['worldview_id'],'2026-08-03T00:00:00Z','2026-08-10T00:00:00Z',project=tmp_path)
    bound=s.bind_judgment(m['worldview_id'],'2026-08-03T00:00:00Z','2026-08-10T00:00:00Z',test_override=True,project=tmp_path)
    assert bound['timing']['cutoff_check']=='failed'


def test_refresh_plan_keeps_calendar_boundaries_and_exposes_missing_stale(tmp_path):
    m=imported(tmp_path)
    windows=refresh_windows('2026-10-14T12:00:00Z','2026-10-27T00:00:00Z')
    assert [w['evidence_end_exclusive_utc'] for w in windows]==[
        '2026-10-12T00:00:00Z','2026-10-19T00:00:00Z','2026-10-26T00:00:00Z']
    assert windows[0]['start_utc']=='2026-10-14T12:00:00Z'
    assert [w['status'] for w in bind_windows(windows,[m])]==['ready','stale_previous','stale_previous']
    assert bind_windows(windows,[m],mode='as_available')[0]['status']=='missing'
    assert bind_windows(windows,[])[0]['worldview_id'] is None
    with pytest.raises(ValueError,match='Ambiguous'):bind_windows(windows,[m,m])
    month=refresh_windows('2026-12-15T00:00:00Z','2027-02-03T00:00:00Z',refresh='monthly')
    assert [w['evidence_end_exclusive_utc'] for w in month]==[
        '2026-12-01T00:00:00Z','2027-01-01T00:00:00Z','2027-02-01T00:00:00Z']


def test_prompt_and_harness_version_cannot_change_in_place(tmp_path):
    harness=tmp_path/'harness.py';harness.write_text('def main(): pass\n')
    prompt=tmp_path/'prompt.txt';prompt.write_text('Synthetic instructions.')
    dependency=tmp_path/'shared.py';dependency.write_text('VALUE = 1\n')
    files={'harness.py':harness,'prompt.txt':prompt}
    base=s.freeze_version('create','v1',files,project=tmp_path,dependencies=[dependency])
    assert s.verify_version('create','v1',project=tmp_path)==base
    prompt.write_text('Changed instructions.')
    with pytest.raises(ValueError,match='different contents'):
        s.freeze_version('create','v1',files,project=tmp_path,dependencies=[dependency])
    dependency.write_text('VALUE = 2\n')
    with pytest.raises(ValueError,match='dependency changed'):
        s.verify_version('create','v1',project=tmp_path)


def test_cached_transformation_can_seal_without_a_model_recipe(tmp_path):
    harness=tmp_path/'harness.py';harness.write_text('def main(): pass\n')
    s.freeze_version('create','stories-v2',{'harness.py':harness},project=tmp_path)
    root=tmp_path/'worldview_create/results/gold/transformed';root.mkdir(parents=True)
    s.write(root/'worldview.json',document())
    m=s.seal_run('create',root,'stories-v2',project=tmp_path)
    assert m['worldview_id']=='gold/transformed'
    assert m['construction']['recipe'] is None
    assert s.get_worldview(m['worldview_id'],project=tmp_path)[0]==document()
    original=(root/'manifest.json').read_bytes()
    assert s.seal_run('create',root,'stories-v2',project=tmp_path)==m
    assert (root/'manifest.json').read_bytes()==original


def test_generic_harness_rechecks_cutoff(tmp_path):
    from twits_mcp import worldview_harness as h
    source={'instrument':'TEST','channel':'cached',
            'worldview':{'state_as_of_utc':'2026-10-12T00:00:00Z','topics':[{'id':'rates','hypothesis':'Synthetic rates.'}]},
            'criteria':{s:'Synthetic instructions.' for s in ('selection','dedup','judge')},
            'weeks':[{'id':'week','start_utc':'2026-08-03T00:00:00Z','end_exclusive_utc':'2026-08-10T00:00:00Z','messages':[]}],
            'provenance':{'worldview_timing':{'cutoff_check':'passed'}}}
    with pytest.raises(ValueError,match='overlaps'):h.freeze(source,tmp_path/'bad',h.Policy())
    source['provenance']['worldview_timing']['test_override']=True
    frozen,_=h.freeze(source,tmp_path/'test_override',h.Policy())
    assert frozen['provenance']['worldview_timing']['cutoff_check']=='failed'


def test_managed_preparation_can_continue_in_same_result_directory(tmp_path):
    from twits_mcp import worldview_harness as h
    source={'instrument':'TEST','channel':'cached',
            'worldview':{'state_as_of_utc':'2026-10-12T00:00:00Z','topics':[{'id':'rates','hypothesis':'Synthetic rates.'}]},
            'criteria':{stage:'Synthetic instructions.' for stage in ('selection','dedup','judge')},
            'weeks':[{'id':'week','start_utc':'2026-10-12T00:00:00Z','end_exclusive_utc':'2026-10-19T00:00:00Z','messages':[]}]}
    root=tmp_path/'managed';root.mkdir()
    s.write(root/'inputs.json',source);s.write(root/'manifest.json',{'kind':'judge','status':'prepared_or_processing'})
    assert h.run(source,root,None,execute=False)['LLM_calls']==0


@pytest.mark.asyncio
async def test_mcp_worldview_tools_without_listener_or_telegram(tmp_path,monkeypatch):
    from dataclasses import replace
    import importlib.util
    from twits_mcp import config
    m=imported(tmp_path)
    settings=replace(config.load_settings(),project_root=tmp_path,database_path=tmp_path/'test.sqlite3')
    monkeypatch.setattr(config,'load_settings',lambda:settings)
    def no_network(*a,**k): pytest.fail('No network allowed')
    import urllib.request
    monkeypatch.setattr(urllib.request,'urlopen',no_network)
    spec=importlib.util.spec_from_file_location('twits_mcp._worldview_workspace_test_server',s.PROJECT/'src/twits_mcp/server.py')
    server=importlib.util.module_from_spec(spec);spec.loader.exec_module(server)
    tools={t.name:t for t in await server.mcp.list_tools()}
    assert {'list_worldviews','get_worldview','list_worldview_toolkit'} <= tools.keys()
    result=await server.mcp.call_tool('list_worldviews',{'asset':'gold'})
    body=json.loads(result[0].text)
    assert body['count']==1 and body['new_model_calls']==0
    result=await server.mcp.call_tool('get_worldview',{'worldview_id':m['worldview_id'],'detail':'evidence'})
    assert json.loads(result[0].text)['worldview']['evidence']['test:1']['text']=='Synthetic evidence.'
    v3=document();v3.pop('result')
    v3['driver_cards']=[{'id':'rates','examples':[
        {'role':'example','lesson':'Hawkish guidance accompanied gold weakness.'},
        {'role':'counterexample_or_limit','lesson':'An actual hike produced only a modest decline.'}]}]
    source=tmp_path/'v3.json';s.write(source,v3)
    compact=s.import_worldview('gold','v3',source,project=tmp_path)
    result=await server.mcp.call_tool('get_worldview',{'worldview_id':compact['worldview_id'],'detail':'evidence'})
    assert json.loads(result[0].text)['worldview']['stories']==v3['driver_cards']
    (tmp_path/'config').mkdir(exist_ok=True)
    s.write(tmp_path/'config/worldview_publication.json', {'current':{'gold':{
        'worldview_id':compact['worldview_id'], 'worldview_sha256':compact['worldview_sha256']}}})
    result=await server.mcp.call_tool('get_worldview',{'asset':'gold','as_of':'2026-10-13'})
    public=json.loads(result[0].text)
    assert public['public_layout']=='worldview-topics-effects-v1'
    result=await server.mcp.call_tool('get_worldview',{'asset':'gold','as_of':'2026-10-13','construction_version':'v3'})
    dated=json.loads(result[0].text)
    assert dated['manifest']['worldview_id']==compact['worldview_id']
    assert dated['selection']['status']=='selected'
    result=await server.mcp.call_tool('get_worldview',{'asset':'gold','as_of':'2025-08-20'})
    assert json.loads(result[0].text)['selection']['status']=='no_eligible_worldview'

    assert public['worldview']['topics'][0]['topic']==v3['driver_cards'][0].get('name',v3['driver_cards'][0].get('id'))

