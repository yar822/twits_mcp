import copy
import hashlib
import pytest

from worldview_judge.evidence_dataset import merge_records


def entry(run='original', created='2026-10-26T20:00:00Z'):
    text = 'Gold rose after the reported policy announcement.'
    row = {'source_id':'marketfeed:123','publication_time':'2025-09-21T10:00:00Z',
        'source_text_sha256':hashlib.sha256(text.encode()).hexdigest(),'text':text,
        'permalink':'https://t.me/marketfeed/123','decision':'include','reason':'Reported response and catalyst.',
        'selection_available_at_utc':'2026-10-26T21:00:00Z','execution_request_id':'request1',
        'origin_prompt_version':'generic_asset_v6_2_1_draft','cache_path':'original/cache.json',
        'provenance':{'kind':'new_inference'}}
    return row, {'run_id':run,'run_created_at_utc':created,'line_number':1}


def test_identical_overlap_retains_both_origins_and_original_availability():
    original = entry()
    imported = entry('import','2026-10-27T01:00:00Z')
    imported[0]['cache_path']='import/cache.json'
    imported[0]['provenance']={'kind':'explicit_import'}
    before = copy.deepcopy([imported,original])
    merged, audit = merge_records([imported,original])
    assert len(merged)==1 and len(audit)==1
    assert merged[0]['consolidation_provenance']['primary_run_id']=='original'
    assert len(merged[0]['consolidation_provenance']['source_run_records'])==2
    assert merged[0]['selection_available_at_utc']==original[0]['selection_available_at_utc']
    assert merged[0]['publication_time']==original[0]['publication_time']
    assert merged[0]['provenance']=={'kind':'new_inference'}
    assert [imported,original]==before


@pytest.mark.parametrize('field,value',[
    ('decision','exclude'),('reason','Different reasoning'),
    ('selection_available_at_utc','2026-10-27T21:00:00Z'),
    ('execution_request_id','different-request'),('publication_time','2025-09-22T10:00:00Z'),
])
def test_conflicts_fail_instead_of_silently_choosing_a_label(field,value):
    a,b = entry(),entry('second')
    b[0][field]=value
    with pytest.raises(ValueError,match='Conflicting overlap'):
        merge_records([a,b])


def test_changed_text_cannot_hide_behind_old_hash():
    item = entry()
    item[0]['text']='Different text'
    with pytest.raises(ValueError,match='Source text hash mismatch'):
        merge_records([item])


def test_distinct_sources_with_same_text_keep_own_decisions():
    a,b = entry(),entry()
    b[0]['source_id']='marketfeed:124'
    b[0]['decision']='uncertain'
    b[0]['reason']='Separate source judgment'
    merged,audit = merge_records([b,a])
    assert [r['source_id'] for r in merged]==['marketfeed:123','marketfeed:124']
    assert [r['decision'] for r in merged]==['include','uncertain']
    assert audit==[]
