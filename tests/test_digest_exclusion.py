from collections import Counter
from pathlib import Path
import hashlib
import json

import pytest

from worldview_create.digest_filter_v1 import digest_exclusion_reason
from worldview_create.evidence_candidates import DEFAULT_PROFILE,candidate_reason

PROJECT=Path(__file__).resolve().parents[1]
DEFAULT_PROFILE=PROJECT/'config/worldview_construction/gold_evidence_candidates_v2_6.json'
PARENT=PROJECT/'worldview_judge/results/gold/gold_v6_2_1_consolidated_20261027_v1'
REVISED=PROJECT/'worldview_judge/results/gold/gold_v6_2_1_consolidated_no_digests_20261028_v2'


@pytest.mark.parametrize('text',[
    '🌅 Market News Digest\n• Gold fell after CPI.\n• Stocks rose.',
    'Market overview\nGold rose after CPI.\nDigested by MarketClaw',
    'SUBSCRIBEGLOBAL MARKET WRAP\nOil lower;gold rises after Iran talks.',
    'INVESTINGLIVE EUROPEAN MARKETS WRAP: Gold declines after CPI',
    'Stocks and Gold fall - US MARKET WRAP ...',
    'News digest\nGold fell after hotter PCE.',
    'Daily news digest\nGold rises after the Fed decision.',
])
def test_explicit_roundups_are_excluded(text):
    assert digest_exclusion_reason(text)
    profile=json.loads(DEFAULT_PROFILE.read_text(encoding='utf8'))
    assert candidate_reason(text,profile)=='news_digest'


@pytest.mark.parametrize('text',[
    'GOLD SLIPS AS MARKETS DIGEST FED DECISION - WSJ ...',
    'Gold consolidates as traders digest FOMC decision.',
    'Gold rises after CPI.\nLower yields and the dollar add support.',
    'Gold weekly review: inflation and Fed policy drove the rally.',
    'Gold rises after CPI. Oil falls after new supply.',
    'Earlier this morning I recorded the monthly market wrap for a video about Gold.',
])
def test_asset_reports_and_verb_digest_are_not_roundup_headings(text):
    assert digest_exclusion_reason(text) is None


def test_old_profile_and_v621_prompt_immutable_new_prompt_unexecuted():
    profile=json.loads(DEFAULT_PROFILE.read_text())
    old=DEFAULT_PROFILE.with_name('gold_evidence_candidates_v2_5.json')
    assert hashlib.sha256(old.read_bytes()).hexdigest()==profile['parent_profile_sha256']
    source='Market News Digest\nGold rose after CPI.'
    assert candidate_reason(source,json.loads(old.read_text()))=='candidate'
    assert candidate_reason(source,profile)=='news_digest'
    bundle=json.loads((PROJECT/'config/worldview_construction/asset_evidence_selection_v6_2_2.json').read_text())
    original=PROJECT/'config/worldview_construction/asset_evidence_select_v6_2_1_draft.txt'
    assert hashlib.sha256(original.read_bytes()).hexdigest()==bundle['parent_prompt_sha256']
    new=original.with_name(bundle['prompt'])
    assert hashlib.sha256(new.read_bytes()).hexdigest()==bundle['prompt_sha256']
    assert 'Exclude multi-story news digests and broad market roundups' in new.read_text()
    assert bundle['status']=='prepared_not_executed' and bundle['new_llm_calls']==0


def test_saved_revision_changes_only_digest_judgments_preserves_full_history():
    old=[json.loads(s) for s in (PARENT/'decisions.jsonl').read_text(encoding='utf8').splitlines()]
    new=[json.loads(s) for s in (REVISED/'decisions.jsonl').read_text(encoding='utf8').splitlines()]
    assert len(old)==len(new)==3479
    changes=0
    for before,after in zip(old,new):
        if not digest_exclusion_reason(before['text']):
            assert before==after
            continue
        changes+=before['decision']!='exclude'
        assert after['decision']=='exclude'
        assert after['original_llm_judgment']['decision']==before['decision']
        assert after['original_llm_judgment']['reason']==before['reason']
        for key in ('text','source_id','source_text_sha256','publication_time',
                    'selection_available_at_utc','provenance','consolidation_provenance','origin_prompt_version'):
            assert before[key]==after[key]
    assert changes==81
    assert Counter(r['decision'] for r in new)=={'include':619,'exclude':2691,'uncertain':169}
    for root in (PARENT,REVISED):
        manifest=json.loads((root/'manifest.json').read_text())
        assert all(hashlib.sha256((root/name).read_bytes()).hexdigest()==value for name,value in manifest['files'].items())
    assert all(not digest_exclusion_reason(r['text']) for r in new if r['decision']=='include')
    audit=[json.loads(s) for s in (REVISED/'manual_corrections.jsonl').read_text(encoding='utf8').splitlines()]
    assert len(audit)==194
