import asyncio
import hashlib
import json
from pathlib import Path
import shutil

import pytest

from twits_mcp import judged_messages as j


@pytest.fixture(autouse=True)
def original_immutable_publication(tmp_path,monkeypatch):
    """Keep original snapshot regressions stable when the active publication advances."""
    relative='worldview_output/gold_light_judge28_no_digests_20261028_v1/manifest.json'
    manifest=json.loads((j.PROJECT/relative).read_text())
    for name in [relative,manifest['messages_path']]:
        target=tmp_path/name;target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(j.PROJECT/name,target)
    mapping=tmp_path/j.PUBLICATION;mapping.parent.mkdir(parents=True,exist_ok=True)
    mapping.write_text(json.dumps({'current':{'gold':{'manifest_path':relative,
        'manifest_sha256':hashlib.sha256((tmp_path/relative).read_bytes()).hexdigest()}}}))
    original_query=j.query
    def frozen_query(**kwargs):
        kwargs.setdefault('project',tmp_path)
        return original_query(**kwargs)
    monkeypatch.setattr(j,'query',frozen_query)


def test_published_counts_grades_and_pending_are_distinct():
    r = j.query()
    assert r['total_count'] == 9627
    assert r['dataset']['judge_version'] == 'light-worldview-judge-v2.8-draft'
    assert r['dataset']['status_counts'] == {'judged':9627,'technical_pending':78}
    assert j.query(strength='high')['total_count'] == 333
    assert j.query(strength='medium')['total_count'] == 3486
    assert j.query(kind='uncertain')['total_count'] == 112
    pending = j.query(status='technical_pending')
    assert pending['total_count'] == 78
    assert all(r['strength'] is None and r['classification_available_at_utc'] is None
               and r['kind'] is None and r['technical_error'] for r in pending['messages'])
    assert r['new_model_calls'] == r['telegram_fetches'] == 0


def test_complete_pagination_matches_cleaned_data_and_never_exposes_removed_ids():
    source = j.PROJECT/'worldview_judge/results/gold/gold_light_judge28_world254reviewed_20251020_20260220_low_20261028_no_digests_v1'
    manifest = json.loads((source/'manifest.json').read_text())
    originals = {r['source_id']:r for r in map(json.loads,(source/'combined_judgments.jsonl').read_text(encoding='utf8').splitlines())}
    all_rows = []
    cursor = None
    while True:
        page = j.query(status='all',limit=500,cursor=cursor)
        all_rows.extend(page['messages'])
        cursor = page['next_cursor']
        if cursor is None:
            break
    ids = [r['source_id'] for r in all_rows]
    assert len(ids) == len(set(ids)) == 9705
    assert not set(ids) & set(manifest['excluded_source_ids'])
    assert set(manifest['manually_retained_short_title_ids']) <= set(ids)
    for row in all_rows:
        if row['status'] == 'judged':
            assert {k:row[k] for k in manifest['output_fields']} == originals[row['source_id']]


def test_filters_utc_whole_end_day_ids_and_unavailable_coverage():
    a = j.query(start='2025-10-20',end='2025-10-20',limit=500)
    b = j.query(start='2025-10-20T03:00:00+03:00',end='2025-10-20T23:59:59.999999Z',limit=500)
    assert a['messages'] == b['messages'] and a['total_count'] > 0
    item = a['messages'][0]
    exact = j.query(source_ids=[item['source_id']])
    assert exact['total_count'] == 1 and exact['messages'][0] == item
    assert j.query(source_ids=[])['total_count'] == 0
    assert j.query(start='2026-03-01',end='2026-03-02')['total_count'] == 0
    assert j.query(start='2026-03-01',end='2026-03-02')['requested_outside_coverage']
    with pytest.raises(ValueError,match='No published'):
        j.query(asset='oil')
    with pytest.raises(ValueError,match='start'):
        j.query(start='2026-03-01',end='2025-01-01')


def test_cursor_is_bound_to_filters_limit_and_snapshot_and_cache_is_not_mutable():
    first = j.query(limit=2)
    for kwargs in [{'limit':3},{'strength':'high','limit':2},{'source_ids':[],'limit':2}]:
        with pytest.raises(ValueError,match='Cursor'):
            j.query(cursor=first['next_cursor'],**kwargs)
    first['messages'][0]['text'] = 'modified by caller'
    first['messages'][0]['topics'].append('invalid')
    assert j.query(limit=2)['messages'][0]['text'] != 'modified by caller'
    assert 'invalid' not in j.query(limit=2)['messages'][0]['topics']


@pytest.mark.parametrize('target',['manifest','messages'])
def test_corruption_fails_closed(tmp_path,target):
    publication = json.loads((j.PROJECT/j.PUBLICATION).read_text())
    entry = publication['current']['gold']
    manifest_path = j.PROJECT/entry['manifest_path']
    manifest = json.loads(manifest_path.read_text())
    for relative in [j.PUBLICATION,entry['manifest_path'],manifest['messages_path']]:
        p = tmp_path/relative
        p.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(j.PROJECT/relative,p)
    j.query(project=tmp_path,limit=1)
    path = tmp_path/(entry['manifest_path'] if target=='manifest' else manifest['messages_path'])
    with path.open('ab') as f:
        f.write(b' ')
    with pytest.raises(ValueError,match='hash mismatch'):
        j.query(project=tmp_path,limit=1)


def test_mcp_tool_registration_schema_and_in_process_call():
    from twits_mcp.server import mcp
    async def check():
        tools = await mcp.list_tools()
        tool = next(t for t in tools if t.name == 'get_judged_messages')
        assert tool.inputSchema['properties']['limit']['maximum'] == 500
        response = await mcp.call_tool('get_judged_messages',{'strength':'high','limit':1})
        if isinstance(response,tuple):
            content, structured = response
            assert structured['total_count'] == j.query(project=j.PROJECT,strength='high',limit=1)['total_count']
        else:
            assert str(j.query(project=j.PROJECT,strength='high',limit=1)['total_count']) in str(response)
    asyncio.run(check())
