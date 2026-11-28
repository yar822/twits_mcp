from tests.asset_reader_test_support import preserved_asset_tool
"""Cached Sonnet publication and in-process MCP dispatch; no service or model."""
import importlib.util
import json
from dataclasses import replace
from pathlib import Path

import pytest

from twits_mcp import worldview_harness as h
from twits_mcp.config import load_settings
from twits_mcp.gold_story_judge import read_jsonl
from twits_mcp.sonnet_gold_archive import SonnetGoldArchive, publish, VIEW
from twits_mcp.worldview_archive import sha
from test_glm_gold_archive import setup as glm_setup, PERIOD

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    monkeypatch.setattr(h.urllib.request, 'urlopen', lambda *a, **k: pytest.fail('No provider calls'))
    monkeypatch.delenv('GOLD_SON55_LOW_DATASET', raising=False)


def setup(tmp_path):
    source, old = glm_setup(tmp_path)
    old_hashes = {str(p):sha(p.read_bytes()) for p in old.rglob('*') if p.is_file()}
    for name in ('manifest.json', 'summary.json', 'execution.json'):
        value = h.load(source/name)
        value.update(backend='claude_cli', model='claude-sonnet-5-5', reasoning_effort='low')
        if name == 'manifest.json':
            value.update(version='v2_son55_low', prompt_layout='fixed_system_v1')
        h.save(source/name, value)
    rows = read_jsonl(source/'judgments.jsonl')
    for i,row in enumerate(rows):
        row.update(model='claude-sonnet-5-5', backend='claude_cli', run_version='v2_son55_low',
                   inherited_from_parent=i==0, prompt_layout='legacy' if i==0 else 'fixed_system_v1')
    h.rows(source/'judgments.jsonl', rows)
    h.save(source/'inherited_checkpoints.json', {})
    h.save(source/'artifact_hashes.json', {n:sha((source/n).read_bytes()) for n in ('summary.json','judgments.jsonl')})
    output = tmp_path/'worldview_output/gold_v3_son55_low'
    publish(source, output)
    assert all(sha(Path(p).read_bytes())==digest for p,digest in old_hashes.items())
    return source, output


def test_thresholds_pending_provenance_and_packet_time(tmp_path):
    source,out=setup(tmp_path); reader=SonnetGoldArchive(out)
    before=sha((source/'judgments.jsonl').read_bytes())
    for level,total in [('high',1),('medium',2),('low',3)]:
        q=reader.query(**PERIOD,classification=level)
        assert q['view']==VIEW and q['total_count']==total
        assert q['judgment_pending_summary']['total']==3
        assert q['upstream_pending_summary']['total']==1
        assert all(r['classification'] is None for r in q['review_pending'])
        failed=next(r for r in q['review_pending'] if r['processing_status']=='processing_failed')
        assert failed['classification_available_at_utc'] is None
        assert failed['processing_failure_available_at_utc']=='2026-10-23T08:01:00Z'
        assert q['worldview_summary']['backend']=='claude_cli'
        assert q['worldview_summary']['run_version']=='v2_son55_low'
        inherited=next(r for r in q['messages'] if r['classification']=='high')
        assert inherited['inherited_from_parent']
        assert inherited['prompt_layout']=='legacy'
        assert q['sync']['fetched']==q['worldview_summary']['new_api_calls']==0
    assert reader.query(start='2026-08-03T12:00:00Z',end='2026-08-03T12:00:59Z')['count']==0
    assert reader.query(start='2026-08-03T15:01:00+03:00',end='2026-08-03T15:01:00+03:00')['count']==1
    first=reader.query(**PERIOD,classification='low',limit=2)
    second=reader.query(**PERIOD,classification='low',limit=2,cursor=first['next_cursor'])
    assert second['count']==1 and not second['has_more']
    with pytest.raises(ValueError,match='cursor'):
        reader.query(**PERIOD,classification='high',limit=2,cursor=first['next_cursor'])
    assert before==sha((source/'judgments.jsonl').read_bytes())
    h.save(out/'manifest.json', {'version':'another-view'})
    with pytest.raises(ValueError,match='overwrite'):publish(source,out)


async def test_schema_and_dispatch_without_server(tmp_path,monkeypatch):
    import twits_mcp.config as config
    setup(tmp_path)
    settings=replace(load_settings(ROOT/'config.yaml'),project_root=tmp_path,database_path=tmp_path/'test.sqlite3')
    monkeypatch.setattr(config,'load_settings',lambda:settings)
    spec=importlib.util.spec_from_file_location('twits_mcp._sonnet_test_server',ROOT/'src/twits_mcp/server.py')
    server=importlib.util.module_from_spec(spec);spec.loader.exec_module(server)
    class NoSync:
        async def ensure_range(self,*a,**kw):pytest.fail('No Telegram sync')
    for service in server.services.values():service.synchronizer=NoSync()
    asset_tool = await preserved_asset_tool(server)
    schema = asset_tool.inputSchema
    assert VIEW in schema['properties']['view']['enum']
    assert VIEW in schema['properties']['classification']['description']
    for channel in (None,'all','marketfeed'):
        result=await asset_tool.call_tool('asset_twits',dict(instrument='COMEX:GC1!',view=VIEW,
            channel=channel,format='structured',**PERIOD))
        q=json.loads(result[0].text)
        assert q['total_count']==1 and q['judgment_pending_summary']['total']==3
    with pytest.raises(ValueError,match='GC1!'):
        await server.services['marketfeed'].asset_twits('NQ1!',view=VIEW)
    with pytest.raises(ValueError,match='marketfeed'):
        await server.services['markettwits'].asset_twits('GC1!',view=VIEW,channel='markettwits')
    with pytest.raises(ValueError,match='legacy'):
        await server.services['marketfeed'].asset_twits('GC1!',view=VIEW,min_relevance='direct')
