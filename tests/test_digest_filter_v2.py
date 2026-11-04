import json
from pathlib import Path

import pytest

from worldview_create.digest_filter import digest_exclusion_reason
from worldview_create.evidence_candidates import DEFAULT_PROFILE, candidate_reason
from worldview_judge.light_digest_pipeline_v1 import batch_sources


@pytest.mark.parametrize('text', [
    'Gold drops as yields rise - Market Wrap',
    'Market Wrap: Gold rallies after Fed rate cut',
    'Morning digest: Fed cuts interest rates',
    'Market News Digest: Gold rises after CPI',
    'Gold rises after traders digest softer US CPI',
    'Digested by MarketClaw: Gold rallies',
])
def test_short_news_survives_all_current_boundaries(text):
    assert digest_exclusion_reason(text) is None
    batches, excluded = batch_sources([{'source_id': 1, 'text': text}])
    assert not excluded
    assert batches[0]['sources'][0]['text'] == text
    profile = json.loads(DEFAULT_PROFILE.read_text())
    assert candidate_reason(text, profile) != 'news_digest'


def test_long_single_event_bullets_are_kept():
    text = 'Market Wrap: Fed decision\n\n' + '\n\n'.join(
        '- Fed policy statement: ' + 'Inflation remains elevated and officials await further evidence. ' * 8
        for _ in range(5))
    assert digest_exclusion_reason(text) is None


def test_long_unlabelled_text_is_not_excluded_by_size():
    assert digest_exclusion_reason('Gold Fed stocks earnings oil. ' * 150) is None


def test_manual_review_retained_messages_remain_eligible():
    path = Path('research/reviews/gold/light_judge28_digest_cleanup_20261028_v1/manual_review.jsonl')
    rows = [json.loads(line) for line in path.read_text(encoding='utf8').splitlines()]
    retained = [r for r in rows if r['decision'] == 'retain']
    assert len(retained) == 109
    assert all(digest_exclusion_reason(r['text']) is None for r in retained)
    removed = [r for r in rows if r['decision'] == 'exclude_from_mcp_candidate']
    assert any(digest_exclusion_reason(r['text']) for r in removed)
    assert any(digest_exclusion_reason(r['text']) for r in removed if 'continuation' in r['category'])
