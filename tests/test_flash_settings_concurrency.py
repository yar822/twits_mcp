import ast
import json
from pathlib import Path
import sqlite3

ROOT=Path(__file__).resolve().parents[1]

def test_new_flash_preparer_inherits_concurrency_instead_of_overriding():
    path=ROOT/'research/llm_benchmarks/gold_flash_comparison_v2.py'
    tree=ast.parse(path.read_text(encoding='utf8'))
    overrides=[kw.value for node in ast.walk(tree)if isinstance(node,ast.Call)
               for kw in node.keywords if kw.arg=='overrides']
    assert len(overrides)==1
    assert ast.literal_eval(overrides[0])=={'model':'GLM-5.3-Flash'}

def test_continuation_keeps_accepted_results_and_progress_deadline():
    base=ROOT/'worldview_judge/results/gold'
    prior=base/'gold_judge28_world254_flash_low_same600_20261101_v1'
    next_run=base/'gold_judge28_world254_flash_low_same600_20261101_v2_adaptive'
    for seg in ['warmup','main']:
        old,new=prior/seg,next_run/seg
        oldp=json.loads((old/'protocol.json').read_bytes());newp=json.loads((new/'protocol.json').read_bytes())
        config=newp['effective_settings']
        assert (config['concurrency'],config['concurrency_cap'])==(8,10)
        assert 'concurrency'not in newp['effective_overrides']
        changed={k for k,v in oldp['effective_settings'].items()if config[k]!=v}
        assert changed=={'concurrency','concurrency_cap'}
        assert (old/oldp['system_prefix']).read_bytes()==(new/newp['system_prefix']).read_bytes()
        assert (old/'inputs/sources.jsonl').read_bytes()==(new/'inputs/sources.jsonl').read_bytes()
        with sqlite3.connect((old/'checkpoint.sqlite3').as_uri()+'?mode=ro',uri=True)as a,sqlite3.connect((new/'checkpoint.sqlite3').as_uri()+'?mode=ro',uri=True)as b:
            accepted=a.execute("select id,judgment from sources where status='accepted'").fetchall()
            assert all(b.execute('select judgment from sources where id=?',(sid,)).fetchone()[0]==raw for sid,raw in accepted)
            # Exact deadline/capacity import is checked before any new dispatch;
            # native successes may legitimately advance it after this handoff.
            if b.execute('select count(*)from requests').fetchone()[0]==0:
                progress=a.execute("select value from meta where key='recovery_last_progress_at'").fetchone()
                if progress:assert b.execute("select value from meta where key='recovery_last_progress_at'").fetchone()==progress
                assert not b.execute("select value from meta where key='capacity_learning'").fetchone()
        migration=json.loads((new/'inputs/continuation_migration.json').read_bytes())
        assert not migration['historical_unproven_replays']
        if migration['parent_audit'] is not None:assert all(migration['parent_audit'].values())
