"""Offline integration of durable Sonnet staging, eligibility and pooled exports."""
import json
from types import SimpleNamespace

from llm_backend.files import save
from worldview_judge.job import frozen_protocol
from worldview_judge.partial_stream_recovery_v1 import sha
from worldview_judge.sonnet_backup_v1 import run_with_backup, write_rows
from worldview_judge.unattended_state_v2 import State


def test_backup_preserves_primary_and_reuses_completed_stage(tmp_path):
    run = tmp_path/'run'
    (run/'runtime').mkdir(parents=True)
    (run/'runtime/bootstrap.py').write_text('# offline test')
    prefix = run/'inputs/weekly_prefixes/2026-02-02.txt'
    prefix.parent.mkdir(parents=True)
    prefix.write_text('Exact judge instructions, worldview and weekly Background')
    source_path = run/'inputs/sources.jsonl'
    sources = [dict(source_id=i, text=f'Original {i}', metadata={'judge_week':'2026-02-02'}) for i in range(1,6)]
    write_rows(source_path, sources)
    primary = dict(backend='zcode_cli', model='GLM-5.3', reasoning='low', max_correction_rounds=3)
    alternate = {**primary, 'backend':'claude_cli', 'model':'claude-sonnet-5-5'}
    protocol = dict(asset='gold', workflow_version='judge', worldview_sha256='worldview',
                    validator_version='contract', total_sources=5, effective_settings=primary,
                    sonnet_backup=dict(effective_settings=alternate, relay_backend={'backend':'claude_cli'},
                                       overrides={'model':'claude-sonnet-5-5'}),
                    weekly_context=dict(source_weeks={str(i):'2026-02-02' for i in range(1,6)},
                                        weeks={'2026-02-02':{'prefix':prefix.relative_to(run).as_posix()}}),
                    frozen_files={p.relative_to(run).as_posix():sha(p)
                                  for p in (prefix, source_path, run/'runtime/bootstrap.py')})
    save(run/'protocol.json',protocol)
    (run/'protocol.sha256').write_text(sha(run/'protocol.json'))
    state = State(run)
    try:
        state.initialize(sources)
    finally:
        state.close()
    calls = []

    def mark(state, sid, status, scope=None):
        judgment = dict(source_id=sid, text=f'Original {sid}', strength='high') if status=='accepted' else None
        state.db.execute('UPDATE sources SET status=?,scope=?,judgment=?,provenance=? WHERE id=?',
                         (status, scope, json.dumps(judgment), json.dumps({'phase':'initial'}), sid))

    def fake_engine(target, key_file=None):
        calls.append(target.name)
        p = frozen_protocol(target)
        state = State(target)
        try:
            with state.db:
                if target == run:
                    mark(state, 1, 'accepted')
                    mark(state, 2, 'held', 'request_rejected')
                    mark(state, 3, 'held', 'uncertain_delivery')
                    mark(state, 4, 'exhausted')
                    mark(state, 5, 'held', 'backend_stop')
                else:
                    assert p['backup_source_ids']==[2,3,4]
                    assert p['effective_settings']==alternate
                    assert p['weekly_context']['source_weeks']=={'2':'2026-02-02','3':'2026-02-02','4':'2026-02-02'}
                    assert (target/prefix.relative_to(run)).read_bytes()==prefix.read_bytes()
                    for sid in (2,3,4):
                        mark(state, sid, 'accepted')
        finally:
            state.close()
        summary = dict(status='completed',error=None)
        save(target/'summary.json',summary)
        save(target/'FINAL_AUDIT.json',dict(status='passed',checks={'source_accounting':True}))
        return summary

    driver = SimpleNamespace(verify=frozen_protocol, run_engine=fake_engine)
    result = run_with_backup(run, protocol, driver, None)
    assert result['by_origin']=={'primary':1,'sonnet_backup':3}
    assert result['accepted']==4 and result['pending']==1
    assert run_with_backup(run, protocol, driver, None)==result
    assert calls==['run','sonnet_backup']
    original = State(run, readonly=True)
    try:
        assert original.counts()=={'accepted':1,'exhausted':1,'held':3}
    finally:
        original.close()
