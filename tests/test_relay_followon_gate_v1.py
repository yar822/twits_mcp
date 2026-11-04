import json
from pathlib import Path
import sqlite3
import pytest
from research.llm_benchmarks import launch_relay_october_followon_v1 as launch

@pytest.fixture
def chain(tmp_path,monkeypatch):
    parent=tmp_path/'parent';run=tmp_path/'next';parent.mkdir();run.mkdir()
    (run/'protocol.json').write_text('{}')
    with sqlite3.connect(parent/'checkpoint.sqlite3')as db:
        db.execute('CREATE TABLE sources(status TEXT)');db.execute("INSERT INTO sources VALUES('accepted')")
    with sqlite3.connect(run/'checkpoint.sqlite3')as db:
        db.execute('CREATE TABLE requests(id INTEGER)');db.execute('CREATE TABLE sources(status TEXT)');db.execute("INSERT INTO sources VALUES('untouched')")
    (parent/'SUMMARY.json').write_text(json.dumps(dict(status='completed')))
    (parent/'FINAL_AUDIT.json').write_text(json.dumps(dict(status='passed',checks={'accounting':True})))
    monkeypatch.setattr(launch.job,'frozen_protocol',lambda p:dict(total_sources=1)if Path(p)==parent else dict(queued_after=str(parent),worldview_sha256='exact'))
    return parent,run,dict(dependency_run=str(parent),run=str(run),protocol_sha256=launch.settings.digest(b'{}'),worldview_sha256='exact')

def test_exhausted_sources_block_followon_even_when_script_says_completed(chain):
    parent,run,prepared=chain
    assert launch.gate(prepared)['status']=='ready_to_launch'
    with sqlite3.connect(parent/'checkpoint.sqlite3')as db:db.execute("UPDATE sources SET status='exhausted'")
    assert launch.gate(prepared)['status']=='blocked_unresolved_technical_work'

def test_existing_request_never_starts_second_plan(chain):
    parent,run,prepared=chain
    with sqlite3.connect(run/'checkpoint.sqlite3')as db:db.execute('INSERT INTO requests VALUES(1)')
    with pytest.raises(ValueError,match='already has requests'):launch.gate(prepared)

def test_durable_launch_intent_prevents_duplicate_spawn(tmp_path,monkeypatch):
    (tmp_path/'FOLLOWON_LAUNCH.json').write_text('{"status":"launch_intent"}')
    monkeypatch.setattr(launch,'REVIEW',tmp_path)
    monkeypatch.setattr(launch.subprocess,'Popen',lambda *a,**k:pytest.fail('Duplicate launch'))
    launch.main()
