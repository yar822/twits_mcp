import json
from pathlib import Path

from twits_mcp import judged_datasets_v2 as judge
from twits_mcp import worldview_store
from worldview_create import background_publication as background


async def test_toolkit_matches_reads_and_hot_loads_publication_changes(monkeypatch):
    from twits_mcp import server

    async def call(name, args):
        result = await server.mcp.call_tool(name, args)
        return json.loads(result[0].text)

    async def verify(expected_background, expected_judge, expected_worldview):
        result = await call('list_worldview_toolkit', {'asset': 'gold'})
        tools = result['tools']
        gold = next(row for row in tools['background']['assets'] if row['channel'] == 'marketfeed')
        actual = await call('get_asset_background', {
            'instrument': 'GC1!', 'channel': 'marketfeed', 'start': '2026-08-28',
            'end': '2026-08-28T00:00:00Z', 'as_of': '2026-08-29'})
        assert gold['default_version'] == actual['background_version'] == expected_background
        assert next(row for row in gold['versions'] if row['is_default'])['snapshot_id'] == actual['rule_version']

        current = tools['judge']['assets'][0]
        actual = await call('get_judged_messages', {'asset': 'gold', 'limit': 1})
        assert current['default_configuration_version'] == actual['resolved']['configuration_version'] == expected_judge
        assert current['default_snapshot_id'] == actual['resolved']['dataset_id']

        current = tools['worldview']['assets'][0]
        actual = await call('get_worldview', {'asset': 'gold', 'as_of': '2026-11-12'})
        assert current['default_construction_version'] == actual['manifest']['construction_version'] == expected_worldview
        assert actual['manifest']['worldview_id'] in {
            row['snapshot_id'] for version in current['versions'] if version['is_default']
            for row in version['snapshots']}
        return result

    project = server.settings.project_root
    background_index, _ = background.read_index(project)
    judge_registry = json.loads((project / judge.PUBLICATION).read_bytes())
    worldview_registry = worldview_store.publication_config(project=project)
    original_judge = judge_registry['default_configurations']['gold']
    original_worldview = worldview_registry['default_construction_versions']['gold']
    actual = await verify('v4', original_judge, original_worldview)
    restricted = {'text', 'raw_text', 'messages', 'keywords', 'retrieval_rules', 'source_path', 'manifest_path'}
    def keys(value):
        if isinstance(value, dict):
            return set(value) | set().union(*(keys(v) for v in value.values()))
        if isinstance(value, list):
            return set().union(*(keys(v) for v in value))
        return set()
    assert not (keys(actual) & restricted)
    assert set((await call('list_worldview_toolkit', {'tool': 'judge'}))['tools']) == {'judge'}

    alternate_judge = next(key for key in judge_registry['configuration_datasets']['gold'] if key != original_judge)
    alternate_worldview = next(
        version['version'] for version in actual['tools']['worldview']['assets'][0]['versions']
        if version['version'] != original_worldview and version['version'].startswith('gold-light-worldview-v2.5.4'))
    background_index['gold_marketfeed_default'] = 'v3'
    judge_registry['default_configurations']['gold'] = alternate_judge
    worldview_registry['default_construction_versions']['gold'] = alternate_worldview
    replacements = {
        (project / background.INDEX).resolve(): background_index,
        (project / judge.PUBLICATION).resolve(): judge_registry,
        (project / 'config/worldview_publication.json').resolve(): worldview_registry,
    }
    read_bytes = Path.read_bytes
    def read_registry(path):
        if path.resolve() in replacements:
            return json.dumps(replacements[path.resolve()]).encode()
        return read_bytes(path)
    read_text = Path.read_text
    def read_registry_text(path, *args, **kwargs):
        if path.resolve() in replacements:
            return json.dumps(replacements[path.resolve()])
        return read_text(path, *args, **kwargs)
    monkeypatch.setattr(Path, 'read_bytes', read_registry)
    monkeypatch.setattr(Path, 'read_text', read_registry_text)
    await verify('v3', alternate_judge, alternate_worldview)
