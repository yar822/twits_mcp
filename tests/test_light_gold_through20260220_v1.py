import pytest
from worldview_judge import light_gold_through20260220_v2 as job


def test_window_includes_feb20_and_rejects_feb21():
    rules=job.matcher.compiled([{'id':'gold','keyword_rules':[[['gold']]]}])
    raw=[(1,'2026-02-20T23:59:59Z','Gold report')]
    assert len(job.select_sources(raw,rules,{})[3])==1
    with pytest.raises(ValueError,match='outside'):
        job.select_sources([(2,'2026-02-21T00:00:00Z','Gold report')],rules,{})


def test_existing_id_reused_without_semantic_reprocessing():
    rules=job.matcher.compiled([{'id':'gold','keyword_rules':[[['gold']]]}])
    raw=[(1,'2025-10-20T00:00:00Z','Gold report'),(2,'2025-11-01T00:00:00Z','Other gold report')]
    _,kept,_,new=job.select_sources(raw,rules,{1:{'text':'Gold report'}})
    assert len(kept)==2 and [s['source_id']for s in new]==['marketfeed:2']
    with pytest.raises(ValueError,match='differs'):
        job.select_sources(raw,rules,{1:{'text':'Changed source'}})


def test_wording_dedup_does_not_inherit_judgments_or_drop_later_repeat():
    rules=job.matcher.compiled([{'id':'gold','keyword_rules':[[['gold']]]}])
    raw=[(1,'2025-10-20T00:00:00Z','GOLD REPORT'),
         (2,'2025-10-20T00:10:00Z','Gold report'),
         (3,'2025-10-23T00:00:00Z','Gold report')]
    _,kept,duplicates,new=job.select_sources(raw,rules,{1:{'text':'GOLD REPORT'}})
    assert [s['source_id']for s in kept]==['marketfeed:1','marketfeed:3']
    assert duplicates[0]['duplicate_of']=='marketfeed:1'
    assert [s['source_id']for s in new]==['marketfeed:3']


def test_noun_profile_gold_fallback_and_local_provenance():
    rules=job.matcher.compiled([{'id':'conflict','keyword_rules':[[['missile'],['Kyiv']]]}])
    raw=[(1,'2025-10-20T00:00:00Z','Missiles strike Kyiv'),
         (2,'2025-10-20T00:01:00Z','Bullion market outlook')]
    audit,_,_,new=job.select_sources(raw,rules,{})
    assert audit[0]['lane']=='worldview_rules' and audit[1]['lane']=='unmatched_gold'
    wire=job.files.minimal(new)
    assert all(set(s)=={'source_id','text'}for s in wire['sources'])
