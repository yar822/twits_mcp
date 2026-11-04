import copy
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import pytest
from twits_mcp import workflow_settings as w


@pytest.fixture
def active(tmp_path):
    (tmp_path/'config').mkdir()
    source=tmp_path/'config/prompt.txt'; source.write_text('shared stable prompt')
    legacy={'schema_version':w.LEGACY_SCHEMA,'revision':1,'promoted_at_utc':'2025-01-01T00:00:00Z',
      'resources':{'prompt':{'path':'config/prompt.txt','sha256':w.digest(source.read_bytes()),'snapshot':'copy'}},
      'workflows':{name:{'version':'v1','validation_status':'offline_tested','resources':['prompt'],
        'defaults':{'batch_size':20},'assets':{'gold':{'instrument':'GC1!','resources':[]},'oil':{'instrument':'CL1!','resources':[]}}} for name in w.WORKFLOWS}}
    w.promote(w.to_instrument_settings(legacy),reason='Fixture',project=tmp_path)
    return tmp_path


def promote_gold(root, candidate=None, expected=None):
    candidate=candidate or w.load_active(project=root)
    candidate['instruments']['gold']['workflows']['asset_background']['version']='gold-v2'
    return w.promote(candidate,instrument='gold',reason='Gold only',
        expected_configuration_sha256=expected or w.configuration_digest(w.read(root/w.ACTIVE)),project=root)


def test_gold_promotion_leaves_oil_identical(active):
    before=w.load_active(project=active)
    after=promote_gold(active)
    assert after['instruments']['oil']==before['instruments']['oil']
    assert after['instruments']['gold']['revision']==2
    assert after['instruments']['gold']['last_updated_at_utc']!=before['instruments']['gold']['last_updated_at_utc']
    assert after['last_used_at_utc'] is None
    event=json.loads((active/w.LOG).read_text().splitlines()[-1])
    assert event['instrument']=='gold'


def test_oil_snapshot_has_its_own_workflow_and_unknown_instrument_fails(active):
    promote_gold(active)
    gold=w.snapshot_run(active/'goldrun','asset_background','gold',project=active)
    oil=w.snapshot_run(active/'oilrun','asset_background','oil',project=active)
    assert gold['workflow_version']=='gold-v2' and oil['workflow_version']=='v1'
    assert oil['asset_settings']['instrument']=='CL1!'
    with pytest.raises(ValueError,match='No active'):
        w.snapshot_run(active/'btc','asset_background','btc',project=active)


def test_real_use_metadata_is_not_configuration_promotion(active):
    run=active/'run';r=w.snapshot_run(run,'asset_background','gold',project=active)
    before=w.read(active/w.ACTIVE);log=(active/w.LOG).read_bytes()
    used=w.mark_run_used(run,project=active)
    after=w.read(active/w.ACTIVE)
    assert used['recorded'] and used['used_current_instrument_settings']
    assert after['last_used_at_utc']==after['instruments']['gold']['last_used_at_utc']==used['at_utc']
    assert after['instruments']['oil']['last_used_at_utc'] is None
    assert after['last_updated_at_utc']==before['last_updated_at_utc']
    assert after['revision']==before['revision'] and after['instruments']['gold']['revision']==1
    assert w.configuration_digest(after)==w.configuration_digest(before)
    assert (active/w.LOG).read_bytes()==log
    assert w.verify_snapshot(run,project=active)==r


def test_preparation_validation_and_dry_run_do_not_count_as_use(active):
    run=active/'run';w.snapshot_run(run,'asset_background','gold',project=active)
    original=(active/w.ACTIVE).read_bytes()
    w.load_active(project=active);w.verify_snapshot(run,project=active)
    w.snapshot_run(run,'asset_background','gold',resume=True,project=active)
    assert w.mark_run_used(run,project=active,dry_run=True)['recorded'] is False
    assert (active/w.ACTIVE).read_bytes()==original
    assert not (run/'settings_use.jsonl').exists()


def test_old_run_use_records_old_revision_not_new_settings(active):
    run=active/'run';r=w.snapshot_run(run,'asset_background','gold',project=active)
    promote_gold(active)
    usage=w.mark_run_used(run,project=active)
    assert usage['instrument_revision']==1 and usage['current_instrument_revision_at_use']==2
    assert usage['used_current_instrument_settings'] is False
    assert w.snapshot_run(run,'asset_background','gold',resume=True,project=active)==r


def test_usage_between_candidate_and_promotion_does_not_lose_metadata(active):
    run=active/'run';w.snapshot_run(run,'asset_background','gold',project=active)
    stale=w.load_active(project=active);identity=w.configuration_digest(stale)
    usage=w.mark_run_used(run,project=active)
    result=promote_gold(active,stale,identity)
    assert result['last_use']['at_utc']==usage['at_utc']
    assert result['instruments']['gold']['last_use']==result['last_use']


def test_shared_resource_or_other_instrument_change_is_rejected(active):
    candidate=w.load_active(project=active)
    candidate['instruments']['oil']['workflows']['asset_background']['version']='oil-bad'
    with pytest.raises(ValueError,match='another instrument'):
        promote_gold(active,candidate)
    candidate=w.load_active(project=active)
    candidate['resources']['prompt']['sha256']='changed-shared-resource'
    with pytest.raises(ValueError,match='another instrument'):
        promote_gold(active,candidate)


def test_gold_resource_replacement_preserves_shared_oil_resource_and_prunes_unused(active):
    candidate=w.load_active(project=active)
    new=active/'config/gold.txt';new.write_text('gold-specific')
    candidate['resources']['gold_prompt']={'path':'config/gold.txt','sha256':w.digest(new.read_bytes()),'snapshot':'copy'}
    candidate['resources']['unused']=dict(candidate['resources']['gold_prompt'])
    for workflow in candidate['instruments']['gold']['workflows'].values():workflow['resources']=['gold_prompt']
    result=promote_gold(active,candidate)
    assert set(result['resources'])=={'prompt','gold_prompt'}
    assert result['instruments']['oil']['workflows']['asset_background']['resources']==['prompt']


def test_concurrent_uses_preserve_both_instruments(active):
    runs=[]
    for asset in ['gold','oil']:
        run=active/asset;w.snapshot_run(run,'asset_background',asset,project=active);runs.append(run)
    def record(run):
        return w.mark_run_used(run,project=active)
    with ThreadPoolExecutor(2) as pool:results=list(pool.map(record,runs))
    settings=w.read(active/w.ACTIVE)
    assert all(settings['instruments'][asset]['last_used_at_utc'] for asset in ['gold','oil'])
    assert settings['revision']==1


def test_legacy_snapshots_remain_verifiable_and_resumable():
    base=w.PROJECT/'research/mcp_checks/active_workflow_settings_20261028_v1/snapshot_examples'
    for workflow in w.WORKFLOWS:
        run=base/workflow
        before={p:w.digest(p.read_bytes()) for p in (run/'settings').rglob('*') if p.is_file()}
        r=w.snapshot_run(run,workflow,'gold',resume=True)
        assert r['schema_version']==w.LEGACY_SNAPSHOT
        assert all(w.digest(p.read_bytes())==sha for p,sha in before.items())


def test_legacy_registry_migration_preserves_defaults(tmp_path):
    # A migration is a real logged promotion, not a rewrite of historical snapshots.
    (tmp_path/'config').mkdir()
    source=tmp_path/'config/a.txt';source.write_text('a')
    legacy={'schema_version':w.LEGACY_SCHEMA,'revision':1,'promoted_at_utc':'2025-01-01T00:00:00Z',
       'resources':{'a':{'path':'config/a.txt','sha256':w.digest(source.read_bytes()),'snapshot':'copy'}},
       'workflows':{name:{'version':'same','validation_status':'offline','resources':['a'],
          'defaults':{'batch_size':20},'assets':{'gold':{'resources':[]}}} for name in w.WORKFLOWS}}
    w.promote(legacy,reason='Legacy',project=tmp_path)
    previous=w.read(tmp_path/w.ACTIVE)
    current=w.promote(w.to_instrument_settings(previous),instrument='gold',reason='Migrate',
        expected_sha256=w.digest((tmp_path/w.ACTIVE).read_bytes()),project=tmp_path)
    assert current['instruments']['gold']['workflows']['asset_background']['defaults']=={'batch_size':20}
    assert current['last_used_at_utc'] is None and current['instruments']['gold']['revision']==1


def test_downgrade_or_unscoped_promotion_is_rejected(active):
    current=w.load_active(project=active)
    with pytest.raises(ValueError,match='explicit configured instrument'):
        w.promote(current,reason='Unscoped',expected_configuration_sha256=w.configuration_digest(current),project=active)
    with pytest.raises(ValueError,match='Cannot downgrade'):
        w.promote({'schema_version':w.LEGACY_SCHEMA},reason='Downgrade',project=active)
