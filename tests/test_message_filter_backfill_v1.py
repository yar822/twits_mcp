import sqlite3

import pytest

from test_message_filter_pipeline import baseline, upgrade, msg, HEADLINE, CHANNEL
from twits_mcp import message_filter_pipeline_v1 as pipeline
from twits_mcp import message_filter_backfill_v1 as backfill


def test_stale_backfill_reconciles_earlier_anchor_and_preserves_other_channel(baseline):
    db, storage, output = upgrade(baseline)
    with sqlite3.connect(db) as conn:
        other = conn.execute('select * from message_filters_current where channel_id=2').fetchall()
        runtime = conn.execute('select * from duplicate_filter_runtime where channel_id=2').fetchall()
    storage.upsert_messages([msg(9, HEADLINE, -1)])
    with sqlite3.connect(db) as conn:
        assert conn.execute('select status from message_duplicate_filter_state where channel_id=?', (CHANNEL,)).fetchone()[0] == 'stale'
    candidate = output.parent / 'backfill'
    proposal = backfill.prepare(db, candidate)
    assert proposal['policy_hash'] == proposal['parent_policy_hash']
    backfill.install(db, candidate)
    with pipeline.connect(db) as conn:
        assert conn.execute('select duplicate_of_message_id from message_filters_current where channel_id=? and message_id=2', (CHANNEL,)).fetchone()[0] == 9
        assert [tuple(x) for x in conn.execute('select * from message_filters_current where channel_id=2')] == other
        assert [tuple(x) for x in conn.execute('select * from duplicate_filter_runtime where channel_id=2')] == runtime
        pipeline.require_ready(conn, CHANNEL)
    assert (candidate / 'previous_filters.sqlite3').exists()
    storage.upsert_messages([msg(10, HEADLINE, 180)])
    assert pipeline.drain(db, CHANNEL)['status'] == 'idle'


def test_backfill_install_rejects_changed_historical_input(baseline):
    db, storage, output = upgrade(baseline)
    storage.upsert_messages([msg(9, HEADLINE, -1)])
    candidate = output.parent / 'backfill'
    backfill.prepare(db, candidate)
    storage.upsert_messages([msg(9, HEADLINE + ' changed', -1)])
    with pytest.raises(ValueError, match='Historical raw snapshot changed'):
        backfill.install(db, candidate)
