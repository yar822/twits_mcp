import json
from pathlib import Path

import pytest

from worldview_create.background_single_story_v2 import headline_exclusion_reason
from worldview_create.background_evidence import get_asset_background


@pytest.mark.parametrize('text',[
    'Gold rises\n\nING Economics attributes the move to investment demand.',
    'Gold analysis\n\n'+'Central banks buy bullion. '*100,
    'Fed cuts rates\n\n- Gold rises\n\n- Stocks rise\n\n- Dollar falls',
    'US MARKET OPEN: Gold rises after CPI',
    '[PODCAST] Gold rises after CPI',
    'Gold rises\n\nDollar falls after the same CPI report.',
])
def test_length_layout_labels_and_common_catalyst_alone_never_exclude(text):
    assert headline_exclusion_reason(text) is None


def test_real_ing_wgc_and_other_analyses_restored_compilations_stay_excluded():
    path=Path('worldview_judge/results/gold/gold_v6_2_1_consolidated_no_digests_20261028_v2/decisions.jsonl')
    originals={r['source_id']:r for r in map(json.loads,path.read_text(encoding='utf8').splitlines())}
    result=get_asset_background('GC1!','marketfeed',-1001263412188,'2025-03-01',
        '2026-10-20T11:44:14.977930Z','2026-10-21')
    messages={r['source_id']:r for r in result['messages']}
    for i in [821550,654161,886999,876210,722707]:
        key=f'marketfeed:{i}'
        assert messages[key]['text']==originals[key]['text']
        assert headline_exclusion_reason(originals[key]['text']) is None
    # Valid single-topic analysis still loses its later wording duplicate.
    assert headline_exclusion_reason(originals['marketfeed:622068']['text']) is None
    assert 'marketfeed:622068' not in messages
    for i in [663070,753403,898745,685147,898738,858348,884369,918084,858340,845935,
              989017,988258,819176,939421]:
        key=f'marketfeed:{i}'
        assert key not in messages
        assert headline_exclusion_reason(originals[key]['text'])
    assert result['count']==553
    assert result['headline_policy']=='background-single-story-v2'
    assert result['new_model_calls']==result['telegram_fetches']==0
