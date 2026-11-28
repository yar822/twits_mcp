from datetime import datetime,timedelta,timezone
import json
from pathlib import Path
import sqlite3

import pytest

from twits_mcp.models import ChannelMessage
from twits_mcp.storage import MessageStorage
from twits_mcp.duplicate_filter_store import build
from twits_mcp.duplicate_filter_incremental_v1 import migrate
from twits_mcp.marketfeed_digest_v2 import classify,CHANNEL
from twits_mcp import message_filter_pipeline_v1 as pipeline

BASE=datetime(2026,1,1,tzinfo=timezone.utc)
HEADLINE='Gold climbs as investors seek safety after uncertainty grows across global markets today.'
DIGEST='MARKET NEWS DIGEST\n\n- '+HEADLINE+'\n\n- Apple reports earnings and revenue growth across its business today.\n\n- Bitcoin advances as investors purchase more cryptocurrencies across digital exchanges today.'


def msg(i,text,minutes=0,channel=CHANNEL):
    return ChannelMessage(channel,i,BASE+timedelta(minutes=minutes),text,1,())


@pytest.fixture
def baseline(tmp_path):
    db=tmp_path/'raw.db';s=MessageStorage(db)
    s.upsert_messages([msg(1,DIGEST),msg(2,HEADLINE,1),msg(3,HEADLINE,2),
                       msg(1,DIGEST,channel=2),msg(2,DIGEST,1,2)])
    build(db,tmp_path/'old');migrate(db)
    return db,s,tmp_path


def upgrade(baseline):
    db,s,p=baseline;out=p/'combined';pipeline.prepare(db,out);pipeline.install(db,out)
    return db,s,out


def test_reviewed_corpus_and_explicit_protections():
    data=json.loads(Path('research/reviews/digest_reconciliation_20261104_v1/resolved_review_catalog.json').read_text(encoding='utf8'))
    assert len(data)==580
    for r in data.values():assert classify(r['text'])['decision']==r['decision']
    for sid in ['821550','654161','883635','810072']:
        r=next(r for r in data.values() if str(r['source_id']).endswith(sid))
        assert classify(r['text'])['decision']=='keep'


def test_unseen_common_catalyst_long_analysis_price_board_and_compilation():
    assert classify(DIGEST)['decision']=='skip'
    assert classify('Gold analysis\n\n'+('Gold rises as investment demand improves. '*100))['decision']=='keep'
    assert classify('US MARKET OPEN:\n\n#GOLD 4200 +1%\n#OIL 85 +2%\n#NASDAQ 20000 +3%')['reason']=='price_board'
    common='MARKET NEWS DIGEST\n\n'+'\n\n'.join('- '+x+' after the same Fed decision lifted risk appetite today.' for x in ['Gold rallies','Stocks rise','Dollar falls'])
    assert classify(common)['decision']=='keep'
    long_common=common.replace('MARKET NEWS DIGEST','US MARKET OPEN: FED DECISION LIFTS ALL ASSETS')
    assert classify(long_common)['decision']=='keep'
    reactions='GOOD MORNING TO OUR US FOLLOWERS!!\n\n'+'\n\n'.join([
        '- ENERGY SURGES AS KEY PRODUCERS CUT OUTPUT AND INVESTORS REACT.',
        '- EUROPEAN BOURSES IN THE RED AS HIGHER PRICES WEIGH ON SENTIMENT.',
        '- GLOBAL BOND YIELDS CLIMB AS ENERGY BENCHMARKS SOAR TODAY.',
        '- PRECIOUS METALS WEIGHED ON BY DOLLAR STRENGTH TODAY.',
        '- LOOKING AHEAD, HIGHLIGHTS INCLUDE US GDP AND EMPLOYMENT DATA.'])
    assert classify(reactions)['decision']=='keep'
    assert classify(DIGEST,2)['decision']=='not_applied'


def test_combined_install_restores_headline_and_preserves_other_channel(baseline):
    db,s,p=baseline
    with sqlite3.connect(db) as c:
        old_other=c.execute('SELECT * FROM message_duplicates_current WHERE channel_id=2 ORDER BY message_id').fetchall()
        assert c.execute('SELECT decision,duplicate_of_message_id FROM message_duplicates_current WHERE channel_id=? AND message_id=2',(CHANNEL,)).fetchone()==('skip',1)
    db,s,out=upgrade(baseline)
    with sqlite3.connect(db) as c:
        assert c.execute('SELECT * FROM message_duplicates_current WHERE channel_id=2 ORDER BY message_id').fetchall()==old_other
        assert c.execute('SELECT message_id,digest_decision,duplicate_decision,duplicate_of_message_id,skip_processing FROM message_filters_current WHERE channel_id=? ORDER BY message_id',(CHANNEL,)).fetchall()==[
            (1,'skip','not_evaluated_digest',None,1),(2,'keep','keep',None,0),(3,'keep','skip',2,1)]
        assert c.execute('SELECT count(*) FROM message_filters_current').fetchone()==(5,)
    assert (out/'previous_filters.sqlite3').is_file()
    assert pipeline.audit(db)['missing']==0


def test_incremental_digest_does_not_anchor_and_old_rows_unchanged(baseline):
    db,s,out=upgrade(baseline)
    with sqlite3.connect(db) as c:old=c.execute('SELECT * FROM message_filters_current ORDER BY channel_id,message_id').fetchall()
    s.upsert_messages([msg(4,DIGEST,180),msg(5,HEADLINE,181),msg(6,HEADLINE,182)])
    assert s.process_duplicate_pending(CHANNEL)['processed_total']==3
    with sqlite3.connect(db) as c:
        assert c.execute('SELECT * FROM message_filters_current WHERE message_id<=3 ORDER BY channel_id,message_id').fetchall()==old
        assert c.execute('SELECT message_id,duplicate_decision,duplicate_of_message_id FROM message_filters_current WHERE channel_id=? AND message_id>=4 ORDER BY message_id',(CHANNEL,)).fetchall()==[
            (4,'not_evaluated_digest',None),(5,'keep',None),(6,'skip',5)]
    # Other channels continue their original duplication policy, without digests.
    s.upsert_messages([msg(3,DIGEST,3,2)])
    assert s.process_duplicate_pending(2)['processed_total']==1
    assert pipeline.audit(db)['changed']==0


def test_changed_prefix_prevents_install_without_touching_master(baseline):
    db,s,p=baseline;out=p/'candidate';pipeline.prepare(db,out)
    with sqlite3.connect(db) as c:c.execute("UPDATE messages SET message='edited' WHERE channel_id=? AND message_id=1",(CHANNEL,))
    with pytest.raises(ValueError,match='Parent policy/state changed'):pipeline.install(db,out)
    with sqlite3.connect(db) as c:
        assert not pipeline.enabled(c)
        assert c.execute('SELECT count(*) FROM message_duplicates_current').fetchone()==(5,)


def test_new_arrivals_during_staging_are_requeued_not_lost(baseline):
    db,s,p=baseline;out=p/'candidate';pipeline.prepare(db,out)
    s.upsert_messages([msg(4,HEADLINE,5)])
    # An old worker may process tail arrivals before activation.
    s.process_duplicate_pending(CHANNEL)
    pipeline.install(db,out)
    with pipeline.connect(db) as c:
        with pytest.raises(ValueError,match='pending'):pipeline.require_ready(c,CHANNEL)
    assert s.process_duplicate_pending(CHANNEL)['processed_total']==1
    assert pipeline.audit(db)['missing']==0


def test_failed_batch_retains_queue_and_old_flags(baseline):
    db,s,out=upgrade(baseline);s.upsert_messages([msg(4,HEADLINE,5)])
    with sqlite3.connect(db) as c:
        c.execute("CREATE TRIGGER crash BEFORE DELETE ON duplicate_filter_pending BEGIN SELECT RAISE(ABORT,'crash'); END")
    assert pipeline.drain(db,CHANNEL)['status']=='processing_error'
    with sqlite3.connect(db) as c:
        assert c.execute('SELECT count(*) FROM message_filters_current').fetchone()==(5,)
        assert c.execute('SELECT count(*) FROM duplicate_filter_pending').fetchone()==(1,)
        c.execute('DROP TRIGGER crash')
    assert pipeline.drain(db,CHANNEL)['processed_total']==1


def test_combined_exact_window_no_chaining_and_edit_hold(baseline):
    db,s,out=upgrade(baseline)
    s.upsert_messages([msg(4,HEADLINE,121),msg(5,HEADLINE,122)])
    assert s.process_duplicate_pending(CHANNEL)['processed_total']==2
    with sqlite3.connect(db) as c:
        assert c.execute('SELECT message_id,duplicate_decision,duplicate_of_message_id FROM message_filters_current '
                         'WHERE channel_id=? AND message_id>=4 ORDER BY message_id',(CHANNEL,)).fetchall()==[(4,'skip',2),(5,'keep',None)]
        before=c.execute('SELECT * FROM message_filters_current ORDER BY channel_id,message_id').fetchall()
        c.execute("UPDATE messages SET message='edited' WHERE channel_id=? AND message_id=2",(CHANNEL,))
    assert s.process_duplicate_pending(CHANNEL)['status']=='reconciliation_required'
    with sqlite3.connect(db) as c:assert c.execute('SELECT * FROM message_filters_current ORDER BY channel_id,message_id').fetchall()==before


async def test_completed_download_hook_drains_combined_pipeline(baseline):
    from types import SimpleNamespace
    from twits_mcp.sync import HistorySynchronizer
    db,s,out=upgrade(baseline)
    class Provider:
        async def iter_range(self,start,end):
            yield msg(5,HEADLINE,182)
            yield msg(4,DIGEST,181)
    settings=SimpleNamespace(audit_path=out/'audit.csv',channel_id=CHANNEL,history_start='2026-01-01T00:00:00Z',matching='hashtags')
    sync=HistorySynchronizer(settings,Provider(),s)
    result=await sync.ensure_range(BASE+timedelta(minutes=180),BASE+timedelta(minutes=183))
    assert result['duplicate_filter']['processed_total']==2
    assert pipeline.audit(db)['missing']==0


def test_unaccepted_digest_settings_hold_marketfeed_but_not_other_channels(baseline,monkeypatch):
    from twits_mcp import filter_digest_settings_v2 as filter_digest_settings
    db,s,out=upgrade(baseline)
    doc=filter_digest_settings.load_rules().document.copy()
    doc['compilation_headings']=doc['compilation_headings']+['new unaccepted marker']
    config=out/'changed_digest.json';config.write_text(json.dumps(doc))
    monkeypatch.setattr(filter_digest_settings,'SETTINGS_PATH',config)
    s.upsert_messages([msg(4,HEADLINE,5)])
    assert s.process_duplicate_pending(CHANNEL)['status']=='processing_error'
    with sqlite3.connect(db) as c:
        assert c.execute('SELECT count(*) FROM message_filters_current WHERE channel_id=?',(CHANNEL,)).fetchone()==(3,)
        assert c.execute('SELECT count(*) FROM duplicate_filter_pending').fetchone()==(1,)
    s.upsert_messages([msg(3,HEADLINE,5,2)])
    assert s.process_duplicate_pending(2)['processed_total']==1


def test_upgrade_existing_combined_master_preserves_other_channel(baseline):
    db,s,out=upgrade(baseline)
    with sqlite3.connect(db) as c:
        before=c.execute('SELECT * FROM message_filters_current WHERE channel_id=2 ORDER BY message_id').fetchall()
    second=out.parent/'next_policy';pipeline.prepare(db,second);pipeline.install(db,second)
    with sqlite3.connect(db) as c:
        assert c.execute('SELECT * FROM message_filters_current WHERE channel_id=2 ORDER BY message_id').fetchall()==before
    with sqlite3.connect(second/'previous_filters.sqlite3') as c:
        assert c.execute('SELECT count(*) FROM message_filters_current').fetchone()==(5,)
    assert pipeline.audit(db)['missing']==0


def test_invalid_staged_upgrade_rolls_back_schema_and_results(baseline):
    db,s,out=upgrade(baseline)
    with sqlite3.connect(db) as c:
        before=c.execute('SELECT * FROM message_filters_current ORDER BY channel_id,message_id').fetchall()
    second=out.parent/'invalid_policy';pipeline.prepare(db,second)
    with sqlite3.connect(second/'candidate.sqlite3') as c:
        c.execute('PRAGMA ignore_check_constraints=ON')
        c.execute("UPDATE message_filters_current SET similarity=0.1 WHERE duplicate_decision='skip'")
    with pytest.raises(sqlite3.IntegrityError):pipeline.install(db,second)
    with sqlite3.connect(db) as c:
        assert c.execute('SELECT * FROM message_filters_current ORDER BY channel_id,message_id').fetchall()==before
        assert c.execute('SELECT count(*) FROM message_filters_ready').fetchone()==(5,)
