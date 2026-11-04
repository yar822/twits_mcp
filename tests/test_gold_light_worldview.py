from research.llm_benchmarks.gold_light_worldview_20251020 import window_rows,payload,choose_snapshot,matches,SCHEDULE
import pytest

def row(i,at,decision='include'):
    return {'source_id':f'marketfeed:{i}','publication_time':at,'decision':decision,'text':'Original complete text'}

def test_exclusive_cutoff_and_inclusive_start():
    values=[row(1,'2025-04-19T23:59:59Z'),row(2,'2025-04-20T00:00:00Z'),row(3,'2025-10-19T23:59:59Z'),row(4,'2025-10-20T00:00:00Z')]
    assert [r['source_id'] for r in window_rows(values,SCHEDULE[0]['start'],SCHEDULE[0]['cutoff'])]==['marketfeed:2','marketfeed:3']

def test_cutoff_normalizes_offsets():
    assert not window_rows([row(1,'2025-10-20T03:00:00+03:00')],SCHEDULE[0]['start'],SCHEDULE[0]['cutoff'])

def test_minimal_payload_has_no_dates_or_provenance():
    value=row(99,'2025-05-01T00:00:00Z');value.update(reason='do not send',url='do not send')
    assert payload([value])=={'include':[{'source_id':99,'text':'Original complete text'}],'uncertain':[]}

def test_numeric_id_collision_rejected():
    with pytest.raises(ValueError):payload([row(1,'2025-05-01T00:00:00Z'),row(1,'2025-05-02T00:00:00Z')])

def test_no_future_snapshot_dispatch():
    assert choose_snapshot('2025-10-19T23:59:59Z',SCHEDULE) is None
    assert choose_snapshot('2026-02-19T23:59:59Z',SCHEDULE)==SCHEDULE[0]
    assert choose_snapshot('2026-02-20T00:00:00Z',SCHEDULE)==SCHEDULE[1]
    assert choose_snapshot('2026-06-20T00:00:00Z',SCHEDULE[:1])==SCHEDULE[0]

def test_literal_and_or_groups():
    rules=[[['Fed','FOMC'],['rate cut','rate hike']],[['central bank'],['gold buying']]]
    assert matches('FOMC announces a rate cut',rules)
    assert not matches('Federation discusses rate cutting',rules)
    assert matches('Central bank gold buying accelerated',rules)
