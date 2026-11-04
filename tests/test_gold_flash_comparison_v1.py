import json
from pathlib import Path
from research.llm_benchmarks.gold_flash_comparison_v1 import choose, stratum
from worldview_judge.unattended_config_v1 import validate
from llm_backend.execution import ExecutionConfig, build_body

def test_repeatable_stratified_selection_without_text_dependence():
    data=[]
    for index,label in enumerate(['high','medium','low','price_only','unrelated','uncertain']):
        for n in range(180):
            data.append(dict(source_id=10000+index*1000+n,status='judged',publication_time='2025-12-01',
                kind='driver_information'if index<3 else label,strength=label if index<3 else None,text='text'))
    first=choose(data)
    assert len(first)==600 and len({r['source_id']for r in first})==600
    assert [r['source_id']for r in choose(list(reversed(data)))]==[r['source_id']for r in first]
    assert sum(stratum(r)=='high'for r in first)==150

def test_flash_model_low_and_identical_payload():
    args=dict(backend='zcode_cli',provider_slug='zcode-cli',provider_response_name='Z.ai via ZCode CLI')
    messages=[dict(role='system',content='Frozen prefix'),dict(role='user',content='{"sources":[{"source_id":1,"text":"Original"}]}')]
    original=build_body(ExecutionConfig(model='GLM-5.3',**args),messages)
    flash=build_body(ExecutionConfig(model='GLM-5.3-Flash',**args),messages)
    assert flash.pop('model')=='GLM-5.3-Flash'
    original.pop('model')
    assert original==flash and flash['reasoning_effort']=='low'

def test_prepared_flash_jobs_validate_and_match_original_prefix():
    from research.llm_benchmarks.gold_flash_comparison_v1 import REVIEW,WORLD
    from worldview_judge import job
    plan=json.loads((REVIEW/'plan.json').read_bytes())
    assert sum(j['count']for j in plan['jobs'])==600
    for item in plan['jobs']:
        run=Path(item['run']);p=job.frozen_protocol(run)
        capabilities=json.loads((run/p['capabilities_path']).read_bytes())
        validate(p['effective_settings'],capabilities,p['validator_version'])
        assert (run/p['system_prefix']).read_bytes()==(WORLD/'judge_system_prompt.txt').read_bytes()
        assert p['effective_settings']['model']=='GLM-5.3-Flash'
        assert p['effective_settings']['concurrency']==2
