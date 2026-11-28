from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json

import pytest

from twits_mcp.noun_plurals_v1 import singularize
from twits_mcp.overlap_dedup_v12 import filter_sources, normalize, main
from twits_mcp.overlap_dedup import filter_sources as previous


def row(i,text,minutes=0,source='feed'):
    return {'source_id':f'{source}:{i}','text':text,'publication_time':
        (datetime(2026,1,1,tzinfo=timezone.utc)+timedelta(minutes=minutes)).isoformat()}


@pytest.mark.parametrize('plural,singular',[
    ('prices','price'),('tariffs','tariff'),('companies','company'),
    ('businesses','business'),('headlines','headline'),('reports','report'),
    ('analyses','analysis'),('indices','index'),('children','child'),('women','woman'),
])
def test_dictionary_noun_plurals(plural,singular):
    assert singularize(plural)==singular


@pytest.mark.parametrize('word',['gas','news','analysis','business','status','us','mars','reuters',
    'rates','stocks','q3','usd','nasdaq','золото'])
def test_singular_ambiguous_and_unknown_words_preserved(word):
    assert singularize(word)==word


def test_explicit_ticker_and_tag_identifiers_remain_literal():
    assert 'prices' in normalize('$PRICES jumps')
    assert 'companies' in normalize('#COMPANIES jumps')
    assert normalize('Prices rise after tariffs')==normalize('Price rise after tariff')
    assert normalize('rose')!=normalize('rise')
    assert normalize('prices price')['price']==2


def test_default_is_80pct_2h_and_plural_matching_with_no_chain():
    text='Companies report higher prices as tariffs increase across markets'
    singular='Company report higher price as tariff increase across market'
    a,b,c=row(1,text),row(2,singular,120),row(3,singular,121)
    original=deepcopy([c,b,a])
    kept,skipped,_=filter_sources([c,b,a])
    assert [r['source_id'] for r in kept]==['feed:1','feed:3']
    assert skipped[0]['duplicate_of']=='feed:1' and skipped[0]['similarity']==1
    assert [c,b,a]==original


def test_plural_disabled_reproduces_old_80pct_2h_algorithm():
    rows=[row(1,'Gold prices rise after tariffs'),row(2,'Gold price rise after tariff',1),
        row(3,'Different independent news report',2)]
    assert filter_sources(rows,plural_normalization=False)==previous(rows,window_minutes=120,threshold=.8)


def test_numeric_guard_and_source_isolation_preserved():
    text='Companies report earnings at $100 as stronger demand boosts prices across all markets'
    rows=[row(1,text),row(2,text.replace('$100','$200'),1),row(3,text,source='other')]
    assert len(filter_sources(rows)[0])==3


def test_two_word_wrapper_cannot_suppress_complete_close_headline():
    a=row(1,'AT CLOSE: ...')
    b=row(2,'DOW JONES UNOFFICIALLY CLOSES DOWN 60.32 POINTS, -0.13%, AT 46,505.42',2)
    assert len(filter_sources([a,b])[0])==2
    assert filter_sources([a,row(3,'AT CLOSE',1)])[1]


def test_cli_records_and_freezes_resources(tmp_path):
    path=tmp_path/'input.jsonl';out=tmp_path/'out'
    path.write_text('\n'.join(json.dumps(r) for r in [row(1,'Company reports'),row(2,'Companies report',1)]))
    main(['--input',str(path),'--output',str(out)])
    s=json.loads((out/'summary.json').read_text())
    assert s['threshold']==.8 and s['window_minutes']==120 and s['plural_normalization']
    assert s['skipped']==1
    for name in ['overlap_dedup_v12.py','noun_plurals_v1.py','dedup_plural_lexicon_v1.json','WORDNET_LICENSE']:
        assert (out/'runtime/twits_mcp'/name).is_file()
