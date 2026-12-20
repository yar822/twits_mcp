from copy import deepcopy
import json

import pytest

from worldview_judge.btc_warmup_v1 import validate
from worldview_judge import btc_dataset_v1 as exporter

START = '2024-04-07T21:00:00Z'
END = '2024-10-31T21:00:00Z'
CUTOFF = '2024-07-01T00:00:00Z'


def authorization():
    return dict(asset='btc', start_utc=START, end_exclusive_utc=END,
                worldview_sha256='a'*64, risk_accepted=True, purpose='btc_retrospective_warmup',
                authorized_at_utc='2026-12-05T00:00:00Z')


def test_authorizes_full_scope_crossing_worldview_cutoff():
    value = authorization()
    assert validate(value, 'btc', START, END, 'a'*64, CUTOFF) == value


@pytest.mark.parametrize('field,value', [
    ('asset', 'gold'), ('start_utc', '2024-04-08T00:00:00Z'),
    ('end_exclusive_utc', '2024-11-02T00:00:00Z'), ('worldview_sha256', 'b'*64),
    ('risk_accepted', False), ('purpose', 'prior_seven_day_gate_warmup')])
def test_rejects_rebased_or_unapproved_scope(field, value):
    config = authorization()
    config[field] = value
    with pytest.raises(ValueError, match='exact authorized'):
        validate(config, 'btc', START, END, 'a'*64, CUTOFF)


def test_ordinary_runs_need_no_retrospective_authorization():
    assert validate(None, 'btc', CUTOFF, END, 'a'*64, CUTOFF) is None
    with pytest.raises(ValueError):
        validate(authorization(), 'btc', CUTOFF, END, 'a'*64, CUTOFF)


def test_export_preserves_grades_and_separates_warmup_and_policy_exclusions(tmp_path, monkeypatch):
    run = tmp_path / 'run'
    pool = run / 'processed_pool'
    pool.mkdir(parents=True)
    protocol = dict(asset='btc', sonnet_backup=None, cutoff_exclusive_utc=CUTOFF,
                    effective_settings=dict(backend='zcode_cli', model='GLM-5.3', reasoning='low'),
                    workflow_version='btc-v1', version='btc-runner', worldview_version='btc-world',
                    worldview_sha256='a'*64, worldview_available_at_utc='2026-12-05T00:00:00Z',
                    normalizer_id='v3', start_utc=START, end_exclusive_utc=END,
                    retrospective_authorization=authorization())
    def write(path, value):
        path.write_text(json.dumps(value), encoding='utf-8')
    def write_rows(path, records):
        path.write_text(''.join(json.dumps(r)+'\n' for r in records), encoding='utf-8')
    write(run/'protocol.json', protocol)
    write(run/'summary.json', {'status':'completed'})
    inputs = [dict(source_id=i, text=str(i), metadata=dict(publication_time=at, judge_week='2024-07-08'))
              for i,at in [(1,'2024-06-30T23:59:59Z'),(2,CUTOFF)]]
    judgments = [dict(source_id=1,text='1',topics=[],reason='source',direction='mixed',kind='driver_information',strength='medium'),
                 dict(source_id=2,text='2',topics=[],reason='digest',direction='unclear',kind='excluded',strength=None)]
    provenance = [dict(source_id=i, origin='primary',backend='zcode_cli',model='GLM-5.3',reasoning='low') for i in (1,2)]
    files={'judgments.jsonl':judgments,'pending.jsonl':[],'judgment_provenance.jsonl':provenance}
    for name,records in files.items():write_rows(pool/name,records)
    write(pool/'SUMMARY.json',dict(status='completed',error=None,
          primary_protocol_sha256=exporter.sha(run/'protocol.json'),backup_protocol_sha256=None,
          files={name:exporter.sha(pool/name) for name in files}))
    checkpoint=[dict(id=r['source_id'],status='accepted',judgment=json.dumps(r)) for r in judgments]
    monkeypatch.setattr(exporter,'frozen_protocol',lambda run:protocol)
    monkeypatch.setattr(exporter,'audited',lambda *args:({},inputs,checkpoint))
    output=tmp_path/'dataset'
    manifest=exporter.build(run,output)
    assert manifest['judged']==manifest['policy_exclusions']==1
    assert manifest['temporal_segments']==dict(retrospective_warmup=1,cutoff_compliant=1)
    assert exporter.rows(output/'judgments.jsonl')==judgments[:1]
    assert exporter.rows(output/'policy_exclusions.jsonl')==judgments[1:]
    with pytest.raises(FileExistsError):exporter.build(run,output)
