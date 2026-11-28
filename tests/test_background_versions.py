"""Version routing and discovered source-selection regressions; no inference."""
import hashlib
import json
from pathlib import Path

import pytest

from worldview_create.background import explanation_spans
from worldview_create import background_judge as judge


@pytest.mark.parametrize('text', [
    'Gold gains on reduced Fed rate hike expectations.',
    'Gold rises on weaker U.S. dollar.',
    'Gold slips as hotter-than-expected U.S. inflation boosts Fed hike bets.',
    'Gold prices climb, likely aided by lower oil prices.',
    'Gold drops under pressure from higher yields and firmer dollar.',
    'Gold steadies as Iran talks temper concerns over Fed rate path.',
    'Gold slumps as US yields take center stage, overshadowing waning hike bets.',
    'Gold climbs amid strong buying momentum.',
    'Gold trades with positive bias; Fed hike bets cap gains ahead of US CPI.',
    'Gold declines; pullback could be due to profit-taking.',
    'Gold little changed after US PPI data, last down 0.5%.',
    'Gold and silver drop — precious metals sold off on hotter-than-expected labor data.',
    'Hotter core PCE and traders pricing a hawkish Fed setup pressured bonds, gold, and risk sentiment.',
    'Lower oil prices helping drive Treasury yields down and gold climbing 0.3%.',
    'Gold surges after U.S. CPI. Gold futures climb on reduced rate expectations.',
])
def test_recovered_explanation_wording(text):
    spans = explanation_spans(text, 'GC1!')
    assert spans
    for span in spans:
        assert text[span['start']:span['end']] == span['text']


@pytest.mark.parametrize('text', [
    'Gold Fields returns more cash to shareholders as earnings jump on higher prices.',
    "China's gold reserves rise as buying pace quickens.",
    'Chinese investors pour $1 billion into gold ETFs as safe-haven demand surges.',
    'The firm says gold can continue rising despite higher real yields.',
    'Easing inflation could ease tightening pressure and support gold.',
    'Higher oil prices could boost inflation and pressure non-yielding gold.',
    'The dollar fell 0.2% as WTI rose 0.4%, gold gained 0.7% and yields fell.',
    'Gold is down 3%, though central-bank buying supports its longer-term appeal as a portfolio hedge.',
    'Gold rose 0.2%, as the metal held above $4,000 though remaining down from before the conflict.',
    'Asian stocks slip as inflation pressures risk sentiment. || Yen gains on BOJ bets, while Gold rises 0.4%.',
    'Gold slipped 0.1%, Bitcoin held steady and the euro remained weak amid European fiscal concerns.',
    'We took our underweight exposure off in Treasuries after the Bessent announcement, bought some gold, already short dollars.',
    'Goldman Sachs continues to see central bank demand as a structural support for gold.',
    'Gold prices stay steady as investors brace for U.S. inflation data.',
])
def test_false_positive_subjects_and_causal_leakage(text):
    assert explanation_spans(text, 'GC1!') == []


@pytest.fixture
def dataset(tmp_path, monkeypatch):
    monkeypatch.setattr(judge, 'PROJECT', tmp_path)
    root = tmp_path / 'worldview_create/background_versions/v2-judge-r1'
    root.mkdir(parents=True)
    text = 'Gold fell because of higher yields.'
    source = {'source_id': 'marketfeed:1', 'at': '2026-08-28T12:00:00Z', 'text': text}
    pending = {'source_id': 'marketfeed:2', 'at': '2026-08-28T13:00:00Z', 'text': 'Gold price only.'}
    inputs = {'payload': {'targets': [source, pending]}}
    row = {'source_id': 'marketfeed:1', 'publication_time': source['at'], 'text': text,
           'eligible': True, 'status': 'explained_move', 'judge_processing_status': 'pending',
           'metadata_available_at_utc': '2026-10-24T00:00:00Z',
           'metadata_context_cutoff_utc': '2026-10-12T00:00:00Z',
           'observations': [{'link': {'text': text, 'start': 0, 'end': len(text)},
                             'move': {'text': 'Gold fell', 'start': 0, 'end': 9},
                             'cause': {'text': 'higher yields', 'start': 21, 'end': 34}, 'reported_period': None}]}
    refs = {}
    for name, file, value in [('inputs', 'inputs.json', json.dumps(inputs)),
                              ('metadata', 'metadata.jsonl', json.dumps(row) + '\n')]:
        path = tmp_path / file
        path.write_text(value, encoding='utf8')
        refs[name] = {'path': file, 'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}
    manifest = {'references': refs, 'start_utc': '2026-08-24T00:00:00Z',
                'end_exclusive_utc': '2026-08-31T00:00:00Z', 'status': 'partial_stopped_on_failure',
                'revision': 'judge-r1', 'judge_protocol': 'frozen-test', 'historical_model_calls': 26}
    (root / 'version.json').write_text(json.dumps(manifest), encoding='utf8')
    return tmp_path


def query(**changes):
    args = dict(instrument='GC1!', channel='marketfeed', channel_id=-1001263412188,
                start='2026-08-28', end='2026-08-28T23:59:59.999999Z', as_of='2026-08-29')
    args.update(changes)
    return judge.get_asset_background(**args)


def test_v2_reads_cached_metadata_preserves_pending_and_cutoff(dataset):
    result = query()
    assert result['background_version'] == 'v2' and result['count'] == 1
    assert result['messages'][0]['judge_processing_status'] == 'pending'
    assert result['review_pending'][0]['eligible'] is None
    assert not result['coverage']['complete']
    assert result['new_model_calls'] == result['telegram_fetches'] == 0
    assert result['dataset']['retrospective']
    result = query(as_of='2026-08-28T12:00:00Z')
    assert result['count'] == 0 and not result['review_pending']


def test_v2_missing_intervals_and_no_fallback(dataset):
    assert query(start='2026-08-23')['coverage']['gaps']
    with pytest.raises(ValueError, match='no inference or fallback'):
        query(instrument='BTCUSD')
    with pytest.raises(ValueError, match='no inference or fallback'):
        query(channel='markettwits')
    (dataset / 'metadata.jsonl').write_text('{}\n', encoding='utf8')
    with pytest.raises(ValueError, match='cached evidence changed'):
        query()


async def test_mcp_routes_v2_without_network_or_inference(dataset, monkeypatch):
    from dataclasses import replace
    import importlib.util
    import socket
    from twits_mcp import config
    root = Path(__file__).resolve().parents[1]
    settings = replace(config.load_settings(root / 'config.yaml'), database_path=dataset / 'archive.sqlite3')
    monkeypatch.setattr(config, 'load_settings', lambda: settings)
    def forbidden(*args, **kwargs):
        pytest.fail('Versioned background queries must not make network requests')
    monkeypatch.setattr(socket, 'create_connection', forbidden)
    spec = importlib.util.spec_from_file_location('twits_mcp._background_versions_server', root / 'src/twits_mcp/server.py')
    server = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(server)
    schema = next(t for t in await server.mcp.list_tools() if t.name == 'get_asset_background').inputSchema
    assert schema['properties']['version']['default'] is None
    assert schema['properties']['version']['anyOf'][0]['enum'] == ['v1', 'v2', 'v3', 'v4']
    result = await server.mcp.call_tool('get_asset_background', {
        'instrument': 'GC1!', 'channel': 'marketfeed', 'start': '2026-08-28',
        'end': '2026-08-29', 'as_of': '2026-08-29', 'version': 'v2'})
    response = json.loads(result[0].text)
    assert response['background_version'] == 'v2' and response['count'] == 1
    assert response['new_model_calls'] == 0 and len(response['review_pending']) == 1


def test_saved_version_snapshots_and_active_implementations_match():
    root = Path(__file__).resolve().parents[1]
    versions = root / 'worldview_create/background_versions'
    index = json.loads((versions / 'index.json').read_text())
    for manifest in versions.glob('*/version.json'):
        data = json.loads(manifest.read_text())
        for name, expected in data['files'].items():
            assert hashlib.sha256((manifest.parent / name).read_bytes()).hexdigest() == expected
    assert (versions / index['v1']['active_revision'] / 'background.py').read_bytes() == (root / 'worldview_create/background.py').read_bytes()
    assert (versions / index['v2']['active_revision'] / 'reader.py').read_bytes() == (root / 'worldview_create/background_judge.py').read_bytes()
    assert (versions / index['v3']['active_revision'] / 'reader.py').read_bytes() == (root / 'worldview_create/background_evidence.py').read_bytes()
