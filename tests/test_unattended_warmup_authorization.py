from copy import deepcopy
import pytest
from worldview_judge.unattended_v4 import validate_retrospective_authorization as validate

ARGS = ('gold','2025-10-10T00:00:00Z','2025-10-20T00:00:00Z','abc','2025-10-20T00:00:00Z')
AUTH = dict(asset=ARGS[0],start_utc=ARGS[1],end_exclusive_utc=ARGS[2],worldview_sha256=ARGS[3],
            risk_accepted=True,purpose='prior_seven_day_gate_warmup',authorized_at_utc='2026-10-28T15:00:00Z')

def test_default_future_cutoff_protection_remains():
    with pytest.raises(ValueError,match='risk acceptance'):
        validate(None,*ARGS)

def test_exact_authorized_window_is_recorded_without_modification():
    assert validate(AUTH,*ARGS)==AUTH

@pytest.mark.parametrize('key,value',[('asset','oil'),('risk_accepted',False),('risk_accepted',1),
    ('start_utc','2025-10-09T00:00:00Z'),('end_exclusive_utc','2025-10-19T00:00:00Z'),
    ('worldview_sha256','other'),('purpose','anything')])
def test_authorization_cannot_be_reused_for_another_scope(key,value):
    auth=deepcopy(AUTH);auth[key]=value
    with pytest.raises(ValueError):validate(auth,*ARGS)

def test_normal_post_cutoff_job_needs_no_exception():
    assert validate(None,'gold','2025-10-20T00:00:00Z','2025-10-21T00:00:00Z','abc',ARGS[-1]) is None


def test_copied_v13_runner_finishes_initial_pass_before_failed_ids_only_corrections(tmp_path,monkeypatch):
    import importlib.util
    import json
    from pathlib import Path
    from twits_mcp import workflow_settings as settings
    from worldview_judge import unattended_v4 as job
    from worldview_judge import light_contract_v29 as contract
    import llm_backend.adapters.zcode as transport
    fixture_path=Path(__file__).with_name('test_unattended_judge_v3.py')
    spec=importlib.util.spec_from_file_location('unattended_test_helpers',fixture_path)
    helpers=importlib.util.module_from_spec(spec);spec.loader.exec_module(helpers)
    project=tmp_path/'project';project.mkdir()
    config=settings.read(job.PROJECT/settings.ACTIVE)
    for entry in config['resources'].values():
        source=job.PROJECT/entry['path'];target=project/entry['path']
        target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(source.read_bytes())
    settings.promote(config,instrument='gold',reason='Offline v1.3 fixture',project=project)
    sources=project/'sources.jsonl'
    job.write_rows(sources,[dict(source_id=i,text=f'Fed announcement {i}',publication_time='2025-10-20T12:00:00Z')for i in range(1,22)])
    run=project/'run'
    job.prepare(run,'gold',sources,'2025-10-20T00:00:00Z','2025-10-21T00:00:00Z',project=project)
    def behavior(batch,phase,index):
        output=[helpers.judgment(s)for s in batch]
        if index==1:output[-1]['source_id']=999999
        return dict(rows=output)
    fake=helpers.FakeTransport(behavior)
    monkeypatch.setattr(transport,'ZCodeCLI',lambda **kwargs:fake)
    key=project/'dummy.txt';key.write_text('offline_dummy_key_0123456789')
    result=job.run_engine(run,key_file=key,contract=contract)
    assert result['accepted']==21 and result['pending']==0
    assert [c['phase']for c in fake.calls]==['initial','initial','correction']
    assert [s['source_id']for s in fake.calls[-1]['sources']]==[20]
    assert json.loads((run/'FINAL_AUDIT.json').read_text())['status']=='passed'
