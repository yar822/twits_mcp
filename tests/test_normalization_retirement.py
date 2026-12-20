import json
import sqlite3

import pytest

from tests.test_message_filter_pipeline import baseline, upgrade, CHANNEL
from twits_mcp import message_search_store_v1 as store, message_search_index_v1 as index
from twits_mcp import search_normalization as current
from twits_mcp import search_normalization_v1 as v1, search_normalization_v2 as v2
from twits_mcp.message_search_retirement_v1 import retire


def seeded(baseline):
    db, _, _ = upgrade(baseline)
    store.backfill(db, CHANNEL, 'marketfeed')
    with sqlite3.connect(db) as c:
        row = c.execute('SELECT * FROM message_search_text LIMIT 1').fetchone()
        for module in (v1, v2):
            mid = module.manifest()['normalizer_id']
            c.execute('INSERT INTO message_search_normalizers VALUES(?,?,?)', (mid,json.dumps(module.manifest()),store.now()))
            c.execute('INSERT INTO message_search_text VALUES(?,?,?,?,?,?,?)', (*row[:3],mid,*row[4:]))
    index.build(db)
    return db


def test_retirement_archives_then_removes_only_legacy_and_blocks_old_writers(baseline):
    db = seeded(baseline)
    archive = db.parent/'legacy.sqlite3'
    with sqlite3.connect(db) as c:
        raw=c.execute('SELECT * FROM messages').fetchall()
        flags=c.execute('SELECT * FROM message_filters_current').fetchall()
        active=c.execute('SELECT * FROM message_search_text WHERE normalizer_id=?',(current.manifest()['normalizer_id'],)).fetchall()
        old=c.execute('SELECT rowid,* FROM message_search_text WHERE normalizer_id<>? ORDER BY rowid',(current.manifest()['normalizer_id'],)).fetchall()
    report=retire(db,archive)
    assert report['archived_text']['count']==2
    assert retire(db,archive)['already_retired']
    with sqlite3.connect(archive) as c:
        assert c.execute('SELECT * FROM legacy_text ORDER BY live_rowid').fetchall()==old
        assert c.execute('SELECT COUNT(*) FROM legacy_normalizers').fetchone()[0]==2
    with sqlite3.connect(db) as c:
        assert c.execute('SELECT * FROM messages').fetchall()==raw
        assert c.execute('SELECT * FROM message_filters_current').fetchall()==flags
        assert c.execute('SELECT * FROM message_search_text').fetchall()==active
        assert c.execute('SELECT COUNT(*) FROM message_search_normalizers').fetchone()[0]==1
        assert c.execute('SELECT source_count FROM message_search_fts_metrics').fetchone()[0]==len(active)
        assert c.execute('SELECT COUNT(*) FROM message_search_fts_docsize').fetchone()[0]==len(active)
        with pytest.raises(sqlite3.IntegrityError,match='Retired normalizer'):
            c.execute('INSERT INTO message_search_text VALUES(?,?,?,?,?,?,?)',old[0][1:])
    for module in (v1,v2):
        with pytest.raises(ValueError,match='retired'):
            store.backfill(db,CHANNEL,'marketfeed',normalizer_id=module.manifest()['normalizer_id'])


def test_interrupted_deletion_resumes_from_verified_archive(baseline):
    db=seeded(baseline);archive=db.parent/'legacy.sqlite3'
    with sqlite3.connect(db) as c:
        c.execute("CREATE TRIGGER stop_delete BEFORE DELETE ON message_search_text BEGIN SELECT RAISE(ABORT,'interrupted'); END")
    with pytest.raises(sqlite3.IntegrityError,match='interrupted'):
        retire(db,archive)
    with sqlite3.connect(archive) as c:
        assert json.loads(c.execute('SELECT body_json FROM retirement_meta').fetchone()[0])['status']=='verified'
    with sqlite3.connect(db) as c:c.execute('DROP TRIGGER stop_delete')
    assert retire(db,archive)['status']=='retired'
    with pytest.raises(ValueError,match='original archive'):
        retire(db,db.parent/'different.sqlite3')


def test_corrupt_archive_stops_before_live_deletion(baseline):
    db=seeded(baseline);archive=db.parent/'legacy.sqlite3'
    with sqlite3.connect(db) as c:
        c.execute("CREATE TRIGGER stop_delete BEFORE DELETE ON message_search_text BEGIN SELECT RAISE(ABORT,'interrupted'); END")
    with pytest.raises(sqlite3.IntegrityError):retire(db,archive)
    with sqlite3.connect(db) as c:c.execute('DROP TRIGGER stop_delete')
    with sqlite3.connect(archive) as c:c.execute("UPDATE legacy_text SET normalized_text='corrupt'")
    with pytest.raises(ValueError,match='integrity changed'):retire(db,archive)
    with sqlite3.connect(db) as c:assert c.execute('SELECT COUNT(*) FROM message_search_text').fetchone()[0]==3


def test_resume_verifies_live_subset_not_only_archive_internal_hash(baseline):
    db=seeded(baseline);archive=db.parent/'legacy.sqlite3'
    with sqlite3.connect(db) as c:
        c.execute("CREATE TRIGGER stop_delete BEFORE DELETE ON message_search_text BEGIN SELECT RAISE(ABORT,'interrupted'); END")
    with pytest.raises(sqlite3.IntegrityError):retire(db,archive)
    # Simulate externally altered legacy data after an interrupted cutover.
    with sqlite3.connect(db) as c:
        c.execute('DROP TRIGGER stop_delete')
        c.execute('DROP TRIGGER message_search_active_message_search_text_update')
        c.execute("UPDATE message_search_text SET normalized_text='different' WHERE normalizer_id<>?",(current.manifest()['normalizer_id'],))
    with pytest.raises(ValueError,match='differ from verified archive'):retire(db,archive)
    with sqlite3.connect(db) as c:assert c.execute('SELECT COUNT(*) FROM message_search_text').fetchone()[0]==3


def test_permanently_deleted_archive_is_never_recreated(baseline):
    db=seeded(baseline);archive=db.parent/'legacy.sqlite3'
    retire(db,archive)
    with sqlite3.connect(db) as c:
        c.execute('ALTER TABLE message_search_retirement ADD COLUMN archive_deleted_at_utc TEXT')
        c.execute('UPDATE message_search_retirement SET archive_deleted_at_utc=?',('2026-12-05T00:00:00Z',))
    archive.unlink()
    assert retire(db,archive)['status']=='archive_permanently_deleted'
    assert not archive.exists()
