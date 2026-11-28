from datetime import datetime, timedelta, timezone
import json

import pytest

from twits_mcp.overlap_dedup import filter_sources, normalize, similarity, main


def row(i, text, minutes=0, source='feed', **extra):
    return {'source_id':f'{source}:{i}', 'publication_time':
        (datetime(2026,1,1,tzinfo=timezone.utc)+timedelta(minutes=minutes)).isoformat(),
        'text':text, **extra}


@pytest.mark.parametrize('asset',['Gold','Bitcoin','Brent','Nasdaq','Apple','USD/RUB','Золото'])
def test_generic_containment_later_details_are_skipped(asset):
    a=row(1,f'{asset} gains as market demand improves after the announcement')
    b=row(2,a['text']+'; investors await further details tomorrow',5)
    kept, skipped, _=filter_sources([b,a])
    assert kept==[a] and skipped[0]['duplicate_of']=='feed:1'
    assert skipped[0]['text']==b['text'] and skipped[0]['similarity']==1


def test_repeated_words_counted_not_just_sets():
    assert similarity(normalize('up up down'),normalize('up down down'))==pytest.approx(2/3)


def test_normalization_preserves_numbers_and_formats_publishers():
    assert normalize('U.S. PRICE $4,025.00 per ounce - WSJ ...')==normalize('US price $4025/oz')
    assert normalize('price -5 %')!=normalize('price +5%')
    assert normalize('price $100')!=normalize('price €100')
    assert normalize('date 1.2.3')
    assert normalize('')==normalize('...')


def test_numeric_guard_preserves_changed_values_but_allows_added_details():
    a=row(1,'The company said its operating profit rose to $100 after demand improved strongly across all regions')
    b=row(2,a['text'].replace('$100','$200'),1)
    assert len(filter_sources([a,b],policy='baseline')[1])==1
    assert not filter_sources([a,b])[1]
    c=row(3,a['text']+' while investment reached $300',2)
    assert filter_sources([a,c])[1][0]['source_id']=='feed:3'


def test_negation_guard_preserves_changed_claim():
    a=row(1,'The company expects to complete the acquisition during the next quarter following regulatory approval')
    b=row(2,a['text'].replace('expects to','expects not to'),2)
    assert len(filter_sources([a,b],policy='baseline')[1])==1
    assert not filter_sources([a,b])[1]


def test_contracted_negation_and_explicit_correction_are_preserved():
    assert normalize("The company won't sell")==normalize('The company will not sell')
    a=row(1,'Minister: talking about taking the programme to the next level')
    b=row(2,'Other minister (correction): talking about taking the programme to the next level',1)
    assert not filter_sources([a,b])[1]


def test_short_partial_matches_are_kept_exact_short_copies_skipped():
    a=row(1,'The company shares fall following earnings report today')
    b=row(2,a['text'].replace('fall','rise'),1)
    assert len(filter_sources([a,b],threshold=.85,review_floor=.75,policy='baseline')[1])==1
    assert not filter_sources([a,b],threshold=.85)[1]
    assert filter_sources([a,row(3,a['text'],2)])[1]


def test_inclusive_window_skips_never_extend_chain_numeric_tie_break():
    a,b=row(2,'same words'),row(10,'same words')
    rows=[row(20,'same words',60),row(21,'same words',60.01),b,a]
    kept, skipped, _=filter_sources(rows)
    assert [r['source_id'] for r in kept]==['feed:2','feed:21']
    assert all(r['duplicate_of']=='feed:2' for r in skipped)


def test_partitions_empty_and_ambiguous_input():
    rows=[row(1,'same'),row(2,'same',source='other'),row(3,'same',asset='BTC'),row(4,'same',asset='OIL')]
    assert len(filter_sources(rows)[0])==4
    assert len(filter_sources([row(1,''),row(2,'...')])[0])==2
    with pytest.raises(ValueError,match='duplicate source_id'):
        filter_sources([rows[0],rows[0]])
    with pytest.raises(ValueError,match='timezone'):
        filter_sources([dict(rows[0],publication_time='2026-01-01')])


@pytest.mark.parametrize('options',[{'threshold':0},{'threshold':1.1},{'window_minutes':0},
    {'threshold':float('nan')},{'window_minutes':float('inf')},{'policy':'bad'}])
def test_invalid_options(options):
    with pytest.raises(ValueError):filter_sources([],**options)


def test_cli_accounting_and_refuses_overwrite(tmp_path):
    path=tmp_path/'input.jsonl';output=tmp_path/'result'
    path.write_text('\n'.join(json.dumps(r) for r in [row(1,'same headline'),row(2,'same headline',1)]))
    before=path.read_bytes()
    main(['--input',str(path),'--output',str(output)])
    summary=json.loads((output/'summary.json').read_text())
    assert summary['sources']==2 and summary['kept']==summary['skipped']==1
    assert path.read_bytes()==before
    with pytest.raises(FileExistsError):main(['--input',str(path),'--output',str(output)])


def test_index_agrees_with_exhaustive_retained_comparison():
    import random
    from twits_mcp.overlap_dedup import timestamp, veto
    randomizer=random.Random(9)
    texts=['Bitcoin rises after demand improves','Oil falls as supply expands',
        'Company earnings increased strongly after a rise in demand across all regions',
        'Repeated statement with a longer suffix with additional details']
    rows=[row(i,randomizer.choice(texts)+randomizer.choice(['',' today',' tomorrow']),
        randomizer.randrange(180),source=randomizer.choice(['a','b'])) for i in range(100)]
    retained, removed=[],{}
    for candidate in sorted(rows,key=lambda r:(timestamp(r['publication_time']),r['source_id'].split(':')[0],int(r['source_id'].split(':')[-1]))):
        matches=[]
        for earlier in retained:
            if earlier['source_id'].split(':')[0]!=candidate['source_id'].split(':')[0]:continue
            if (timestamp(candidate['publication_time'])-timestamp(earlier['publication_time'])).total_seconds()>3600:continue
            a,b=normalize(candidate['text']),normalize(earlier['text'])
            score=similarity(a,b)
            if score>=.9 and not veto(a,b,'refined'):matches.append((score,earlier))
        if matches:
            highest=max(x[0] for x in matches)
            removed[candidate['source_id']]=next(r['source_id'] for s,r in matches if s==highest)
        else:retained.append(candidate)
    actual_kept,actual_skipped,_=filter_sources(rows)
    assert actual_kept==retained
    assert {r['source_id']:r['duplicate_of'] for r in actual_skipped}==removed
