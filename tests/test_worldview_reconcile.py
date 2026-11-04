from datetime import datetime, timezone
import pytest

from twits_mcp import worldview_reconcile as w


def test_aliases_are_direct_word_matches_and_are_reusable():
    rows=[{'id':str(i),'text':text} for i,text in enumerate([
        'NASDAQ 100 FALLS AS CHIP SHARES SLIDE','NQ1! futures','QQQM ETF flows',
        'Nvidia earnings without an index mention','Nasdaqology is not an index mention'])]
    assert [r['id'] for r in w.direct_select(rows,w.DEFAULT_ALIASES)]==['0','1','2']
    assert w.direct_select([{'text':'Bitcoin rises on ETF demand'}],('Bitcoin','BTC'))


def test_calendar_month_lookback_handles_month_end():
    assert w.subtract_months(datetime(2026,8,31,tzinfo=timezone.utc),6).isoformat().startswith('2026-02-28')


def test_evidence_cannot_leak_past_cutoff_or_paraphrase_source():
    source={'1':{'text':'NASDAQ falls as AI shares lead declines','publication_time':'2026-10-14T12:00:00Z','permalink':'link'}}
    evidence=[{'source_id':'1','quote':'AI shares lead declines','kind':'index_leadership','direction':'negative'}]
    with pytest.raises(ValueError,match='future'):
        w.validate_evidence(evidence,source,'2026-10-12T00:00:00Z')
    assert w.validate_evidence(evidence,source,'2026-10-15T00:00:00Z')[0]['quote']=='AI shares lead declines'
    evidence[0]['quote']='AI shares caused the index decline'
    with pytest.raises(ValueError,match='quote'):
        w.validate_evidence(evidence,source,'2026-10-15T00:00:00Z')


def test_compact_context_keeps_historical_cutoff_separate_from_model_availability():
    record={
        'result':{'asset':'NQ1!','as_of_utc':'2026-10-12T00:00:00Z',
                  'summary':'Reconstructed opening','drivers':[]},
        'classification_available_at_utc':'2026-10-21T00:00:00Z',
        'model':w.MODEL,'prompt_version':w.VERSION,
    }
    context=w.compact_context(record)
    assert context['state_as_of_exclusive_utc']=='2026-10-12T00:00:00Z'
    assert context['classification_available_at_utc']=='2026-10-21T00:00:00Z'
    assert any('reconstructed later' in rule for rule in context['rules'])
    with pytest.raises(ValueError,match='pending'):
        w.compact_context({**record,'result':None})


def test_long_verbatim_quote_is_preserved_and_shortened_without_accepting_changed_words():
    quote='Nasdaq falls on a broad chip selloff. '+('Higher funding costs challenge AI returns. '*5)
    sources={'1':{'text':quote,'publication_time':'2026-10-11T12:00:00Z','permalink':'link'}}
    evidence=[{'source_id':'1','quote':quote,'kind':'index_attribution','direction':'negative'}]
    result=w.validate_evidence(evidence,sources,'2026-10-12T00:00:00Z')[0]
    assert result['source_quote_full']==quote.strip()
    assert len(result['quote'])<=180
    assert result['quote'] in quote
    evidence[0]['quote']=quote.replace('funding','interest')
    with pytest.raises(ValueError,match='quote'):
        w.validate_evidence(evidence,sources,'2026-10-12T00:00:00Z')
