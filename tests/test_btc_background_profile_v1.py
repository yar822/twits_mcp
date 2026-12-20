import json
from pathlib import Path

import pytest

from worldview_create.evidence_candidates_universal_v1 import stratum
from worldview_create.evidence_selection_universal_v1 import render

ROOT=Path(__file__).resolve().parents[1]
PROFILE=json.loads((ROOT/'config/worldview_construction/btc_background_candidates_v1_pilot.json').read_bytes())


@pytest.mark.parametrize('text',[
    'Bitcoin climbed as the SEC approved the fund',
    'BTCUSD 100000', 'XBT/USD trading resumes', '$BTC sold', 'BTC-USDT settlement',
    'Биткоин вырос', 'Биткойн покупки',
])
def test_direct_original_aliases_reach_judgment(text):
    assert stratum(text,PROFILE)=='direct_btc'


@pytest.mark.parametrize('text',['IBIT net inflows $1bn','MSTR raises funds','MicroStrategy purchases disclosed','Riot Platforms announces results'])
def test_explicit_related_products_are_candidates_not_auto_includes(text):
    assert stratum(text,PROFILE)=='btc_products_issuers'


@pytest.mark.parametrize('text',['Fed cuts rates','Oil jumps on Russia sanctions','ETHA inflows surge','Crypto rises','A new investment strategy','Riot breaks out downtown'])
def test_generic_other_assets_and_word_collisions_do_not_expand_scope(text):
    assert stratum(text,PROFILE)=='outside_retrieval'


def test_shared_core_renders_btc_profile_without_mx_identity():
    asset=json.loads((ROOT/'config/worldview_construction/btc_background_asset_v1.json').read_bytes())
    text=render((ROOT/'config/worldview_construction/universal_background_select_v1.txt').read_text(encoding='utf8'),asset,'BTCUSD')
    assert 'Bitcoin' in text and 'ETF' in text and 'IMOEX' not in text and 'Gold' not in text
    assert '{{asset_profile}}' not in text
    with pytest.raises(ValueError,match='matching'):
        render('{{asset_profile}}',asset,'MX1!')


def test_direct_only_scope_does_not_admit_proxy_tickers():
    profile=json.loads((ROOT/'config/worldview_construction/btc_background_direct_candidates_v1_2.json').read_bytes())
    assert stratum('BTC falls after CPI surprise',profile)=='direct_btc'
    assert stratum('MicroStrategy acquires 1000 Bitcoins',profile)=='direct_btc'
    for text in ['IBIT net inflows $1bn','MSTR raises funds','FBTC buys assets','GBTC redemptions']:
        assert stratum(text,profile)=='outside_retrieval'


def test_universal_reuse_requires_exact_prompt_and_original(tmp_path,monkeypatch):
    from types import SimpleNamespace
    from worldview_create import background_reuse_universal_v1 as reuse
    import hashlib
    def row(i):
        text=f'Bitcoin original {i}'
        return dict(source_id=f'marketfeed:{i}',text=text,source_text_sha256=hashlib.sha256(text.encode()).hexdigest(),
            publication_time='2025-01-01T00:00:00Z',permalink=f'https://t.me/marketfeed/{i}')
    parent=tmp_path/'old';parent.mkdir();run=tmp_path/'new';run.mkdir()
    old={**row(1),'decision':'exclude','reason':'No catalyst','execution_request_id':'original-request','selection_available_at_utc':'2026-12-03T00:00:00Z'}
    reuse.selection.write_rows(parent/'decisions.jsonl',[old])
    summary=dict(pending=0,prompt='universal-background-selection-v1',backend='zcode_cli',model='GLM-5.3',reasoning='low',files={'decisions.jsonl':reuse.selection.sha(parent/'decisions.jsonl')})
    (parent/'summary.json').write_text(json.dumps(summary))
    manifest=tmp_path/'reuse.json';manifest.write_text(json.dumps(dict(schema=reuse.VERSION,parents=[dict(run='old',summary='summary.json',summary_sha256=reuse.selection.sha(parent/'summary.json'))])))
    config=SimpleNamespace(backend='zcode_cli',model='GLM-5.3',reasoning_effort='low')
    def verified(path):
        sources=[row(1)] if Path(path).parent==parent else [row(1),row(2)]
        return path,{'scope':{'prompt_sha256':'same-rendered-prompt'}},{'sources':sources},config
    monkeypatch.setattr(reuse.selection,'verified',verified)
    result=reuse.freeze_reuse(run,manifest,project=tmp_path)
    assert result['reused']==1 and result['new_sources']==1
    cached=reuse.read_reuse(run,[row(1),row(2)])
    assert cached['marketfeed:1']['execution_request_id']=='original-request'
    assert cached['marketfeed:1']['selection_available_at_utc']==old['selection_available_at_utc']
    with pytest.raises(ValueError,match='differs'):
        reuse.read_reuse(run,[{**row(1),'text':'Changed original'},row(2)])


def test_partial_parent_reuses_only_accepted_and_seals_holds(tmp_path,monkeypatch):
    import hashlib
    from types import SimpleNamespace
    from worldview_create import background_reuse_universal_v11 as reuse
    def row(i):
        text=f'BTC original {i}'
        return dict(source_id=f'marketfeed:{i}',text=text,source_text_sha256=hashlib.sha256(text.encode()).hexdigest(),publication_time='2025-01-01T00:00:00Z',permalink=f'https://t.me/marketfeed/{i}')
    parent=tmp_path/'old';parent.mkdir();run=tmp_path/'new';run.mkdir()
    accepted={**row(1),'decision':'exclude','reason':'No event','execution_request_id':'first','selection_available_at_utc':'2026-12-03T00:00:00Z'}
    held={**row(2),'processing_status':'unknown_delivery','correction_attempts':0}
    reuse.selection.write_rows(parent/'decisions.jsonl',[accepted]);reuse.selection.write_rows(parent/'pending.jsonl',[held])
    summary=dict(pending=1,prompt='universal-background-selection-v1',backend='zcode_cli',model='GLM-5.3',reasoning='low',files={name:reuse.selection.sha(parent/name) for name in ('decisions.jsonl','pending.jsonl')})
    (parent/'summary.json').write_text(json.dumps(summary))
    manifest=tmp_path/'reuse.json';manifest.write_text(json.dumps(dict(schema=reuse.VERSION,parents=[dict(run='old',summary='summary.json',summary_sha256=reuse.selection.sha(parent/'summary.json'))])))
    config=SimpleNamespace(backend='zcode_cli',model='GLM-5.3',reasoning_effort='low')
    def verified(path):
        sources=[row(1),row(2)] if Path(path).parent==parent else [row(1),row(2),row(3)]
        return path,{'scope':{'prompt_sha256':'same'}},{'sources':sources},config
    monkeypatch.setattr(reuse.selection,'verified',verified)
    result=reuse.freeze_reuse(run,manifest,project=tmp_path)
    assert result['reused']==1 and result['new_sources']==2
    assert set(reuse.read_reuse(run,[row(1),row(2),row(3)]))=={'marketfeed:1'}


def test_singular_scope_excludes_plural_only_but_keeps_other_explicit_alias():
    profile=json.loads((ROOT/'config/worldview_construction/btc_background_direct_candidates_v1_3.json').read_bytes())
    assert stratum('Bitcoin falls on the rate decision',profile)=='direct_btc'
    assert stratum('Company acquired 1000 Bitcoins',profile)=='outside_retrieval'
    assert stratum('Company acquired 1000 Bitcoins; BTC demand rises',profile)=='direct_btc'
    assert stratum('IBIT net inflows $1bn',profile)=='outside_retrieval'
