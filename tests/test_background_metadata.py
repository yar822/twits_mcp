import copy
import json
from pathlib import Path

import pytest

from worldview_judge import background_protocol as p
from twits_mcp import worldview_harness as h, worldview_story_grouped as baseline


TEXT = 'Gold fell 3% yesterday because of higher yields.'


def entry():
    return {'m': 0, 's': 'E', 'o': [{'k': 'retrospective_explanation', 'd': 'down',
        'move': 'Gold fell 3%', 'cause': 'higher yields', 'link': TEXT, 'time': 'yesterday'}]}


def target(text=TEXT):
    return {'source_id': 'marketfeed:1', 'at': '2026-08-24T00:00:00Z', 'text': text}


def test_exact_source_attribution_and_reported_period():
    source = target()
    result = p.decode_metadata([entry()], source)[0]
    assert result['eligible'] and result['status'] == 'explained_move'
    assert result['source_id'] == 'marketfeed:1'
    observation = result['observations'][0]
    assert observation['direction'] == 'down'
    for key in ('move', 'cause', 'link', 'reported_period'):
        span = observation[key]
        assert source['text'][span['start']:span['end']] == span['text']


@pytest.mark.parametrize('status', ['P', 'N', 'U'])
def test_nonpositive_statuses_cannot_fabricate_observations(status):
    result = p.decode_metadata([{'m': 0, 's': status, 'o': []}], target())[0]
    assert not result['eligible'] and not result['observations']
    bad = entry(); bad['s'] = status
    with pytest.raises(ValueError):
        p.decode_metadata([bad], target())


@pytest.mark.parametrize('mutate', [
    lambda r: r['o'][0].update(cause='invented Fed hike'),
    lambda r: r['o'][0].update(link='Gold fell because of inflation'),
    lambda r: r['o'][0].update(time='last week'),
    lambda r: r['o'][0].update(d='guaranteed_down'),
    lambda r: r.update(m=True),
    lambda r: r.update(o=[]),
])
def test_invalid_metadata_is_rejected(mutate):
    raw = entry(); mutate(raw)
    with pytest.raises(ValueError):
        p.decode_metadata([raw], target())


def test_full_digest_beyond_old_quote_span_cap_is_available():
    text = 'Other news. ' * 160 + '\n' + TEXT
    row = p.decode_metadata([entry()], target(text))[0]
    assert row['observations'][0]['link']['start'] > 1120


def test_packet_member_and_baseline_cannot_supply_another_sources_cause():
    t = {'event_packet': {'members': [dict(id='marketfeed:1', at='2026-08-24', text='Gold fell 3%.'),
                                    dict(id='marketfeed:2', at='2026-08-24', text='Treasury yields rose.')],
                         'baseline': [dict(id='marketfeed:0', at='2026-08-23', text=TEXT)]}}
    with pytest.raises(ValueError, match='own-source'):
        p.decode_metadata([entry(), {'m': 1, 's': 'N', 'o': []}], t)
    with pytest.raises(ValueError, match='exactly one'):
        p.decode_metadata([{'m': 0, 's': 'P', 'o': []}], t)
    with pytest.raises(ValueError, match='duplicate'):
        p.decode_metadata([{'m': 0, 's': 'P', 'o': []}, {'m': 0, 's': 'N', 'o': []}], t)


def test_opt_in_integration_preserves_base_judgment_fields():
    fixture = json.loads((Path(__file__).parent / 'fixtures/gold_worldview_v3_source.json').read_text(encoding='utf8'))
    payload, raw = fixture['payload'], fixture['raw']
    expected, old_errors = baseline.decode('judge', raw, payload)
    candidate = copy.deepcopy(raw)
    byalias = {t['i']: t for t in payload['targets']}
    for row in candidate['r']:
        row['bg'] = [{'m': m, 's': 'N', 'o': []} for m, _ in enumerate(p.sources(byalias[row['i']]))]
    result, errors = p.decode('judge', candidate, payload)
    assert not old_errors and not errors
    for alias, row in result.items():
        assert {k: v for k, v in row.items() if k not in ('asset_background', 'background_schema_version')} == expected[alias]
    assert h.protocol_for({'wire_protocol': 'story-v2-background'}) is p
    assert h.protocol_for({'wire_protocol': 'story-v2-grouped'}) is baseline
    missing, errors = p.decode('judge', raw, payload)
    assert not missing and len(errors) == len(expected)


def test_selection_and_dedup_prompts_remain_unchanged():
    for stage in ('selection', 'dedup'):
        assert p.prompt(stage, 'GC1!', 'criteria') == baseline.prompt(stage, 'GC1!', 'criteria')
    assert 'SOURCE BACKGROUND METADATA' in p.prompt('judge', 'GC1!', 'criteria')
