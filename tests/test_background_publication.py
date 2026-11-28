from dataclasses import replace
import json
from pathlib import Path

import pytest

from twits_mcp import config, workflow_settings
from twits_mcp.mapping import InstrumentMapping
from twits_mcp.service import TwitsService
from worldview_create import background_publication as store


def publish_fixture(project, revision, identifier):
    folder = project / revision
    folder.mkdir()
    text = f'Original Gold headline {identifier}'
    row = dict(source_id=f'marketfeed:{identifier}', publication_time='2026-10-20T01:00:00Z',
               text=text, source_text_sha256=workflow_settings.digest(text.encode()),
               decision='include', reason='Reported measured Gold flow.',
               execution_request_id='request-id', selection_available_at_utc='2026-11-11T01:00:00Z',
               permalink=f'https://t.me/marketfeed/{identifier}')
    decisions = folder / 'decisions.jsonl'
    decisions.write_text(json.dumps(row) + '\n', encoding='utf8')
    def ref(path):
        return dict(path=path.relative_to(project).as_posix(), sha256=workflow_settings.digest(path.read_bytes()))
    scope = dict(start_utc='2026-10-20T00:00:00Z', end_exclusive_utc='2026-10-21T00:00:00Z')
    summary = folder / 'summary.json'
    summary.write_bytes(workflow_settings.encoded(dict(
        scope=scope, files={'decisions.jsonl': ref(decisions)['sha256']}, pending=0, candidate_count=1,
        counts={'include': 1}, prompt='generic_asset_v6_2_9_draft', candidate_preparation='v3.4',
        backend='zcode_cli', model='GLM-5.3', reasoning='low')))
    descriptor = folder / 'publication.json'
    descriptor.write_bytes(workflow_settings.encoded(dict(
        schema=store.SCHEMA, status='complete', revision=revision, instrument='GC1!', channel='marketfeed',
        channel_id=-1001263412188, scope=scope, published_at_utc='2026-11-11T02:00:00Z',
        run_id='test-run', pipeline_version='test-runner', summary=ref(summary), decisions=ref(decisions),
        message_filter={'digest_version': 'marketfeed-digest-v2-structure'})))
    return {'active_revision': revision, 'snapshot': ref(descriptor)}


def test_same_service_hot_loads_new_pointer_and_checks_hashes(tmp_path):
    first = publish_fixture(tmp_path, 'v4-first', 1)
    second = publish_fixture(tmp_path, 'v4-second', 2)
    index_path = tmp_path / store.INDEX
    index_path.parent.mkdir(parents=True)
    index = {'gold_marketfeed_default': 'v4', 'v3': {'active_revision': store.LEGACY_REVISION}}
    index_path.write_bytes(workflow_settings.encoded({**index, 'v4': first}))
    cfg = config.load_settings(Path(__file__).resolve().parents[1] / 'config.yaml').for_channel('marketfeed')
    cfg = replace(cfg, project_root=tmp_path, database_path=tmp_path / 'missing.sqlite3')
    service = TwitsService(cfg, None, None, InstrumentMapping(cfg.mapping_path))
    def read(version=None, as_of='2026-10-21'):
        return service.get_asset_background('COMEX:GC1!', 'marketfeed', '2026-10-20',
                                            '2026-10-20T23:59:59.999999Z', as_of, version)
    assert read()['messages'][0]['source_id'] == 'marketfeed:1'
    assert read()['messages'][0]['duplicate_count'] is None
    assert read()['duplicate_count_status']['available'] is False
    index_path.write_bytes(workflow_settings.encoded({**index, 'v4': second}))
    assert read()['messages'][0]['source_id'] == 'marketfeed:2'
    assert read('v4')['dataset']['revision'] == 'v4-second'
    assert read(as_of='2026-10-20T01:00:00Z')['count'] == 0
    data = tmp_path / 'v4-second' / 'decisions.jsonl'
    data.write_bytes(data.read_bytes() + b' ')
    with pytest.raises(ValueError, match='decisions changed'):
        read()
