import copy
import pytest
from worldview_create.source_review_scope_v1 import project_notes

def row(n,origin,channel=1,hash='exact'):
    return {'source_id':'evidence:'+str(n),'origin_source_id':origin,'origin_channel_id':channel,'source_text_sha256':hash}

def test_partial_note_never_transmits_out_of_window_facts():
    early,later=row(1,'feed:100'),row(2,'feed:200')
    notes=[{'support':[early,later],'finding':'Both events, including the later outcome.'}]
    admitted,audit=project_notes(notes,[early])
    assert admitted==[] and not audit['decisions'][0]['admitted']
    assert project_notes(notes,[early,later])[0][0]['source_ids']==[1,2]

def test_channel_hash_and_run_local_numbers_cannot_substitute_originals():
    original=row(1,'feed:100')
    note={'support':[original],'finding':'Exact fact'}
    assert project_notes([note],[row(91,'feed:100')])[0][0]['source_ids']==[91]
    for other in [row(1,'feed:100',channel=2),row(1,'feed:100',hash='changed'),row(1,'feed:200')]:
        assert project_notes([note],[other])[0]==[]

def test_missing_support_or_duplicate_original_fails_closed():
    r=row(1,'feed:100')
    with pytest.raises(ValueError):project_notes([{'support':[],'finding':'unbound'}],[r])
    with pytest.raises(ValueError):project_notes([], [r,copy.deepcopy(r)])
