import json
from pathlib import Path
import pytest
from worldview_create.digest_filter import digest_exclusion_reason as old
from worldview_create.digest_filter_v3 import digest_exclusion_reason as new
from worldview_create import evidence_candidates_v3_2 as candidates
from worldview_judge.light_digest_pipeline_v2 import batch_sources

ROOT=Path(__file__).resolve().parents[1]


@pytest.fixture
def actual():
    p=ROOT/'worldview_judge/results/gold/gold_light_judge294_world257reviewed_20251010_20260220_low_20261101_v4_owned_recovery/inputs/all_sources.jsonl'
    return {int(str(r['source_id']).split(':')[-1]):r['text']for r in map(json.loads,p.read_text(encoding='utf8').splitlines())}


@pytest.mark.parametrize('sid',[878196,884416,887841])
def test_known_company_compilations_are_excluded_upfront(actual,sid):
    text=actual[sid]
    assert old(text)is None
    assert new(text)=='multi_company_market_mover_compilation'
    batches,excluded=batch_sources([dict(source_id=sid,text=text)])
    assert not batches and len(excluded)==1
    assert excluded[0]['text']==text


@pytest.mark.parametrize('text',[
    'Gold drops as yields rise - Market Wrap',
    'Morning digest: Fed cuts interest rates',
    'Gold rises after traders digest softer US CPI',
    'US PRE-MARKET MOVERS: $AAPL +2% $NVDA +3% $MSFT +1% after a Fed cut',
    'US PRE-MARKET MOVERS: Gold jumps on CME margin changes',
])
def test_short_real_news_survives(text):
    assert new(text)is None


def test_long_common_catalyst_report_is_not_a_company_compilation():
    text='US PRE-MARKET MOVERS\n\n'+('\n\n'.join(
        f'${ticker} gains after the Fed decision. '+ 'The same policy decision lowered discount rates and lifted the sector. '*9
        for ticker in ['AAPL','NVDA','MSFT']))
    assert new(text)is None


def test_quote_grid_and_long_single_company_updates_are_not_multiple_stories():
    grid='US PRE-MARKET MOVERS\n\n$AAPL +2% $NVDA +3% $MSFT +1%\n\n'+('Sector price reaction. '*80)+'\n\nNo independent corporate developments reported.'
    assert new(grid)is None
    single='US PRE-MARKET MOVERS\n\n'+'\n\n'.join('$AAPL EPS report. '+'One company earnings development explained in more detail. '*12 for _ in range(4))
    assert new(single)is None


def test_all_previously_manually_retained_sources_survive():
    path=ROOT/'research/reviews/gold/light_judge28_digest_cleanup_20261028_v1/manual_review.jsonl'
    kept=[r for r in map(json.loads,path.read_text().splitlines())if r['decision']=='retain']
    assert len(kept)==109
    assert all(new(r['text'])is None for r in kept)


def test_candidate_dispatch_preserves_legacy_profiles(actual):
    profile=json.loads(candidates.DEFAULT_PROFILE.read_text())
    text=actual[878196]+'\n\nGold rises after a Fed rate cut.'
    assert candidates.candidate_reason(text,profile)=='news_digest'
    profile['digest_policy']='news-digest-exclusion-v2'
    assert candidates.candidate_reason(text,profile)!='news_digest'


def test_v3_preserves_every_v2_exclusion(actual):
    path=ROOT/'research/reviews/gold/light_judge28_digest_cleanup_20261028_v1/manual_review.jsonl'
    texts=list(actual.values())+[r['text']for r in map(json.loads,path.read_text().splitlines())]
    assert all(not old(text)or new(text)==old(text)for text in texts)
