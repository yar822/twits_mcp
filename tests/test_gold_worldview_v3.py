import json
from pathlib import Path

from twits_mcp.gold_worldview_v3 import build_cards, build_model_payload, canonical_payload, prompt
from twits_mcp.worldview_story_grouped import decode

ROOT=Path(__file__).resolve().parents[1]
FIXTURE=ROOT/'tests/fixtures/gold_worldview_v3_source.json'

def source():
    return json.loads(FIXTURE.read_text(encoding='utf-8'))['payload']

def test_story_alias_and_cross_asset_coverage():
    full=source();cards=build_cards(full)
    assert [c['id'] for c in cards['driver_cards']]==[c['id'] for c in full['worldview']['topics']]
    assert cards['pattern_aliases']==full['worldview']['pattern_aliases']
    assert len(cards['mechanics'])==8
    iran=cards['driver_cards'][0]
    assert {'oil_inflation_policy','haven_protection'} <= set(iran['mechanic_ids'])
    assert {p['direction'] for p in iran['patterns']}=={'positive','negative'}
    assert 'Gold need not be named' in cards['policies']['cross_asset']
    assert cards['state_as_of_utc']==full['worldview']['state_as_of_utc']

def test_conditions_confidence_and_evidence_preserved_without_fabrication():
    full=source();cards=build_cards(full)
    for c,t in zip(cards['driver_cards'],full['worldview']['topics']):
        assert c['influence']['expected_return_percent'] is None
        assert any(e['role']=='example' for e in c['examples'])
        assert any(e['role']!='example' for e in c['examples'])
        assert all(e in t['historical_context'] for e in c['examples'])
        for short,long in zip(c['opposite_links'],t['opposite_pattern_links']):
            assert short['conditions']==long['conditions'][4:]
            assert short['invalid_when']==long['invalid_when'][2:]
            assert short['confidence']=={k:v['level'] for k,v in long['confidence'].items()}
            assert long['conditions'][:4]==cards['policies']['opposite_common_conditions']
            assert long['invalid_when'][:2]==cards['policies']['opposite_common_invalid_when']

def test_compression_does_not_remove_target_context():
    full=source();wire=build_model_payload(full)
    assert wire['targets']==full['targets']==canonical_payload(full)['targets']
    assert len(json.dumps(wire['worldview'])) < len(json.dumps(full['worldview'])) * .6

def test_existing_cached_output_still_decodes_with_identical_metadata():
    full=source();raw=json.loads(FIXTURE.read_text(encoding='utf-8'))['raw']
    before,errors=decode('judge',raw,full);after,new_errors=decode('judge',raw,canonical_payload(full))
    assert not errors and not new_errors
    assert before==after and len(after)==len(full['targets'])

def test_calibration_constraints_are_explicit():
    text=prompt()
    assert 'anticipated' in text
    assert 'Never use another batch target as a baseline' in text
    assert 'For er D/M/T, sc MUST be concrete or other, NEVER unknown' in text
    assert 'An expectation of a future hike is not proof' in text
    assert 'why=1-120 characters' in text
