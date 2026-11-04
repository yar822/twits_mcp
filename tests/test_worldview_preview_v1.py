import pytest
from research.llm_benchmarks import worldview_preview_v1 as p
from research.llm_benchmarks import worldview_checks_v1 as checks


def test_compiled_matcher_preserves_and_or_and_boundaries():
    topics=[{'id':'x','keyword_rules':[[['Fed','FOMC'],['cut','cuts'],['rates']]]}]
    rules=p.compiled(topics)
    for text in ['Fed unexpectedly cuts benchmark rates','Federation cuts rates','FOMC cuts rates']:
        assert bool(p.hits(text,rules))==checks.matches(text,topics[0]['keyword_rules'])


def test_review_feedback_omits_metadata_and_checks_actual_routes():
    w={'topics':[{'id':'x','keyword_rules':[[['Fed']]]}]}
    row={'source_id':1,'text':'Fed holds','matched_topics':['x'],'finding':'Preserve policy route',
         'publication_time':'local','expected_scope':'policy','sha256':'local'}
    review={'causal_evidence_expanded':False,'examples':[row]}
    assert set(p.feedback(review,w,checks)[0])=={'source_id','text','matched_topics','finding'}
    row['matched_topics']=[]
    with pytest.raises(AssertionError):p.feedback(review,w,checks)


def test_scan_and_independent_unmatched_sample():
    rows=[{'source_id':i,'publication_time':'2025-05-01T00:00:00Z','text':'Fed' if i==1 else 'unmatched'} for i in range(10)]
    scan=p.scan(rows,[{'id':'policy','keyword_rules':[[['Fed']]]}])
    assert scan['matched']==1 and scan['rows']==10
    sample=p.sample_unmatched(rows,scan,excluded={2},count=20)
    assert {r['source_id'] for r in sample}==set(range(10))-{1,2}


def test_archive_query_enforces_channel_and_exclusive_boundary(tmp_path):
    import sqlite3
    db=tmp_path/'archive.sqlite'
    with sqlite3.connect(db) as conn:
        conn.execute('create table messages(channel_id,message_id,message_datetime,message)')
        conn.executemany('insert into messages values(?,?,?,?)',[
            (p.CHANNEL,1,p.START,'inside'),(p.CHANNEL,2,p.END,'excluded'),
            (p.CHANNEL,3,'2025-04-19T23:59:59Z','earlier'),(99,4,p.START,'other channel')])
    assert p.archive(db)==[{'source_id':1,'publication_time':p.START,'text':'inside'}]
