import copy
import hashlib
import pytest
from worldview_create import construction_v21 as runner,universal_inputs_v1 as inputs,grouping_audit_v3 as grouping


def row(source='a:17',text='Original',decision='include'):
    return {'source_id':source,'text':text,'source_text_sha256':hashlib.sha256(text.encode()).hexdigest(),
        'publication_time':'2024-01-01T00:00:00Z','decision':decision}


def test_same_message_numbers_across_channels_remain_distinct_and_fulltext():
    a,b=row(),row('b:17','Other original','uncertain')
    selected,archive,mapping=inputs.identify([(1,[a]),(2,[b])],[(1,[a]),(2,[b])])
    assert len({x['source_id']for x in selected})==2
    assert {x['origin_channel_id']for x in selected}=={1,2}
    assert runner.payload(selected)=={'include':[{'source_id':1,'text':'Original'}],
        'uncertain':[{'source_id':2,'text':'Other original'}]}
    assert mapping[0]['origin_source_id']=='a:17' and archive[1]['text']==b['text']


def test_missing_or_changed_original_never_silently_kept():
    with pytest.raises(ValueError,match='missing'):
        inputs.identify([(1,[row()])],[(2,[row()])])
    with pytest.raises(ValueError,match='missing'):
        inputs.identify([(1,[row()])],[(1,[row(text='Edited')])])


def test_duplicate_binding_rejected():
    with pytest.raises(ValueError,match='Duplicate'):
        inputs.identify([(1,[row(),row()])],[])


def test_original_identity_comparison_ignores_run_local_integer_collisions():
    def r(n,origin,text):return {**row('evidence:'+str(n),text),'origin_source_id':origin,'origin_channel_id':1}
    audit=lambda n,d:{'families':[],'candidates':[{'candidate_id':'c','evidence_ids':[n],'disposition':d,'reaction_evidence':'material'}]}
    assert grouping.compare_shared(audit(1,'gap'),[r(1,'a:9','X')],audit(1,'standalone'),[r(1,'a:8','Y')])['shared_exact_source_count']==0
    same=grouping.compare_shared(audit(2,'gap'),[r(2,'a:9','X')],audit(91,'standalone'),[r(91,'a:9','X')])
    assert same['shared_exact_source_count']==1 and same['eligibility_flags'][0]['previous_source_ids']==[91]


def test_profile_identity_and_unknown_asset_fail():
    p={'asset_key':'btc','instrument':'BTCUSD','sources':[{'source':'feed','channel_id':1}]}
    inputs.profile_contract(p,p,'btc')
    for bad in [{**p,'instrument':'GC1!'},{**p,'asset_key':'gold'}]:
        with pytest.raises(ValueError):inputs.profile_contract(p,bad,'btc')


def test_declared_scope_never_hides_partial_observed_day():
    m={'scope':{'start_utc':'2023-01-01T00:00:00Z','end_exclusive_utc':'2026-12-04T00:00:00Z'},
       'observed_through_exclusive_utc':'2026-12-03T14:28:46Z'}
    inputs.validate_coverage(m,'2026-04-20T00:00:00Z','2026-10-20T00:00:00Z',runner.instant)
    with pytest.raises(ValueError,match='observed'):
        inputs.validate_coverage(m,'2026-06-04T00:00:00Z','2026-12-04T00:00:00Z',runner.instant)


def test_render_does_not_guess_unknown_placeholder():
    with pytest.raises(ValueError,match='placeholder'):inputs.render('Build {{unknown}}',{}, {})
    assert 'Bitcoin' in inputs.render('Common core',{'target':'Bitcoin'},{})


@pytest.mark.parametrize('cutoff,start',[
 ('2023-07-01','2023-01-01'),('2023-11-01','2023-05-01'),('2024-03-01','2023-09-01'),
 ('2024-07-01','2024-01-01'),('2024-11-01','2024-05-01'),('2025-03-01','2024-09-01'),
 ('2025-07-01','2025-01-01'),('2025-10-20','2025-04-20'),('2026-02-20','2025-08-20'),
 ('2026-06-20','2025-12-20'),('2026-10-20','2026-04-20')])
def test_requested_calendar_windows(cutoff,start):
    assert runner.date_scope(cutoff+'T00:00:00Z',6)[0]==start+'T00:00:00Z'
