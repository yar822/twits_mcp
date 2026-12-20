"""Real finite preparations with temporary SQL; no model/network calls."""
import hashlib
import json
from collections import Counter
from pathlib import Path
import shutil
import sqlite3
import pytest

from tests.test_message_filter_pipeline import baseline, upgrade, CHANNEL, HEADLINE
from research.llm_benchmarks.register_shared_message_loader_v1 import candidate,ROOT
from twits_mcp import workflow_settings as settings
from worldview_create import construction_v15 as constructor
from worldview_create.evidence_candidates_v3_3 import prepare_candidates
from worldview_judge import unattended_v19 as judge


@pytest.fixture
def project(baseline):
    db,storage,out=upgrade(baseline)
    root=out.parent/'project';root.mkdir()
    cfg=candidate()
    # The v19/v20 regression fixtures must keep their original prompt binding
    # when the production judge moves to a newer version.
    parent = settings.read(ROOT/'research/filters/shared_message_loader_20261105_v1/judge_smoke/settings/active_workflows.json')
    parent_judge = parent['instruments']['gold']['workflows']['worldview_judging']
    cfg['instruments']['gold']['workflows']['worldview_judging'] = parent_judge
    for name in parent_judge['resources']:
        cfg['resources'].setdefault(name, parent['resources'][name])
    for name in ('judge_scheduled_engine', 'judge_durable_seed'):
        cfg['resources'][name] = parent['resources'][name]
    workflow = cfg['instruments']['gold']['workflows']['worldview_creation']
    binding = workflow['asset_settings']['construction_bindings']['evidence']
    runner_resource = workflow['runner_resource']
    cfg['resources'][runner_resource].update(
        path='worldview_create/construction_v15.py', sha256=constructor.sha(constructor.__file__),
    )
    paths={v['path']for v in cfg['resources'].values()}
    paths.update(constructor.dependencies(ROOT,['worldview_create/construction_v15.py']))
    paths.add('src/twits_mcp/__init__.py')
    # This fixture deliberately runs v15, whose bootstrap is a literal runtime
    # dependency; the current selected construction version need not include it.
    paths.add('worldview_create/construction_bootstrap_v15.py')
    for relative in paths:
        target=root/relative;target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(ROOT/relative,target)
    target=root/'data/market_twits.sqlite3';target.parent.mkdir(exist_ok=True)
    with sqlite3.connect(db)as source,sqlite3.connect(target)as destination:source.backup(destination)
    data=root/'data/fixture_evidence';data.mkdir()
    with sqlite3.connect(target)as c:
        rows=[dict(source_id=f'marketfeed:{i}',publication_time=at,text=text,
                   source_text_sha256=hashlib.sha256(text.encode()).hexdigest(),
                   decision='include' if i==2 else 'uncertain',reason='Saved original evidence',
                   execution_request_id='offline-fixture',selection_available_at_utc='2026-11-11T00:00:00Z')
              for i,at,text in c.execute('SELECT message_id,message_datetime,message FROM messages WHERE channel_id=? ORDER BY message_id',(CHANNEL,))]
    (data/'decisions.jsonl').write_text(''.join(json.dumps(r)+'\n'for r in rows),encoding='utf8')
    scope = {'start_utc':'2025-01-01T00:00:00Z','end_exclusive_utc':'2026-12-01T00:00:00Z'}
    constructor.save(data/'summary.json',{
        'scope':scope,'pending':0,'prompt':'offline-fixture','candidate_count':len(rows),
        'counts':dict(Counter(row['decision'] for row in rows)),
        'files':{'decisions.jsonl':constructor.sha(data/'decisions.jsonl')},
    })
    constructor.save(data/'publication.json',{
        'schema':'gold-background-publication-v1','status':'complete','revision':'v4-offline-fixture',
        'instrument':'GC1!','channel':'marketfeed','channel_id':CHANNEL,
        'scope':scope,'published_at_utc':'2026-11-11T00:00:00Z',
        **{role:{'path':f'data/fixture_evidence/{role}.json{suffix}',
                 'sha256':constructor.sha(data/f'{role}.json{suffix}')}
           for role,suffix in (('summary',''),('decisions','l'))},
    })
    cfg['resources'][binding].update(path='data/fixture_evidence/publication.json',sha256=constructor.sha(data/'publication.json'))
    # Use the real promotion contract even for the isolated fixture.
    existing=json.loads((ROOT/'config/active_workflows.json').read_bytes())
    constructor.save(root/'config/active_workflows.json',existing)
    settings.promote(cfg,instrument='gold',reason='Offline shared reader fixture',project=root,expected_configuration_sha256=settings.configuration_digest(existing))
    return root


def test_background_candidates_use_shared_digest_and_duplicate_flags(baseline):
    db,s,out=upgrade(baseline)
    result=prepare_candidates(db,'2026-01-01','2026-01-02',out.parent/'new_candidates')
    assert result['candidate_count']==1
    assert result['message_filter']['counts']=={'input':3,'eligible':1,'excluded':2}
    assert 'window_hours'not in result['deduplication']


def test_background_snapshot_entry_consumes_copied_profile_and_loader(project):
    from worldview_create.evidence_candidates_v3_3 import prepare_from_snapshot
    run=project/'background_run'
    settings.snapshot_run(run,'asset_background','gold',scope={'start_utc':'2026-01-01','end_exclusive_utc':'2026-01-02'},project=project)
    result=prepare_from_snapshot(run,project=project)
    assert result['candidate_count']==1
    assert (run/'processing/filter_provenance.json').is_file()


def test_judge_preparation_filters_supplied_jsonl_and_freezes(project,monkeypatch):
    source=project/'sources.jsonl'
    with sqlite3.connect(project/'data/market_twits.sqlite3')as c:
        rows=[dict(source_id=i,text=text,publication_time=at)for i,at,text in c.execute('SELECT message_id,message_datetime,message FROM messages WHERE channel_id=?',(CHANNEL,))]
    judge.write_rows(source,rows)
    run=project/'judge_run'
    p=judge.prepare(run,'gold',source,'2026-01-01T00:00:00Z','2026-01-02T00:00:00Z',project=project)
    assert p['total_sources']==1 and p['message_filter']['counts']['excluded']==2
    assert json.loads((run/'inputs/sources.jsonl').read_text())['source_id']==2
    assert (run/'inputs/original_sources.jsonl').read_bytes()==source.read_bytes()
    # Verification/resume inputs do not consult later raw state.
    monkeypatch.setattr(sqlite3,'connect',lambda *a,**kw:pytest.fail('Verification must not reread SQL'))
    assert judge.verify(run)['message_filter']==p['message_filter']


def test_constructor_filters_include_and_uncertain_and_freezes(project,monkeypatch):
    run=project/'construction_run'
    constructor.prepare(run,'gold','2026-01-02T00:00:00Z',project=project)
    p=json.loads((run/'protocol.json').read_bytes())
    assert p['evidence_dataset_version']=='v4-offline-fixture'
    assert p['selection_prompt_versions']==['offline-fixture']
    assert p['sources']==1 and p['message_filter']['counts']=={'input':3,'eligible':1,'excluded':2}
    payload=json.loads((run/'inputs/evidence_payload.json').read_text())
    assert [r['source_id']for r in payload['include']]==[2] and payload['uncertain']==[]
    assert [r['source_id']for r in constructor.eligible_archive_rows(run)]==[2]
    assert p['archive_message_filter']['counts']=={'input':3,'eligible':1,'excluded':2}
    monkeypatch.setattr(sqlite3,'connect',lambda *a,**kw:pytest.fail('Verification must not reread SQL'))
    assert constructor.verify(run)['sources']==1

def test_judge_matches_frozen_worldview_after_sql_eligibility(project, monkeypatch):
    from tests.test_message_filter_pipeline import DIGEST, msg
    from twits_mcp.message_filter_pipeline_v1 import drain
    from twits_mcp.storage import MessageStorage
    from worldview_judge import job, unattended_v20

    cfg = settings.load_active(project=project)
    identity = settings.configuration_digest(cfg)
    additions = {
        'judge_unattended_runner': ('worldview_judge/unattended_v20.py', unattended_v20.VERSION),
        'judge_unattended_manifest': ('config/worldview_judging/light_unattended_workflow_v20.json', None),
        'judge_dependency_worldview_retrieval_v2': ('research/llm_benchmarks/worldview_retrieval_v2.py', None),
    }
    resources = cfg['instruments']['gold']['workflows']['worldview_judging']['resources']
    for name, (relative, version) in additions.items():
        shutil.copyfile(ROOT/relative, project/relative)
        cfg['resources'][name] = dict(path=relative, sha256=judge.sha(ROOT/relative), snapshot='copy')
        if version:
            cfg['resources'][name]['version'] = version
        if name not in resources:
            resources.append(name)
    settings.promote(cfg, instrument='gold', reason='Test keyword retrieval', project=project,
                     expected_configuration_sha256=identity)
    runner = job.selected_runner('gold', project=project)

    db = project/'data/market_twits.sqlite3'
    match = 'Markets price in a Fed rate cut after US CPI'
    MessageStorage(db).upsert_messages([
        msg(4, match, 3),
        msg(5, match, 4),
        msg(6, DIGEST.replace(HEADLINE, match), 5),
    ])
    drain(db, CHANNEL)
    source = project/'keyword_sources.jsonl'
    with sqlite3.connect(db) as connection:
        runner.write_rows(source, [
            dict(source_id=i, text=text, publication_time=at)
            for i, at, text in connection.execute(
                'SELECT message_id,message_datetime,message FROM messages WHERE channel_id=? ORDER BY message_id',
                (CHANNEL,),
            )
        ])
    start, end = '2026-01-01T00:00:00Z', '2026-01-02T00:00:00Z'
    run = project/'keyword_judge_run'
    protocol = runner.prepare(run, 'gold', source, start, end, project=project)
    assert protocol['message_filter']['counts'] == {'input': 6, 'eligible': 2, 'excluded': 4}
    assert protocol['keyword_retrieval']['matched'] == protocol['total_sources'] == 1
    assert runner.read(run/'inputs/keyword_retrieval.json')['decisions'] == [
        {'source_id': 2, 'topic_ids': []},
        {'source_id': 4, 'topic_ids': ['us_data_fed_rate_path']},
    ]
    state = runner.State(run)
    try:
        assert [(row['id'], row['text']) for row in state.all_sources()] == [(4, match)]
    finally:
        state.close()

    only_unmatched = project/'unmatched.jsonl'
    runner.write_rows(only_unmatched, [dict(source_id=2, text=HEADLINE)])
    empty_run = project/'empty_keyword_judge_run'
    with pytest.raises(ValueError, match='No eligible headlines matched'):
        runner.prepare(empty_run, 'gold', only_unmatched, start, end, project=project)
    assert runner.read(empty_run/'inputs/keyword_retrieval.json')['matched'] == 0
    assert not (empty_run/'protocol.json').exists()

    monkeypatch.setattr(sqlite3, 'connect', lambda *a, **kw: pytest.fail('Verification must not reread SQL'))
    assert runner.verify(run)['keyword_retrieval'] == protocol['keyword_retrieval']
