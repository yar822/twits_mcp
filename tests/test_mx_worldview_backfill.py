import copy
import sqlite3

import pytest

from twits_mcp.mx_worldview_backfill import prepare, verified, report, normalized_inputs
from twits_mcp.mx_worldview_pilot import source_hash
from twits_mcp.worldview_harness import load, save, digest, freeze, Policy, rows


def fixture(tmp_path,instrument='MX1!'):
    worldview_file=tmp_path/'worldview.json';save(worldview_file,{'reviewed':'frozen'})
    records=[{'id':f'{name}:{day}','channel':name,'channel_id':ch,
              'publication_time':f'2026-10-{day:02d}T12:00:00Z','text':f'Санкции новые {day}',
              'permalink':f'https://t.me/{name}/{day}'}
             for day in (5,12,19) for name,ch in [('markettwits',-1001203560567),('marketfeed',-1001263412188)]]
    worldview={'instrument':instrument,'state_as_of_utc':'2026-10-12T00:00:00Z',
               'topics':[{'id':'sanctions','hypothesis':'Access affects MX'}]}
    inputs={'instrument':instrument,'channel':'marketfeed+markettwits','worldview':worldview,
        'selection_worldview':copy.deepcopy(worldview),'criteria':{s:'Synthetic MX criteria' for s in ('selection','dedup','judge')},
        'weeks':[{'id':'2026-10-12_18','start_utc':'2026-10-12T00:00:00Z','end_exclusive_utc':'2026-10-19T00:00:00Z',
                  'messages':[r for r in records if r['publication_time'].startswith('2026-10-12')],'history':[]}],
        'provenance':{'worldview_file':str(worldview_file),'worldview_hash':source_hash(load(worldview_file))}}
    if instrument=='USDRUB':
        inputs['provenance'].update(positive_direction='USD/RUB up; ruble weaker',
                                   negative_direction='USD/RUB down; ruble stronger')
    inputs=normalized_inputs(inputs)
    pilot=tmp_path/'pilot';save(pilot/'inputs.json',inputs)
    recipe={'input_hash':digest(inputs)};save(pilot/'recipe.json',recipe);save(pilot/'summary.json',{'test':True})
    save(pilot/'complete.json',{'summary_hash':digest({'test':True}),'recipe_hash':digest(recipe)})
    db=tmp_path/'cached.sqlite3'
    with sqlite3.connect(db) as c:
        c.execute('CREATE TABLE messages(channel_id INTEGER,message_id INTEGER,message_datetime TEXT,message TEXT)')
        c.execute('CREATE TABLE sync_coverage_ranges(channel_id INTEGER,covered_from TEXT,covered_to TEXT)')
        c.executemany('INSERT INTO messages VALUES (?,?,?,?)',[(r['channel_id'],int(r['id'].split(':')[1]),r['publication_time'],r['text']) for r in records])
        c.executemany('INSERT INTO sync_coverage_ranges VALUES (?,?,?)',[
            (-1001263412188,'2026-08-01T00:00:00Z','2026-10-21T00:00:00Z'),
            (-1001203560567,'2026-08-01T00:00:00Z','2026-10-18T23:59:59Z')])
    return pilot,db


def test_cached_backfill_reuses_pilot_freezes_framework_and_exposes_channel_gap(tmp_path):
    pilot,db=fixture(tmp_path);out=tmp_path/'backfill'
    before={p.name:p.read_bytes() for p in pilot.iterdir()}
    manifest=prepare(db,pilot,out,start='2026-10-05T00:00:00Z',end='2026-10-20T00:00:00Z')
    assert manifest['raw_total']==6 and manifest['raw_new']==4 and manifest['raw_reused']==2
    assert [w['reused'] for w in manifest['weeks']]==[False,True,False]
    assert manifest['source_coverage']['markettwits']['coverage_gaps']
    assert not manifest['source_coverage']['marketfeed']['coverage_gaps']
    data=load(out/'backfill_inputs.json');freeze(data,out/'new_weeks',Policy())
    assert len(data['weeks'])==2 and data['worldview']==load(pilot/'inputs.json')['worldview']
    assert data['provenance']['worldview_application']=='retrospective_fixed'
    assert {p.name:p.read_bytes() for p in pilot.iterdir()}==before
    assert not (out/'requests').exists()
    with pytest.raises(ValueError,match='new output'):prepare(db,pilot,out,start='2026-10-05T00:00:00Z')


def test_changed_pilot_or_worldview_is_not_silently_reused(tmp_path):
    pilot,db=fixture(tmp_path)
    save(tmp_path/'worldview.json',{'reviewed':'changed'})
    with pytest.raises(ValueError,match='worldview differs'):prepare(db,pilot,tmp_path/'run',start='2026-10-05T00:00:00Z')
    save(pilot/'summary.json',{'tampered':True})
    with pytest.raises(ValueError,match='checksum'):verified(pilot)


def test_si_backfill_preserves_its_own_framework_and_does_not_accept_mx_pilot(tmp_path):
    from twits_mcp.si_worldview_backfill import prepare as prepare_si
    pilot,db=fixture(tmp_path,instrument='USDRUB')
    before={p.name:p.read_bytes() for p in pilot.iterdir()}
    out=tmp_path/'si-backfill'
    manifest=prepare_si(db,pilot,out,start='2026-10-05T00:00:00Z',end='2026-10-20T00:00:00Z')
    assert manifest['instrument']=='USDRUB' and manifest['raw_reused']==2
    data=load(out/'backfill_inputs.json');freeze(data,out/'new_weeks',Policy())
    assert data['worldview']['instrument']==data['selection_worldview']['instrument']=='USDRUB'
    assert data['criteria']==load(pilot/'inputs.json')['criteria']
    assert {p.name:p.read_bytes() for p in pilot.iterdir()}==before
    with pytest.raises(ValueError,match='input checksum'):verified(pilot)


@pytest.mark.parametrize('instrument',['MX1!','USDRUB','BTCUSD'])
def test_combined_report_preserves_pending_reused_counts_and_source_hashes(tmp_path,instrument):
    pilot,db=fixture(tmp_path,instrument=instrument);out=tmp_path/'backfill'
    prepare(db,pilot,out,start='2026-10-05T00:00:00Z',end='2026-10-19T00:00:00Z',instrument=instrument)
    source=load(out/'backfill_inputs.json')
    frozen,recipe=freeze(source,out/'new_weeks',Policy())
    assert digest(frozen)==digest(normalized_inputs(source))
    summary={'reported_cost_usd':.01,'unknown_charge_reserve_usd':0,
             'global_peak_requests_this_invocation':2,'providers':{'test':2}}
    save(out/'new_weeks/summary.json',summary)
    save(out/'new_weeks/complete.json',{'summary_hash':digest(summary),'recipe_hash':digest(recipe)})
    save(out/'new_weeks/requests/one/01.json',{'started_at_utc':'2026-10-21T10:00:00Z',
         'available_at_utc':'2026-10-21T10:00:02Z','worker_pid':123})
    save(pilot/'manual_audit.json',{'scope':'fixture'})
    for root,data in [(pilot,load(pilot/'inputs.json')),(out/'new_weeks',frozen)]:
        for week in data['weeks']:
            current=week['messages'];folder=root/'weeks'/week['id']
            rows(folder/'routes.jsonl',[{**r,'exact_text_relevance_inherited':False,'pending':False,
                 'selection':{'action':'K'}} for r in current])
            rows(folder/'dedup.jsonl',[{**r,'processing_status':'completed','novelty':'new'} for r in current])
            rows(folder/'judge.jsonl',[{**r,'suppressed_after_dedup_review':False,'strength':'high' if i==0 else 'pending',
                'pending':i!=0,'processing_status':'completed' if i==0 else 'processing_failed',
                'direction':'positive','impact_kind':'fundamental'} for i,r in enumerate(current)])
    if instrument=='USDRUB':
        from twits_mcp.si_worldview_backfill import report as report_si
        result=report_si(out)
        assert result['positive_direction']=='USD/RUB up; ruble weaker'
        assert '# SI / USD-RUB worldview' in (out/'report.md').read_text()
    elif instrument=='BTCUSD':
        from twits_mcp.btc_worldview_refine import compact
        result=report(out,instrument='BTCUSD',compactor=compact)
        assert load(out/'combined/release_duplicates.json')==[]
        assert (out/'combined/model_judgments.jsonl').exists()
        assert result['counts']['local_release_repeats']==0
    else:result=report(out)
    assert result['instrument']==instrument
    assert result['counts']['raw_messages']==4 and result['counts']['high']==2 and result['counts']['pending']==2
    assert result['counts']['judge_processing_failed']==2
    assert result['execution']['reused_pilot_new_calls']==0
    assert result['worldview_application']=='retrospective_fixed' and not result['published_to_MCP']
    assert load(out/'backfill_complete.json')['status']=='complete'


def test_btc_backfill_only_reads_marketfeed_reuses_v2_and_passes_dedup_context(tmp_path):
    from twits_mcp.btc_worldview_backfill import prepare as prepare_btc
    pilot,db=fixture(tmp_path,instrument='BTCUSD')
    data=load(pilot/'inputs.json')
    data.update(channel='marketfeed',judge_uses_dedup_context=True)
    data['provenance']['asset_profile_version']='btc-marketfeed-worldview-judge-v2'
    for w in data['weeks']:
        w['messages']=[r for r in w['messages'] if r['channel']=='marketfeed']
    save(pilot/'inputs.json',data)
    recipe={'input_hash':digest(data)};save(pilot/'recipe.json',recipe)
    summary=load(pilot/'summary.json')
    save(pilot/'complete.json',{'summary_hash':digest(summary),'recipe_hash':digest(recipe)})
    before={p.name:p.read_bytes() for p in pilot.iterdir()}
    out=tmp_path/'btc-backfill'
    result=prepare_btc(db,pilot,out,start='2026-10-05T00:00:00Z',end='2026-10-20T00:00:00Z')
    assert result['instrument']=='BTCUSD'
    assert result['raw_total']==3 and result['raw_reused']==1
    assert set(result['source_coverage'])=={'marketfeed'}
    fresh=load(out/'backfill_inputs.json')
    freeze(fresh,out/'new_weeks',Policy())
    assert fresh['judge_uses_dedup_context']
    assert all(r['channel']=='marketfeed' for w in fresh['weeks'] for r in w['history']+w['messages'])
    assert {p.name:p.read_bytes() for p in pilot.iterdir()}==before
