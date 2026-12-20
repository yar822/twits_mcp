import json

import pytest

from worldview_judge import btc_direct_subset_series_v1 as module


def test_direct_selection_retains_both_direct_only_and_direct_plus_topic():
    decisions=[dict(source_id=1,direct_asset_match=False,topic_ids=['fed']),
               dict(source_id=2,direct_asset_match=True,topic_ids=['etf']),
               dict(source_id=3,direct_asset_match=True,topic_ids=[])]
    originals=[dict(source_id=i,text=str(i)) for i in (3,1,2)]
    assert [r['source_id'] for r in module.direct_subset(decisions,originals)]==[3,2]


@pytest.mark.parametrize('originals', [[dict(source_id=1,text='missing')],
    [dict(source_id=2,text='duplicate'),dict(source_id=2,text='duplicate')]])
def test_direct_selection_rejects_missing_or_duplicate_evidence(originals):
    with pytest.raises(ValueError,match='uniquely'):
        module.direct_subset([dict(source_id=2,direct_asset_match=True)],originals)


def test_subset_prefix_must_equal_frozen_parent(tmp_path,monkeypatch):
    parent,child=tmp_path/'parent',tmp_path/'child'
    parent.mkdir();child.mkdir()
    for folder in (parent,child):
        (folder/'week.txt').write_text('Same dated Background and reference')
    protocol=dict(worldview_sha256='w',normalizer_id='n',workflow_version='v',validator_version='c',
                  weekly_context=dict(weeks={'2024-07-08':dict(prefix='week.txt')}))
    monkeypatch.setattr(module.job,'frozen_protocol',lambda run:protocol)
    module.compare_context(parent,child)
    (child/'week.txt').write_text('Changed Background')
    with pytest.raises(ValueError,match='Weekly prefix'):
        module.compare_context(parent,child)


def test_aggregate_preserves_seven_fields_and_separate_worldview_provenance(tmp_path,monkeypatch):
    root=tmp_path/'series';folder=root/'2024-07-01';run=folder/'run';run.mkdir(parents=True)
    selected=[dict(source_id=42,text='BTC driver')]
    module.write_lines(folder/'sources.jsonl',selected)
    output=root/'exports/btc_direct_v2_20240701';output.mkdir(parents=True)
    judgment=dict(source_id=42,text='BTC driver',topics=['ETF'],reason='Reported demand',
                  direction='positive',kind='driver_information',strength='high')
    for name,values in {'judgments.jsonl':[judgment],'policy_exclusions.jsonl':[],
                        'pending.jsonl':[],'provenance.jsonl':[dict(source_id=42)]}.items():
        module.write_lines(output/name,values)
    module.write(output/'manifest.json',{})
    monkeypatch.setattr(module,'PROJECT',tmp_path)
    monkeypatch.setattr(module,'EXPECTED',1)
    monkeypatch.setattr(module,'verify_export',lambda *args:{})
    plan=dict(start_utc='2024-07-01T00:00:00Z',end_exclusive_utc='2024-11-01T00:00:00Z',
              segments=[dict(cutoff='2024-07-01',folder='series/2024-07-01',selected=1,
                worldview_id='btc/exact',worldview_sha256='pinned',start='2024-07-01T00:00:00Z')])
    result=module.aggregate(root,plan)
    assert result['requested']==result['judged']==1 and result['published'] is False
    assert module.rows(root/'aggregate_dataset/judgments.jsonl')==[judgment]
    assert module.rows(root/'aggregate_dataset/provenance.jsonl')[0]['worldview_id']=='btc/exact'
