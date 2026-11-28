from datetime import datetime, timedelta, timezone
import json

import pytest

from twits_mcp.overlap_dedup_v13 import normalize, prepare_text, filter_sources, compare, main


def row(i,text,minutes=0):
    return {'source_id':f'feed:{i}','text':text,'publication_time':
        (datetime(2026,1,1,tzinfo=timezone.utc)+timedelta(minutes=minutes)).isoformat()}


@pytest.mark.parametrize('a,b',[
    ('Company&nbsp;reports &amp; outlook','Company reports and outlook'),
    ('Gold rises on demand-WSJ ...','Gold rises on demand'),
    ('JUST IN: Company reports earnings','Company reports earnings'),
    ('BREAKING: Company reports earnings','Company reports earnings'),
    ('ICYMI: Company reports earnings','Company reports earnings'),
    ('Go\u200bld prices rise','Gold prices rise'),
])
def test_modest_format_cleanup(a,b):
    assert normalize(a)==normalize(b)


def test_meaningful_words_identifiers_and_financial_signs_survive():
    for word in ['not','no','may','will','before','after','from','to','by','and','or','but','a','an','the']:
        assert word in normalize(word)
    assert 'a' in normalize('$A reports earnings')
    assert normalize('price +5%')!=normalize('price -5%')
    assert normalize('price $100')!=normalize('price €100')
    assert normalize('price 5%')!=normalize('price 5')
    assert 'not' in normalize('NOT BREAKING: Company news')


def test_scorer_changes_are_explicit_and_keep_guards():
    pytest.importorskip('rapidfuzz')
    a,b=normalize('This company reports strong demand today'),normalize('This company report stronger demand today')
    assert compare(a,b,'rapidfuzz')!=compare(a,b,'overlap')
    text='Company reports earnings of $100 after strong demand growth across all regions'
    for scorer in ['overlap','rapidfuzz']:
        assert not filter_sources([row(1,text),row(2,text.replace('$100','$200'),1)],scorer=scorer)[1]
        assert not filter_sources([row(1,'AT CLOSE'),row(2,'DOW closes higher at 40000',1)],scorer=scorer)[1]


def test_default_parameters_and_window_no_chaining(tmp_path):
    a=row(1,'Company reports strong demand');b=row(2,a['text'],120);c=row(3,a['text'],121)
    kept,skipped,_=filter_sources([c,b,a])
    assert [r['source_id'] for r in kept]==['feed:1','feed:3']
    assert skipped[0]['duplicate_of']=='feed:1'
    path=tmp_path/'in.jsonl';path.write_text(json.dumps(a)+'\n'+json.dumps(b)+'\n')
    main(['--input',str(path),'--output',str(tmp_path/'out')])
    summary=json.loads((tmp_path/'out/summary.json').read_text())
    assert summary['scorer']=='overlap' and summary['threshold']==.8 and summary['window_minutes']==120
    assert (tmp_path/'out/runtime/twits_mcp/overlap_dedup_v13.py').is_file()


def test_fuzzy_score_cannot_override_literal_short_text_guard():
    pytest.importorskip('rapidfuzz')
    # Unique-token subset scores100, but the changed numerical frequency is real.
    a=row(1,'US CPI YOY ACTUAL 2.7% FORECAST 2.7% PREVIOUS 2.7%')
    b=row(2,'US CORE CPI YOY ACTUAL 2.6% FORECAST 2.7% PREVIOUS 2.6%',1)
    assert compare(normalize(a['text']),normalize(b['text']),'rapidfuzz')==1
    assert not filter_sources([a,b],scorer='rapidfuzz',threshold=.95)[1]


def test_repeated_numeric_pool_changes_are_preserved_in_long_fuzzy_text():
    pytest.importorskip('rapidfuzz')
    common='This publication reports the finalized consumer expectations index for the period with actual'
    a=row(1,common+' 45.8 forecast 45.7 previous 45.8')
    b=row(2,common+' 46.3 forecast 45.7 previous 45.8',1)
    assert compare(normalize(a['text']),normalize(b['text']),'rapidfuzz')==1
    assert not filter_sources([a,b],scorer='rapidfuzz',threshold=.95)[1]


def test_rapidfuzz_runtime_is_frozen(tmp_path):
    pytest.importorskip('rapidfuzz')
    path=tmp_path/'in.jsonl';path.write_text(json.dumps(row(1,'A headline'))+'\n')
    main(['--input',str(path),'--output',str(tmp_path/'out'),'--scorer','rapidfuzz'])
    assert (tmp_path/'out/runtime/rapidfuzz/__init__.py').is_file()
    assert list((tmp_path/'out/runtime').glob('rapidfuzz-*.dist-info/**/LICENSE*'))
