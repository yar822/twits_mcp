import copy
from research.llm_benchmarks import gold_light_worldview_v254_source_reviewed_v1 as review


def test_corrections_are_logged_replayable_without_hidden_changes():
    raw=review.r.load(review.r.ROOT/'refined.json');prior=copy.deepcopy(raw)
    result,edits=review.corrected(raw)
    assert raw==prior
    replay=copy.deepcopy(raw)
    for e in edits:
        t=next(t for t in replay['topics'] if t['id']==e['topic_id'])
        target=t if e['observation_index'] is None else t['observed_strength'][e['observation_index']]
        assert target[e['field']]==e['before']
        target[e['field']]=e['after']
    assert replay==result
    assert all(a['keyword_rules']==b['keyword_rules'] for a,b in zip(raw['topics'],result['topics']))
    ids={int(s['source_id'].split(':')[-1]) for s in review.r.load(review.r.ROOT/'local_sources.json')}
    review.r.validate(result,ids)
    assert any('on track' in x['reported_response'] for t in result['topics'] for x in t['observed_strength'])
    ref=review.r.reference_payload(result)
    assert all('evidence_ids' not in x for t in ref['topics'] for x in t['observed_strength'])
