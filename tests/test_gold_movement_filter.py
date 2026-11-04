"""Regression cases for missed language; no model calls."""
import hashlib
import json
from pathlib import Path

import pytest

from worldview_create.evidence_candidates import DEFAULT_PROFILE, candidate_reason


@pytest.fixture
def profile():
    return json.loads(DEFAULT_PROFILE.read_text(encoding='utf8'))


CASES = json.loads((Path(__file__).parent/'fixtures/gold_movement_filter_misses.json').read_text(encoding='utf8'))
SECOND_REVIEW_CASES = json.loads((Path(__file__).parent/'fixtures/gold_movement_filter_v2_4_misses.json').read_text(encoding='utf8'))


@pytest.mark.parametrize('source', CASES + SECOND_REVIEW_CASES, ids=[r['source_id'] for r in CASES + SECOND_REVIEW_CASES])
def test_actual_archive_misses_are_retrieved(profile, source):
    assert candidate_reason(source['text'], profile) == 'candidate'


@pytest.mark.parametrize('response', [
    'increases', 'increased', 'increasing', 'decreases', 'decreased', 'decreasing',
    'dips', 'dipped', 'dipping', 'spikes', 'spiked', 'spiking',
    'tanks', 'tanked', 'tanking', 'sheds', 'shedding', 'leaps', 'leapt', 'leaping',
    'plunges', 'plunged', 'plunging', 'surges', 'surged', 'surging', 'gaining',
    'rockets', 'rocketed', 'rocketing', 'pulls back', 'pulled back', 'pulling back',
    'pull-back', 'pullback', 'breaks', 'broke', 'broken', 'breaking',
    'breaches', 'breached', 'breaching', 'touches', 'touched', 'touching',
    'reverses', 'reversed', 'reversing', 'dives', 'dived', 'diving', 'dove',
    'wipes out gains', 'wiped out gains', 'hitting a peak', 'sitting near a peak',
    'is at an all time high', 'is at an all-time low', 'is range-bound',
    'appreciates', 'appreciated', 'appreciating', 'depreciates', 'depreciating',
    'punches through a price level', 'goes through the roof', 'is underpinned',
    'is lifted', 'is driven', 'shoots past a milestone', 'is in an uptrend',
    'is at record-high prices',
    'crosses a milestone', 'crossed a milestone', 'crossing a milestone',
    'pierces resistance', 'pierced resistance', 'piercing resistance',
    'clears a milestone', 'cleared a milestone', 'clearing a milestone',
    'overtakes a milestone', 'overtook a milestone', 'overtaking a milestone',
    'reclaims a price level', 'reclaimed a price level', 'reclaiming a price level',
    'is advancing', 'is bouncing', 'is at a record', 'is at the record',
    'is boosted', 'was sent to a record', 'is in a winning run',
])
def test_grammatical_forms_preserve_retrieval(profile, response):
    assert candidate_reason(f'Gold {response} after a CPI release.', profile) == 'candidate'


@pytest.mark.parametrize('text,expected', [
    ('Gold investment briefing on tomorrow’s CPI release.', 'no_movement_or_price_state_cue'),
    ('A policymaker discusses gold reserves.', 'no_movement_or_price_state_cue'),
    ('Oil increases after a supply cut.', 'no_asset_mention'),
    ('Gold Fields earnings increase after a merger.', 'non_price_subject'),
    ('An athlete won a gold medal after breaking a record.', 'non_price_subject'),
    ('UK trade balance ex precious metals decreased.', 'non_price_subject'),
])
def test_nonprice_and_asset_checks_stay_in_place(profile, text, expected):
    assert candidate_reason(text, profile) == expected


def test_previous_profile_immutable_and_only_retrieval_vocabulary_changes(profile):
    old = DEFAULT_PROFILE.with_name('gold_evidence_candidates_v2_5.json')
    assert hashlib.sha256(old.read_bytes()).hexdigest() == profile['parent_profile_sha256']
    previous = json.loads(old.read_text(encoding='utf8'))
    for key in ('asset_pattern', 'non_price_subject_pattern', 'channel_id', 'instrument'):
        assert profile[key] == previous[key]
    legacy = json.loads(DEFAULT_PROFILE.with_name('gold_evidence_candidates_v2_1.json').read_text(encoding='utf8'))
    assert candidate_reason('Gold prices increased after US CPI data.', legacy) == 'no_movement_or_price_state_cue'


@pytest.mark.parametrize('text', [
    'GOLD PUNCHES THROUGH $3,800 AN OUNCE AS RISK OF US SHUTDOWN RATTLES MARKETS',
    'CONCERNS OVER A PROLONGED US GOVERNMENT SHUTDOWN AND FED RATE CUTS BETS UNDERPIN THE GOLD PRICE',
    'CHINA IS PLAYING A KEY ROLE IN THE PRICE OF GOLD GOING THROUGH THE ROOF',
    'RETAIL INVESTORS HELP DRIVE GOLD AND US STOCKS TO BUBBLE TERRITORY',
    'SPOT GOLD CROSSES $4,900 PER OUNCE FOR FIRST TIME',
])
def test_second_pass_archive_idioms_are_retrieved(profile, text):
    assert candidate_reason(text, profile) == 'candidate'


@pytest.mark.parametrize('text', [
    'U.S. shutdown deal passed in Senate boosts Gold and stock markets.',
    'Safe-haven buying sends Gold to record.',
    'A rate cut sent Gold to record.',
    '$750 billion added to Gold market cap today.',
])
def test_reverse_attribution_and_market_cap_additions(profile, text):
    assert candidate_reason(text, profile) == 'candidate'
