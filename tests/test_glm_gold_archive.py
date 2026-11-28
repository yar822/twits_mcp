from tests.asset_reader_test_support import preserved_asset_tool
"""Finite cached snapshot tests; never start a server or invoke a model."""
import importlib.util
import json
from collections import Counter
from dataclasses import replace
from pathlib import Path

import pytest

from twits_mcp import worldview_harness as h
from twits_mcp.config import load_settings
from twits_mcp.glm_gold_archive import GlmGoldArchive, publish, VIEW
from twits_mcp.worldview_archive import sha
from twits_mcp.worldview_archive import jsonbytes
from twits_mcp.gold_v22_reconcile import reconcile, REVIEW_VERSION

ROOT = Path(__file__).resolve().parents[1]
PERIOD = dict(start='2026-08-03T00:00:00Z',end='2026-08-04T00:00:00Z')


def cached_high_review(output):
    _,rows,_,_,_,sid,_,_=GlmGoldArchive(output).load()
    high=next(r for r in rows if r['strength']=='high')
    own=high['source_messages'][0]
    return dict(version=REVIEW_VERSION,review_scope='all_high',source_snapshot_id=sid,
        review_available_at_utc='2026-10-24T00:00:00Z',reviews=[dict(
            unit_id=high['id'],source_unit_hash=sha(jsonbytes(high)),novelty='new',novelty_status='validated',
            baseline_status='cached_source_review',refreshes_driver_state=True,canonical_event_id=high['id'],
            novelty_detail='new_driver_change',reason='Test cached episode',confidence='moderate',
            evidence=[dict(source_id=own['id'],publication_time=own['publication_time'],text=own['text'],role='fact')])])


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    monkeypatch.setattr(h.urllib.request,'urlopen',lambda *a,**kw:pytest.fail('No provider requests'))
    monkeypatch.delenv('GOLD_GLM53_LOW_DATASET',raising=False)


def setup(tmp_path):
    source=tmp_path/'source';output=tmp_path/'worldview_output/gold_v2_glm53_low'
    rows=[];targets=[]
    for i,level in enumerate(('high','medium','low','pending','pending','pending')):
        ident='event:speech' if i==0 else 'marketfeed:'+str(i+2)
        at=f'2026-08-03T12:0{i+1}:00Z'
        target=dict(source_id=ident,at=at,text='Cached source '+str(i))
        members=[dict(id=ident,at=at,text=target['text'])]
        if i==0:
            members=[dict(id='marketfeed:1',at='2026-08-03T12:00:00Z',text='First fragment'),
                     dict(id='marketfeed:2',at=at,text='Second fragment')]
            target['event_packet']=dict(members=members)
        targets.append(target)
        rows.append(dict(id=ident,publication_time=at,text=target['text'],strength='high' if i==5 else level,
            effective_classification=level,pending=level=='pending',model='GLM-5.3',backend='zcode_cli',
            reasoning_effort='low',run_version=VIEW,source_ids=[m['id'] for m in members],
            classification_available_at_utc=None if i==4 else '2026-10-23T08:00:00Z',
            classification_context_cutoff_utc='2026-10-12T00:00:00Z',prompt_version='judge-v4',prompt_hash='prompt',
            processing_status='processing_failed' if i==4 else 'completed',processing_error='Invalid schema' if i==4 else None,
            freshness_pending=i==5,pending_category=('response_or_schema_validation_failure' if i==4 else
                'freshness_uncertainty' if i==5 else 'semantic_or_novelty_uncertainty') if level=='pending' else None))
    opening=dict(state_as_of_utc='2026-10-12T00:00:00Z',topics=[])
    inputs=dict(data=dict(worldview=opening),payload=dict(targets=targets))
    h.save(source/'inputs.json',inputs)
    (source/'judge_prompt.txt').write_text('Frozen prompt',encoding='utf8')
    h.save(source/'manifest.json',dict(version=VIEW,input_hash=h.digest(inputs),prompt_hash=h.digest('Frozen prompt'),
        protocol_version='judge-v4',start_utc=PERIOD['start'],end_exclusive_utc=PERIOD['end'],latest_cached_headline_utc=rows[-1]['publication_time']))
    status='completed_main_and_failed_only_review'
    h.save(source/'execution.json',dict(status=status))
    h.save(source/'summary.json',dict(status=status,counts=dict(Counter(r['effective_classification'] for r in rows))))
    h.rows(source/'judgments.jsonl',rows)
    h.rows(source/'upstream_pending.jsonl',[dict(id='marketfeed:99',publication_time=rows[0]['publication_time'],text='Unresolved selection')])
    h.rows(source/'high_events.jsonl',[dict(event_id='speech',identity_basis='cached provisional identity',
        fundamentals=[rows[0]],market_reactions=[],other=[])])
    failed=dict(errors={'0':'Invalid schema'},task=dict(source_ids={'0':rows[4]['id']}),
                validation_available_at_utc='2026-10-23T08:01:00Z',task_hash='failure')
    failed['outcome_hash']=h.digest(failed)
    h.save(source/'run/batches/failure/review.json',failed)
    h.save(source/'artifact_hashes.json',{n:sha((source/n).read_bytes()) for n in ('summary.json','judgments.jsonl')})
    publish(source,output)
    return source,output


def test_thresholds_explicit_pending_and_packet_clock(tmp_path):
    _,out=setup(tmp_path);reader=GlmGoldArchive(out)
    for level,total in [('high',1),('medium',2),('low',3)]:
        q=reader.query(**PERIOD,classification=level)
        assert q['view']==VIEW and q['total_count']==total
        assert len(q['review_pending'])==3 and all(r['classification'] is None for r in q['review_pending'])
        assert q['upstream_pending_summary']['total']==1
        assert q['judgment_pending_summary']['categories']['freshness_uncertainty']==1
        assert q['judgment_pending_summary']['freshness_unresolved']==1
        failed=next(r for r in q['review_pending'] if r['processing_status']=='processing_failed')
        assert failed['classification_available_at_utc'] is None
        assert failed['processing_failure_available_at_utc']=='2026-10-23T08:01:00Z'
        assert q['sync']['fetched']==q['worldview_summary']['new_api_calls']==0
        assert not q['worldview_summary']['complete']
    assert reader.query(start='2026-08-03T12:00:00Z',end='2026-08-03T12:00:59Z')['count']==0
    q=reader.query(start='2026-08-03T15:01:00+03:00',end='2026-08-03T15:01:00+03:00')
    assert q['count']==1 and q['messages'][0]['judgment_unit']=='event_group'
    assert q['messages'][0]['source_messages'][0]['publication_time']=='2026-08-03T12:00:00Z'
    assert q['messages'][0]['refreshes_driver_state'] is False


def test_pagination_integrity_coverage_and_no_overwrite(tmp_path):
    source,out=setup(tmp_path);reader=GlmGoldArchive(out)
    first=reader.query(**PERIOD,classification='low',limit=2)
    second=reader.query(**PERIOD,classification='low',limit=2,cursor=first['next_cursor'])
    assert first['count']==2 and second['count']==1 and not second['has_more']
    assert not {r['id'] for r in first['messages']} & {r['id'] for r in second['messages']}
    with pytest.raises(ValueError,match='cursor'):
        reader.query(**PERIOD,classification='high',limit=2,cursor=first['next_cursor'])
    assert isinstance(reader.query(**PERIOD,format='text')['messages'][0],str)
    assert not reader.query(start='2026-08-01',end='2026-08-10')['worldview_summary']['coverage_complete']
    absent=tmp_path/'absent'
    with pytest.raises(ValueError,match='unavailable'):GlmGoldArchive(absent).query()
    h.save(absent/'manifest.json',dict(version='another-view'))
    with pytest.raises(ValueError,match='overwrite'):publish(source,absent)
    manifest=h.load(out/'manifest.json')
    (out/manifest['snapshot_id']/'decisions.jsonl').write_text('tampered')
    with pytest.raises(ValueError,match='integrity'):GlmGoldArchive(out).query()
    (source/'judgments.jsonl').write_text('tampered')
    with pytest.raises(ValueError,match='hash mismatch'):publish(source,tmp_path/'other')


async def test_mcp_schema_dispatch_without_server(tmp_path,monkeypatch):
    import twits_mcp.config as config
    setup(tmp_path)
    settings=replace(load_settings(ROOT/'config.yaml'),project_root=tmp_path,database_path=tmp_path/'test.sqlite3')
    monkeypatch.setattr(config,'load_settings',lambda:settings)
    spec=importlib.util.spec_from_file_location('twits_mcp._glm_test_server',ROOT/'src/twits_mcp/server.py')
    server=importlib.util.module_from_spec(spec);spec.loader.exec_module(server)
    class NoSync:
        async def ensure_range(self,*a,**kw):pytest.fail('No Telegram sync')
    for service in server.services.values():service.synchronizer=NoSync()
    asset_tool = await preserved_asset_tool(server)
    schema = asset_tool.inputSchema
    assert VIEW in schema['properties']['view']['enum']
    for channel in (None,'all','marketfeed'):
        result=await asset_tool.call_tool('asset_twits',dict(instrument='COMEX:GC1!',view=VIEW,
            channel=channel,format='structured',**PERIOD))
        q=json.loads(result[0].text)
        assert q['total_count']==1 and q['judgment_pending_summary']['total']==3
    with pytest.raises(ValueError,match='GC1!'):
        await server.services['marketfeed'].asset_twits('NQ1!',view=VIEW)
    with pytest.raises(ValueError,match='marketfeed'):
        await server.services['markettwits'].asset_twits('GC1!',view=VIEW,channel='markettwits')
    with pytest.raises(ValueError,match='legacy'):
        await server.services['marketfeed'].asset_twits('GC1!',view=VIEW,min_relevance='direct')


def test_high_novelty_review_preserves_lower_and_failed_judgments(tmp_path):
    _,out=setup(tmp_path)
    _,before,_,_,_,sid,_,_=GlmGoldArchive(out).load()
    review=cached_high_review(out);path=tmp_path/'review.json';h.save(path,review)
    result=reconcile(out,path,GlmGoldArchive)
    assert result['source_snapshot_id']==sid
    reader=GlmGoldArchive(out)
    _,after,_,_,_,_,_,_=reader.load()
    for old,new in zip(before,after):
        if old['strength']!='high':assert old==new
        for key in ('direction','classification','classification_available_at_utc','publication_time',
                    'processing_failure_available_at_utc','source_messages','pending_category'):
            assert old.get(key)==new.get(key)
    q=reader.query(**PERIOD)
    assert q['novelty_summary']['validated']==1 and q['novelty_summary']['state_refresh_eligible']==1
    assert q['judgment_pending_summary']['total']==3
    assert any(r['classification_available_at_utc'] is None for r in q['review_pending'])
    assert 'Cached source novelty review' in q['worldview_summary']['interpretation']
    assert h.load(out/'manifest.json')['version']=='gold-glm53-low-export-v1'
    meta,rows,upstream,opening,events,_,_,_=reader.load()
    assert 'novelty_reconciliation' in meta and 'reconciliation' not in meta
    # Emulate the pre-review running reader: no all-row reconciliation contract
    # is activated by this additive High-only key, even for failed judgments.
    from twits_mcp import worldview_v22_archive as grouped
    import copy
    checked=copy.deepcopy(rows)
    for row in checked:
        if not row.get('classification_available_at_utc'):
            row['classification_available_at_utc']=row['processing_failure_available_at_utc']
    grouped.validate({**meta,'view':grouped.VIEW,'version':grouped.VERSION},checked,upstream,opening,events)


@pytest.mark.parametrize('bad', ['missing_high','extra_low','future_evidence'])
def test_high_only_review_binding_and_future_guards(tmp_path,bad):
    _,out=setup(tmp_path);review=cached_high_review(out)
    sid=review['source_snapshot_id']
    if bad=='missing_high':review['reviews']=[]
    if bad=='extra_low':review['reviews'].append({**review['reviews'][0],'unit_id':'marketfeed:4'})
    if bad=='future_evidence':review['reviews'][0]['evidence'][0]['publication_time']='2026-08-04T00:00:00Z'
    path=tmp_path/'review.json';h.save(path,review)
    with pytest.raises(ValueError):reconcile(out,path,GlmGoldArchive)
    assert h.load(out/'manifest.json')['snapshot_id']==sid
