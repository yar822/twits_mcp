import json
import sqlite3

import pytest

from twits_mcp import filter_duplicate_settings as settings
from twits_mcp.duplicate_filter_store import build
from twits_mcp.duplicate_filter_incremental_v1 import migrate, adopt_settings, drain, VERSION


def test_selected_settings_file():
    assert settings.load_duplicate_settings()=={'threshold':.8,'window_minutes':120}


@pytest.mark.parametrize('content',[
    '{}','[]','null',
    '{"threshold_percent":80,"threshold_percent":90,"window_minutes":120}',
    '{"threshold_percent":80,"window_minutes":120,"scorer":"other"}',
    '{"threshold_percent":true,"window_minutes":120}',
    '{"threshold_percent":80,"window_minutes":false}',
    '{"threshold_percent":0,"window_minutes":120}',
    '{"threshold_percent":101,"window_minutes":120}',
    '{"threshold_percent":80,"window_minutes":0}',
    '{"threshold_percent":NaN,"window_minutes":120}',
    '{"threshold_percent":80,"window_minutes":"120"}',
])
def test_invalid_settings_fail_without_fallback(tmp_path,content):
    p=tmp_path/'settings.json';p.write_text(content)
    with pytest.raises(ValueError):settings.load_duplicate_settings(p)


def baseline(tmp_path):
    db=tmp_path/'raw.db'
    with sqlite3.connect(db) as c:
        c.execute('CREATE TABLE messages(channel_id,message_id,message_datetime,message,PRIMARY KEY(channel_id,message_id))')
        c.execute("INSERT INTO messages VALUES(1,1,'2026-01-01T00:00:00Z','Company reports strong demand today')")
    build(db,tmp_path/'first');migrate(db)
    return db


def test_handoff_keeps_flags_checkpoints_and_policy(tmp_path):
    db=baseline(tmp_path)
    with sqlite3.connect(db) as c:
        flags=c.execute('SELECT * FROM message_duplicates_current').fetchall()
        state=c.execute('SELECT * FROM message_duplicate_filter_state').fetchall()
        c.execute("UPDATE duplicate_filter_runtime SET processor_version='duplicate-filter-incremental-v1',"
                  "processor_sha256='23547d8e3fff922b4dea09abad3a4bc443c987f7ef09ce6c27b3842b3a2604bb'")
    assert adopt_settings(db)['status']=='settings_adopted'
    assert adopt_settings(db)['status']=='settings_adopted'
    with sqlite3.connect(db) as c:
        assert c.execute('SELECT * FROM message_duplicates_current').fetchall()==flags
        assert c.execute('SELECT * FROM message_duplicate_filter_state').fetchall()==state
        assert c.execute('SELECT processor_version,batch_count FROM duplicate_filter_runtime').fetchone()==(VERSION,0)


def test_config_drift_keeps_new_work_queued(tmp_path,monkeypatch):
    db=baseline(tmp_path)
    config=tmp_path/'filter_duplicate.json'
    config.write_text(json.dumps({'threshold_percent':85,'window_minutes':120}))
    monkeypatch.setattr(settings,'SETTINGS_PATH',config)
    with sqlite3.connect(db) as c:
        c.execute("INSERT INTO messages VALUES(1,2,'2026-01-01T00:01:00Z','Company reports strong demand today')")
    assert drain(db,1)['status']=='processing_error'
    with sqlite3.connect(db) as c:
        assert c.execute('SELECT count(*) FROM duplicate_filter_pending').fetchone()==(1,)
        assert c.execute('SELECT count(*) FROM message_duplicates_current').fetchone()==(1,)
    with pytest.raises(ValueError,match='Unaccepted'):adopt_settings(db)


def test_unknown_processor_cannot_be_silently_adopted(tmp_path):
    db=baseline(tmp_path)
    with sqlite3.connect(db) as c:c.execute("UPDATE duplicate_filter_runtime SET processor_sha256='unknown'")
    with pytest.raises(ValueError,match='Unknown processor'):adopt_settings(db)
