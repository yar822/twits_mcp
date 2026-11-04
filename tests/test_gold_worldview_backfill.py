from test_mx_worldview_backfill import fixture
from twits_mcp.worldview_harness import load, save, digest
from twits_mcp.mx_worldview_backfill import file_hash


def test_gold_prepare_keeps_guards_refined_pilot_and_marketfeed_only(tmp_path,monkeypatch):
    from twits_mcp import gold_worldview_backfill as gold
    pilot,db=fixture(tmp_path,'GC1!')
    data=load(pilot/'inputs.json')
    data.update(channel='marketfeed',judge_uses_dedup_context=True,gold_source_guards=gold.VERSION)
    data['provenance']['asset_profile_version']='gold-usd-marketfeed-worldview-judge-v2'
    for w in data['weeks']:
        w['messages']=[r for r in w['messages'] if r['channel']=='marketfeed']
    save(pilot/'inputs.json',data)
    recipe={'input_hash':digest(data)};save(pilot/'recipe.json',recipe)
    save(pilot/'complete.json',{'summary_hash':digest(load(pilot/'summary.json')),'recipe_hash':digest(recipe)})
    save(pilot/'refined/judgments.jsonl',{'corrected':'preserved'})
    save(pilot/'pilot_artifacts.json',{'refined/judgments.jsonl':file_hash(pilot/'refined/judgments.jsonl')})
    before={str(p.relative_to(pilot)):p.read_bytes() for p in pilot.rglob('*') if p.is_file()}
    monkeypatch.setattr(gold,'annotate',lambda rows:None)
    out=tmp_path/'backfill'
    result=gold.prepare(db,pilot,out,start='2026-10-05T00:00:00Z',end='2026-10-20T00:00:00Z')
    fresh=load(out/'backfill_inputs.json')
    assert fresh['gold_source_guards']==gold.VERSION and fresh['judge_uses_dedup_context']
    assert result['input_hash']==digest(fresh)
    assert result['raw_total']==3 and result['raw_reused']==1
    assert set(result['source_coverage'])=={'marketfeed'}
    assert 'refined/judgments.jsonl' in result['preserved_pilot_files']
    assert {str(p.relative_to(pilot)):p.read_bytes() for p in pilot.rglob('*') if p.is_file()}==before


def test_gold_report_uses_corrected_pilot_and_repairs_fresh_once(tmp_path,monkeypatch):
    from twits_mcp import gold_worldview_backfill as gold
    from twits_mcp.worldview_harness import rows
    pilot=tmp_path/'pilot';fresh=tmp_path/'new_weeks'
    save(tmp_path/'backfill_manifest.json',{'pilot_root':str(pilot),'preserved_pilot_files':{}})
    raw={'id':'marketfeed:1','strength':'pending'}
    corrected={**raw,'strength':'high'}
    rows(pilot/'refined/judgments.jsonl',[corrected])
    rows(fresh/'judgments.jsonl',[{'id':'marketfeed:2','strength':'pending'}])
    calls=[]
    monkeypatch.setattr(gold,'verified',lambda *args:None)
    def repair(root,records):
        calls.append(root)
        return [{**r,'strength':'medium'} for r in records],[{'id':'marketfeed:2'}]
    monkeypatch.setattr(gold,'repair',repair)
    monkeypatch.setattr(gold,'compact',lambda records:(records,[]))
    def report(root,**kwargs):
        kept,_=kwargs['compactor']([raw,{'id':'marketfeed:2','strength':'pending'}])
        assert [r['strength'] for r in kept]==['high','medium']
        return {'ok':True}
    monkeypatch.setattr(gold,'report_cached',report)
    assert gold.report(tmp_path)=={'ok':True} and calls==[fresh]
