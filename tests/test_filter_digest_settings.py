import copy
import json
from pathlib import Path
import sqlite3

import pytest

from twits_mcp import filter_digest_settings as settings
from twits_mcp.marketfeed_digest_v1 import classify,CHANNEL
from twits_mcp import message_filter_pipeline_v1 as pipeline
from twits_mcp.filter_digest_settings_migration_v1 import adopt,decision_hash,PARENT_POLICY,EXPORTED_SETTINGS
from twits_mcp.duplicate_filter_store import build,canonical,text_hash,rows_digest
from twits_mcp.duplicate_filter_incremental_v1 import migrate
from twits_mcp.storage import MessageStorage
from twits_mcp.models import ChannelMessage
from datetime import datetime,timezone


@pytest.fixture(autouse=True)
def legacy_configuration(monkeypatch):
    monkeypatch.setattr(settings,'SETTINGS_PATH',Path('research/filters/digest_settings_move_20261104_v1/config/filter_digest.json'))


def test_exported_settings_and_literal_matching():
    rules=settings.load_rules()
    assert rules.sha256==EXPORTED_SETTINGS
    assert rules.thresholds['minimum_story_words']==6
    assert rules.HEADING.search('TOP OVERNIGHT NEWS')
    assert rules.MOVER.search('🇺🇸US PRE-MARKET MOVERS🇺🇸')
    assert rules.UPDATE.search('company appoints CEO')
    assert not rules.UPDATE.search('company preorder grows')


@pytest.mark.parametrize('change',[
    lambda d:d.update(unknown=True),
    lambda d:d.update(schema_version=True),
    lambda d:d.update(digest_markers=[]),
    lambda d:d.update(company_update_patterns=['(']),
    lambda d:d['thresholds'].update(minimum_story_words=0),
    lambda d:d['thresholds'].update(minimum_story_words=True),
    lambda d:d['thresholds'].update(unknown=1),
    lambda d:d['greeting'].update(unknown='x'),
    lambda d:d.update(domain_groups=[]),
    lambda d:d['domain_groups'][0].update(patterns=[None]),
])
def test_invalid_settings_fail_without_fallback(tmp_path,change):
    d=settings.load_document();change(d);p=tmp_path/'filter_digest.json';p.write_text(json.dumps(d))
    with pytest.raises(ValueError):settings.load_rules(p)


def test_duplicate_keys_and_missing_file(tmp_path):
    p=tmp_path/'filter_digest.json';p.write_text('{"schema_version":1,"schema_version":1}')
    with pytest.raises(ValueError,match='Duplicate'):settings.load_rules(p)
    with pytest.raises(FileNotFoundError):settings.load_rules(tmp_path/'missing.json')


def test_settings_drive_vocabulary_and_thresholds_without_changing_algorithm(tmp_path):
    d=settings.load_document();d['roundup_word_prefixes'].append('CUSTOM NEWS PACKET')
    p=tmp_path/'filter_digest.json';p.write_text(json.dumps(d));rules=settings.load_rules(p)
    text='CUSTOM NEWS PACKET\n\nGold climbs with rising demand across the entire bullion market today.\n\nApple reports earnings and revenue growth across its entire business today.\n\nBitcoin sees strong demand from investors across digital exchanges today.'
    assert classify(text)['decision']=='keep'
    assert classify(text,rules=rules)['decision']=='skip'


def test_metadata_handoff_changes_no_decisions(tmp_path):
    db=tmp_path/'raw.db';s=MessageStorage(db)
    s.upsert_messages([ChannelMessage(CHANNEL,1,datetime(2026,1,1,tzinfo=timezone.utc),'Gold rises after investment demand improves today.',1,())])
    build(db,tmp_path/'parent');migrate(db);pipeline.prepare(db,tmp_path/'combined');pipeline.install(db,tmp_path/'combined')
    parent=json.loads(Path('research/filters/marketfeed_digest_duplicate_20261104_v2/proposal.json').read_text())['policy']
    with pipeline.connect(db) as c:
        c.execute('UPDATE message_filters_current SET policy_hash=?',(PARENT_POLICY,))
        c.execute('UPDATE message_duplicate_filter_state SET policy_json=?,policy_hash=?',(canonical(parent),PARENT_POLICY))
        c.execute("UPDATE duplicate_filter_runtime SET processor_version='message-filter-pipeline-v1',processor_sha256=?",
                  (text_hash(canonical(parent['source_sha256'])),))
        state=c.execute('SELECT * FROM message_duplicate_filter_state').fetchone()
        raw=list(pipeline.source_rows(c,CHANNEL));last=[raw[-1][1],raw[-1][0]]
        proof={'status':'passed','decision_changes':0,'reason_changes':0,'settings_sha256':EXPORTED_SETTINGS,
               'current_source_sha256':pipeline.fingerprints(),'parent_policy_hash':PARENT_POLICY,
               'parent_processed_count':state['message_count'],'decision_rows_sha256':decision_hash(c),
               'rows_checked':len(raw),'source_input_digest':rows_digest(raw),'last':last}
        before=decision_hash(c)
    file=tmp_path/'proof.json';file.write_text(json.dumps(proof))
    # The old zero-change adapter must not promote a different v2 algorithm.
    with pytest.raises(ValueError):adopt(db,file,tmp_path/'handoff')
    with pipeline.connect(db) as c:assert decision_hash(c)==before
