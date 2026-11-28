import json
from pathlib import Path

import pytest

from worldview_create.background_headlines_v1 import headline_exclusion_reason
from worldview_create.background_evidence import get_asset_background

ROOT = Path(__file__).resolve().parents[1]
FLAGGED = {663070,753403,898745,685147,898738,858348,884369,918084,858340,845935,654161}


@pytest.mark.parametrize('text', [
    'Gold rises as the dollar weakens after CPI.',
    'Gold and oil rise after the same geopolitical shock; stocks fall.',
    '#BREAKING\nGold rises after CPI.\n#GOLD $XAUUSD ...',
    'First Squawk\nGold steady; Middle East tensions support - WSJ\ntweet',
])
def test_real_headlines_and_metadata_survive(text):
    assert headline_exclusion_reason(text) is None


@pytest.mark.parametrize('text', [
    'TOP OVERNIGHT NEWS\n\nGold rises after CPI.\n\nOil falls.',
    '🎧[PODCAST]🎧\nUS MARKET OPEN: Gold rises',
    'Gold demand rises: WGC\nInvestment demand doubled while jewellery fell.',
    'Gold rises after CPI.\n\nOil falls after inventory data.',
    'Gold report: ' + 'demand increased ' * 121,
])
def test_compilations_reports_and_multiple_headlines_excluded(text):
    assert headline_exclusion_reason(text)


def test_actual_user_examples_and_full_original_text_accounting():
    path=ROOT/'worldview_judge/results/gold/gold_v6_2_1_consolidated_no_digests_20261028_v2/decisions.jsonl'
    rows=[json.loads(line) for line in path.read_text(encoding='utf8').splitlines()]
    examples=[r for r in rows if int(r['source_id'].split(':')[-1]) in FLAGGED]
    assert len(examples)==11
    assert all(headline_exclusion_reason(r['text']) for r in examples)
    result=get_asset_background('GC1!','marketfeed',-1001263412188,'2025-03-01',
        '2026-10-20T11:44:14.977930Z','2026-10-21')
    assert result['count']==553
    assert sum(result['source_status_counts'].values())==len(rows)==3479
    original={r['source_id']:r for r in rows}
    assert not (FLAGGED-{654161}) & {int(r['source_id'].split(':')[-1]) for r in result['messages']}
    for message in result['messages']:
        assert message['text']==original[message['source_id']]['text']
        assert message['reason']==original[message['source_id']]['reason']
