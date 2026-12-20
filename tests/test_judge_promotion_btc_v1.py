from copy import deepcopy
import json

import pytest

from twits_mcp import judge_promotion_btc_v1 as btc
from twits_mcp import judge_promotion as publisher
from twits_mcp.judged_datasets_v2 import validate_entry, VERSION


@pytest.fixture
def source(tmp_path, monkeypatch):
    run = tmp_path/'run'
    (run/'settings').mkdir(parents=True)
    publisher.write(run/'settings/resolved_settings.json', dict(
        asset_settings=dict(unattended_bindings=dict(worldview='world')),
        resources=dict(world=dict(run_path='world.json'))))
    publisher.write(run/'world.json', dict(prompt_version='btc-world-v7.1', version='btc-world',
                    available_at_utc='2026-12-05T00:00:00Z'))
    publisher.write(run/'FINAL_AUDIT.json', dict(at_utc='2026-12-05T01:00:00Z'))
    protocol = dict(workflow_version='btc-judge-v1', validator_version='seven-fields',
                    effective_settings=dict(backend='zcode_cli',model='GLM-5.3',reasoning='low'),
                    worldview_sha256='a'*64, cutoff_exclusive_utc='2024-07-01T00:00:00Z',
                    start_utc='2024-04-07T21:00:00Z', end_exclusive_utc='2024-10-31T21:00:00Z',
                    retrospective_authorization={'risk_accepted':True})
    inputs = [dict(source_id=i,text=str(i),metadata=dict(publication_time=at)) for i,at in [
        (1,'2024-04-08T00:00:00Z'),(2,'2024-07-01T00:00:00Z'),
        (3,'2024-10-30T00:00:00Z'),(4,'2024-06-30T23:59:59Z')]]
    judgments = {i:dict(source_id=i,text=str(i),topics=[],reason='source',direction='mixed',
                       kind='driver_information',strength=grade) for i,grade in ((1,'high'),(2,'medium'))}
    judgments[4]=dict(source_id=4,text='4',topics=[],reason='digest',direction='unclear',kind='excluded',strength=None)
    checkpoint={i:dict(status='accepted' if i in judgments else 'exhausted',error='Invalid topic names',scope=None) for i in range(1,5)}
    monkeypatch.setattr(btc,'audited_source',lambda *args:(protocol,inputs,checkpoint,judgments))
    return tmp_path,dict(run='run',protocol_sha256='p',audit_sha256='a',pool_sha256='s')


def anchor(project, evidence):
    main, rows = btc.derive(project,'main',evidence,'2026-12-05T02:00:00Z')
    path=project/'anchor.json'
    publisher.write(path,main)
    registry=dict(version=VERSION,configurations={'btc':{btc.CONFIGURATION:main['configuration']}},
                  datasets={'btc':{'main':dict(configuration_version=btc.CONFIGURATION,
                   manifest_path='anchor.json',manifest_sha256=publisher.sha(path))}})
    (project/'config').mkdir()
    publisher.write(project/'config/judge_publication.json',registry)
    return main,registry


def test_combined_export_preserves_grades_cutoff_and_exhaustion(source):
    project,evidence=source
    main,registry=anchor(project,evidence)
    assert main['total_sources']==2
    full,rows=btc.derive(project,'combined',evidence,'2026-12-05T02:00:00Z','main')
    validate_entry(registry,'btc','combined',{'configuration_version':btc.CONFIGURATION},full)
    assert full['status_counts']=={'judged':2,'held':1}
    assert full['excluded_digest_count']==1
    assert full['warmup_sources']==1
    assert [row['source_id'] for row in rows]==[1,2,3]
    assert rows[0]['strength']=='high' and rows[0]['segment_id']=='authorized_btc_warmup'
    assert rows[1]['strength']=='medium' and rows[1]['segment_id']=='cutoff_20240701'
    assert rows[2]['hold_scope']=='output_validation_exhausted'
    assert all(rows[2][k] is None for k in ('strength','reason','kind','classification_available_at_utc'))
    full.update(messages_path='messages.jsonl',messages_sha256='hash')
    btc.validate_source_export(project,full,rows)
    tampered=deepcopy(rows)
    tampered[1]['strength']='high'
    with pytest.raises(ValueError,match='differs'):
        btc.validate_source_export(project,full,tampered)


def test_warmup_rejects_another_anchor_source_run(source):
    project,evidence=source
    main,registry=anchor(project,evidence)
    main['btc_publication']['source']['protocol_sha256']='different'
    publisher.write(project/'anchor.json',main)
    registry['datasets']['btc']['main']['manifest_sha256']=publisher.sha(project/'anchor.json')
    publisher.write(project/'config/judge_publication.json',registry)
    with pytest.raises(ValueError,match='exact source run'):
        btc.derive(project,'combined',evidence,'2026-12-05T02:00:00Z','main')
