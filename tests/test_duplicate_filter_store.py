import json
import sqlite3

import pytest

from twits_mcp.duplicate_filter_store import build, install, master_identity


TEXT = 'Company reports strong demand growth across all regions after recent expansion'


def make_db(path):
    with sqlite3.connect(path) as c:
        c.execute('CREATE TABLE messages(channel_id INTEGER,message_id INTEGER,message_datetime TEXT,'
                  'message TEXT,views_count INTEGER,PRIMARY KEY(channel_id,message_id))')
        c.executemany('INSERT INTO messages VALUES (?,?,?,?,0)', [
            (1,1,'2026-01-01T00:00:00Z',TEXT),
            (1,2,'2026-01-01T02:00:00Z',TEXT),
            (1,3,'2026-01-01T02:00:01Z',TEXT),
            (2,1,'2026-01-01T00:01:00Z',TEXT),
        ])


def test_install_boundary_partition_archive_and_raw_preservation(tmp_path):
    db = tmp_path/'raw.db'
    make_db(db)
    with sqlite3.connect(db) as c:
        original = c.execute('SELECT * FROM messages ORDER BY channel_id,message_id').fetchall()
    first = tmp_path/'first'
    result = build(db,first)
    assert result['status']=='installed'
    with sqlite3.connect(db) as c:
        assert c.execute('SELECT * FROM messages ORDER BY channel_id,message_id').fetchall()==original
        assert c.execute('SELECT channel_id,message_id,decision,duplicate_of_message_id '
                         'FROM message_duplicates_ready ORDER BY channel_id,message_id').fetchall()==[
            (1,1,'keep',None),(1,2,'skip',1),(1,3,'keep',None),(2,1,'keep',None)]
    second = tmp_path/'second'
    build(db,second)
    with sqlite3.connect(second/'previous_current.sqlite3') as c:
        assert c.execute('SELECT DISTINCT build_id FROM message_duplicates_current').fetchall()==[('first',)]
    assert json.loads((second/'policy.json').read_text())['digest_filter']=='not_applied'


@pytest.mark.parametrize('mutation',[
    "INSERT INTO messages VALUES(1,4,'2026-01-01T03:00:00Z','fresh news',0)",
    "UPDATE messages SET message='changed text' WHERE channel_id=1 AND message_id=1",
    "UPDATE messages SET message_datetime='2026-01-02T00:00:00Z' WHERE channel_id=1 AND message_id=1",
    "DELETE FROM messages WHERE channel_id=1 AND message_id=1",
])
def test_raw_changes_invalidate_entire_affected_channel(tmp_path,mutation):
    db=tmp_path/'raw.db';make_db(db);build(db,tmp_path/'first')
    with sqlite3.connect(db) as c:
        c.execute(mutation)
        assert c.execute('SELECT status FROM message_duplicate_filter_state WHERE channel_id=1').fetchone()==('stale',)
        assert c.execute('SELECT COUNT(*) FROM message_duplicates_ready WHERE channel_id=1').fetchone()==(0,)
        assert c.execute('SELECT COUNT(*) FROM message_duplicates_ready WHERE channel_id=2').fetchone()==(1,)


def test_views_only_changes_are_safe_and_unprocessed_is_not_keep(tmp_path):
    db=tmp_path/'raw.db';make_db(db);build(db,tmp_path/'first')
    with sqlite3.connect(db) as c:
        c.execute('UPDATE messages SET views_count=42')
        assert c.execute('SELECT COUNT(*) FROM message_duplicates_ready').fetchone()==(4,)
        assert c.execute('SELECT * FROM message_duplicates_ready WHERE message_id=999').fetchall()==[]


def test_install_rejects_raw_edit_without_replacing_master(tmp_path):
    db=tmp_path/'raw.db';make_db(db);out=tmp_path/'first';build(db,out)
    with sqlite3.connect(db) as c:
        c.execute("UPDATE messages SET message='changed' WHERE channel_id=1 AND message_id=1")
        expected=master_identity(c)
    with pytest.raises(ValueError,match='Raw messages changed'):
        install(db,out/'candidate.sqlite3',tmp_path,expected)
    with sqlite3.connect(db) as c:
        assert c.execute('SELECT DISTINCT build_id FROM message_duplicates_current').fetchall()==[('first',)]
        assert c.execute('SELECT COUNT(*) FROM message_duplicates_current').fetchone()==(4,)


def test_install_rejects_concurrent_master_selection(tmp_path):
    db=tmp_path/'raw.db';make_db(db);out=tmp_path/'first';build(db,out)
    with pytest.raises(ValueError,match='filtering state changed'):
        install(db,out/'candidate.sqlite3',tmp_path,None)
