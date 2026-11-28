"""Offline checks for the v2.9.7 judge binding and reversal retrieval."""
import hashlib
import json
from pathlib import Path

import pytest

from research.llm_benchmarks.worldview_retrieval_v2 import compiled, hits


ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT/'config/worldview_judging'
STEM = 'light_worldview_judge_v2_9_7'
MARKER = b'FROZEN MECHANISM REFERENCE:'


def load(path):
    return json.loads(path.read_bytes())


@pytest.fixture(scope='module')
def bundle():
    return load(CONFIG/f'{STEM}_world257reviewed_v2.json')


def test_prepared_calibration_prefix_retains_frozen_reference_and_contract(bundle):
    parent = load(CONFIG/'light_worldview_judge_v2_9_6_world257reviewed_v2.json')
    prompt = (CONFIG/bundle['prompt']['path']).read_bytes()
    prefix = (ROOT/bundle['prepared_pair']['system_prompt_path']).read_bytes()
    base, reference = prefix.split(MARKER, 1)
    assert base.strip() == prompt.strip()
    assert hashlib.sha256(prefix).hexdigest() == bundle['prepared_pair']['system_prompt_sha256']
    assert reference == (ROOT/parent['prepared_pair']['system_prompt_path']).read_bytes().split(MARKER, 1)[1]
    assert bundle['ordered_fields'] == parent['ordered_fields']
    assert bundle['validator'] == parent['validator']
    assert b'Reconcile worldview drift' in prompt
    assert b'A single release, proposal or attributed claim can' in prompt
    assert b'Apply the same test to a material easing or reversal' in prompt


@pytest.mark.parametrize(('headline', 'topics'), [
    ('Gold rose after Trump held off on fresh Iran strikes following requests from Qatar, Saudi Arabia and the UAE.',
     ['armed_conflict_geopolitics']),
    ('Brent held above $100 after Trump threatened to intensify the conflict with Iran following Houthi attacks on Saudi oil tankers; the dollar rose and gold fell.',
     ['armed_conflict_geopolitics']),
    ('Houthi attacks cease and tanker traffic through the Red Sea resumes at normal levels.',
     ['armed_conflict_geopolitics']),
    ('The ceasefire ends and Iran resumes missile strikes.', ['armed_conflict_geopolitics']),
    ('US CPI falls well below forecasts, reversing the prior increase.', ['us_data_fed_rate_path']),
    ('Tariffs on gold bullion are lifted and normal shipments resume.', ['gold_specific_market_rules']),
    # Document uncovered material-reversal candidates under this exact binding.
    ('The Strait of Hormuz reopens and oil tanker traffic returns to normal after a week of disruption.', []),
    ('The last shipping restrictions were lifted and freight traffic returned to normal.', []),
])
def test_bound_worldview_reversal_retrieval(headline, topics, bundle):
    reference = ROOT/bundle['pending_worldview']['selected_reference_path']
    worldview_path = reference.with_name('worldview.json')
    assert hashlib.sha256(worldview_path.read_bytes()).hexdigest() == bundle['prepared_pair']['worldview_sha256']
    worldview = load(worldview_path)
    assert hits(headline, compiled(worldview['result']['topics'])) == topics
