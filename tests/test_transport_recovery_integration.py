import importlib.util
import json
from pathlib import Path

import pytest

from llm_backend.files import save,now
from twits_mcp import workflow_settings as settings
from worldview_judge import unattended_v6 as job
from worldview_judge.transport_recovery_v1 import supervise


@pytest.fixture
def project(tmp_path):
    root=tmp_path/'project';root.mkdir()
    config=json.loads((job.PROJECT/'research/reviews/gold/transport_recovery_supervisor_20261101_v1/settings_candidate.json').read_text())
    for entry in config['resources'].values():
        p=root/entry['path'];p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes((job.PROJECT/entry['path']).read_bytes())
        entry['sha256']=settings.digest(p.read_bytes())
    settings.promote(config,instrument='gold',reason='Offline recovering runner fixture',project=root)
    return root


def test_native_presend_failure_is_reconciled_before_new_model_attempt(project,monkeypatch):
    source=project/'sources.jsonl'
    job.write_rows(source,[dict(source_id=i,text=f'Gold event{i}',publication_time='2025-10-20T12:00:00Z')for i in range(1,22)])
    run=project/'run';job.prepare(run,'gold',source,'2025-10-20T00:00:00Z','2025-10-21T00:00:00Z',project=project)
    p=Path(__file__).with_name('test_unattended_judge_v3.py')
    spec=importlib.util.spec_from_file_location('recovering_fake_helpers',p);helpers=importlib.util.module_from_spec(spec);spec.loader.exec_module(helpers)
    normal=helpers.FakeTransport(lambda *args:{})
    attempts=[]
    def transport(execution):
        attempts.append(1)
        if len(attempts)>1:return normal(execution)
        body,provider,key,output,timeout,reserve,context=execution
        folder=Path(output).with_suffix('');folder.mkdir(parents=True)
        (folder/'response_text.txt').write_text('')
        save(folder/'response_metadata.json',dict(stop_reason=None))
        (folder/'audit.jsonl').write_text('\n'.join(json.dumps(e)for e in[
            dict(event='guard_installed'),dict(event='model_request'),dict(event='transport_error',safePreSend=True)])+'\n')
        (folder/'stderr.redacted.txt').write_text('pre-TLS ECONNRESET')
        return dict(raw=None,http_status=None,code=None,transport_exhausted=True,timed_out=False,
            delivery_status='not_sent',transport_error_code='ECONNRESET',connection_attempts=1,
            inference_requests=1,available_at_utc=now(),fatal_backend=True)
    import llm_backend.adapters.zcode as adapter
    monkeypatch.setattr(adapter,'ZCodeCLI',lambda **kwargs:transport)
    key=project/'dummy.txt';key.write_text('offline_dummy_key_0123456789')
    recoveries=[]
    def recover(*args,**kwargs):recoveries.append(1);return dict(status='recovered')
    result=supervise(run,key,job.run_engine,job.verify,recover=recover)
    assert result['accepted']==21 and result['pending']==0 and result['status']=='completed'
    assert len(recoveries)==1 and len(attempts)==3
    assert all(result['audit'].values())
    assert [s['source_id']for c in normal.calls for s in c['sources']]==list(range(1,22))
    assert (run/'transport_recovery/001_delivery_reconciliation.json').exists()
