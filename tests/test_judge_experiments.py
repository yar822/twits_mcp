"""File workflow checks. No network, native CLI or model inference."""
import json
from pathlib import Path

import pytest

from llm_backend.profiles import CONFIG, load_profile
from twits_mcp import worldview_store as store
from twits_mcp import worldview_harness as h
from worldview_judge import experiments as ex
from worldview_judge.registry import register_review, verify_reference


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    monkeypatch.setattr(h.urllib.request,'urlopen',lambda *a,**k:pytest.fail('No network'))


def managed(tmp_path):
    p=tmp_path/'opening.json'
    store.write(p,{'source_cutoff_exclusive_utc':'2026-10-12T00:00:00Z',
                   'available_at_utc':'2026-10-13T00:00:00Z','evidence':{},'result':{}})
    world=store.import_worldview('gold','v2',p,project=tmp_path)
    code=tmp_path/'harness.py';code.write_text('def main(): pass\n')
    bundle=store.freeze_version('judge','test-v1',{'harness.py':code},project=tmp_path)
    root=tmp_path/'worldview_judge/results/gold/example'
    data=dict(instrument='TEST',channel='cached',
        worldview={'state_as_of_utc':'2026-10-12T00:00:00Z','topics':[{'id':'rates','hypothesis':'Synthetic.'}]},
        criteria={s:'Synthetic instructions' for s in ('selection','dedup','judge')},
        weeks=[{'id':'week','start_utc':'2026-10-12T00:00:00Z','end_exclusive_utc':'2026-10-19T00:00:00Z',
                'messages':[],'history':[]}])
    h.save(root/'prepared_inputs.json',data);h.save(root/'inputs.json',data)
    h.save(root/'experiment.json',dict(contract=ex.CONTRACT,run_id='gold/example',judge_version='test-v1',
        judge_bundle_sha256=store.sha(bundle/'version.json'),
        worldview={'worldview_id':world['worldview_id'],'worldview_sha256':world['worldview_sha256']},
        prepared_inputs_sha256=store.sha(root/'prepared_inputs.json'),prepared_input_digest=h.digest(data),
        sources={},parent=None,change_note='Synthetic test'))
    ex.seal(root,'test-v1',project=tmp_path)
    return root,data,bundle


def test_profiles_have_explicit_current_identity_and_cache_layout():
    for name,backend,model in [('claude_son55_low.json','claude_cli','claude-sonnet-5-5'),
        ('zcode_glm53_low.json','zcode_cli','GLM-5.3'),
        ('openrouter_deepseek_fp8.json','openrouter','deepseek/deepseek-v4.1-flash-1017')]:
        d=load_profile(CONFIG/name,backend=backend)
        assert d['model']==model and d['prompt_layout']=='fixed_system_v1'
        assert h.policy_from_json(d).backend==backend
    with pytest.raises(ValueError,match='no fallback'):
        load_profile(CONFIG/'claude_son55_low.json',backend='zcode_cli')


def test_cli_rejects_missing_profile_before_any_file_or_request(monkeypatch):
    monkeypatch.setattr('sys.argv',['judge','--input','absent.json','--output','absent','--backend','claude_cli','--execute'])
    with pytest.raises(SystemExit):h.main()


def test_managed_plan_binds_policy_input_context_and_rejects_changes(tmp_path):
    root,data,bundle=managed(tmp_path)
    policy=h.policy_from_json(load_profile(CONFIG/'claude_son55_low.json'))
    result=h.run(data,root,None,policy,execute=False)
    assert result['LLM_calls']==0
    binding=store.read(root/'execution_binding.json')
    assert binding['resolved_policy']['model']=='claude-sonnet-5-5'
    assert binding['resolved_policy']['prompt_layout']=='fixed_system_v1'
    assert binding['context_hash'] and binding['prompt_hashes']
    normalized=store.read(root/'inputs.json')
    assert h.run(normalized,root,None,policy,execute=False)==result
    with pytest.raises(ValueError,match='Frozen input/context'):
        h.run({**normalized,'channel':'changed'},root,None,policy,execute=False)
    with pytest.raises(ValueError,match='Frozen run differs'):
        h.run(normalized,root,None,h.zcode_policy(),execute=False)
    (root/'prepared_inputs.json').write_text('{}')
    with pytest.raises(ValueError,match='Prepared inputs/context'):
        ex.verify_prepared(root,normalized,project=tmp_path)


def test_reference_registration_is_idempotent_and_detects_tampering(tmp_path):
    source=tmp_path/'review.json';source.write_text('{"fact":"cached"}')
    before=source.read_bytes()
    first=register_review('gold','review',[source],['gold/source'],project=tmp_path)
    assert register_review('gold','review',[source],['gold/source'],project=tmp_path)==first
    manifest=tmp_path/'worldview_judge/results/gold/review/manifest.json'
    assert verify_reference(manifest)==first and source.read_bytes()==before
    source.write_text('{}')
    with pytest.raises(ValueError,match='Referenced artifact changed'):verify_reference(manifest)
    with pytest.raises(ValueError,match='Frozen experiment differs'):
        register_review('gold','review',[source],['gold/source'],project=tmp_path)


def test_new_bundle_pins_canonical_pool_and_refuses_code_drift(tmp_path):
    code=tmp_path/'backend.py';code.write_text('VALUE=1\n')
    harness=tmp_path/'harness.py';harness.write_text('def main(): pass\n')
    store.freeze_version('judge','fresh',{'harness.py':harness},dependencies=[code],project=tmp_path)
    code.write_text('VALUE=2\n')
    with pytest.raises(ValueError,match='dependency changed'):
        store.verify_version('judge','fresh',project=tmp_path)


def test_versioned_prepare_and_plan_with_current_gold_artifact(tmp_path,monkeypatch):
    import shutil
    from worldview_judge.maintenance import freeze_current, CURRENT_VERSION, GOLD_WORLDVIEW
    from twits_mcp.worldview_workspace import run_version
    project=Path(__file__).resolve().parents[1]
    source=project/'worldview_create/results'/GOLD_WORLDVIEW
    shutil.copytree(source,tmp_path/'worldview_create/results'/GOLD_WORLDVIEW)
    real_freeze=store.freeze_version
    def isolated_freeze(kind,version,files,**kwargs):
        return real_freeze(kind,version,files,project=tmp_path,dependencies=kwargs['dependencies'])
    monkeypatch.setattr(store,'freeze_version',isolated_freeze)
    bundle=freeze_current(project=project)
    deps=store.read(bundle/'version.json')['dependencies']
    assert str(project/'llm_backend/pool.py') in deps
    cached=tmp_path/'cached.jsonl'
    cached.write_text(json.dumps(dict(id='marketfeed:1057778',publication_time='2026-10-14T09:10:49Z',
        text='IRGC NAVY: CONTAINER SHIP SANK IN STRAIT OF HORMUZ AFTER HITTING NAVAL MINE.'))+'\n')
    output=tmp_path/'worldview_judge/results/gold/dryrun'
    run_version('judge',CURRENT_VERSION,['prepare','--headlines',str(cached),
        '--worldview-id',GOLD_WORLDVIEW,'--start','2026-10-12T00:00:00Z',
        '--end-exclusive','2026-10-19T00:00:00Z','--change-note','File-layout verification only',
        '--output',str(output)],project=tmp_path)
    before=store.sha(output/'prepared_inputs.json')
    manifest=run_version('judge',CURRENT_VERSION,['--input',str(output/'inputs.json'),
        '--output',str(output),'--policy',str(CONFIG/'claude_son55_low.json'),'--plan'],project=tmp_path)
    assert manifest['experiment']['worldview']['worldview_id']==GOLD_WORLDVIEW
    assert manifest['execution_binding']['resolved_policy']['model']=='claude-sonnet-5-5'
    assert store.sha(output/'prepared_inputs.json')==before
    assert store.read(output/'plan.json')['LLM_calls']==0
