from collections import Counter
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import pytest
from twits_mcp import judged_messages as j
from twits_mcp import judge_promotion as promotion

def save(path,value):path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(value)+'\n')
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def test_replace_window_requires_exact_existing_source_coverage():
    window = dict(start_utc='2025-10-20T00:00:00Z', end_exclusive_utc='2025-10-27T00:00:00Z')
    inside = dict(source_id=1, text='Published original', publication_time='2025-10-20T00:00:00Z')
    outside = dict(source_id=2, text='Other week', publication_time='2025-10-27T00:00:00Z')
    seen = {1: (inside['text'], j.instant(inside['publication_time']))}
    assert promotion.replace_window_rows([inside, outside], seen, window) == ({1: inside}, [outside])
    with pytest.raises(ValueError, match='missing published source'):
        promotion.replace_window_rows([inside, outside], {}, window)
    with pytest.raises(ValueError, match='identity changed'):
        promotion.replace_window_rows([inside, outside], {1: ('Changed', seen[1][1])}, window)
    with pytest.raises(ValueError, match='out-of-window'):
        promotion.replace_window_rows([inside, outside], {**seen, 2: seen[1]}, window)


def dataset(root,ident='first',config='c1',grade='high'):
    cfg=dict(judge_version='judge-v1',worldview_construction_version='world-v1',backend='zcode_cli',model='GLM-5.3',reasoning='low',output_contract='seven')
    dates=[('2025-10-20','2026-02-20'),('2026-02-20','2026-06-20'),('2026-06-20','2026-11-02')];segments=[];rows=[]
    for number,(start,end)in enumerate(dates):
        seg=dict(segment_id=str(number),publication_start_utc=start+'T00:00:00Z',publication_end_exclusive_utc=end+'T00:00:00Z',worldview_cutoff_exclusive_utc=start+'T00:00:00Z',worldview_sha256=str(number)*64,worldview_available_at_utc='2026-10-31T00:00:00Z',judgments_available_at_utc='2026-11-01T00:00:00Z',worldview_version='reviewed-v1',keyword_rules=['PRIVATE'])
        for day in [start,{'2025-10-20':'2026-02-19','2026-02-20':'2026-06-19','2026-06-20':'2026-07-01'}[start]]:
            rows.append(dict(source_id=len(rows)+1,text='Original news',topics=['Monetary'],reason=ident,direction='positive',kind='driver_information',strength=grade,status='judged',publication_time=day+'T12:00:00Z',classification_available_at_utc='2026-11-01T00:00:00Z',segment_id=str(number),worldview_sha256=seg['worldview_sha256'],worldview_cutoff_exclusive_utc=seg['worldview_cutoff_exclusive_utc'],worldview_available_at_utc=seg['worldview_available_at_utc'],worldview_version=seg['worldview_version'],dataset_id=ident,configuration_version=config,judge_version='judge-v1',backend='zcode_cli',model='GLM-5.3',reasoning='low',private_audit={'file':'PRIVATE'}))
        seg.update(total_sources=2,status_counts={'judged':2});segments.append(seg)
    held={**rows[-1],'source_id':7,'publication_time':'2026-07-02T12:00:00Z','kind':None,'strength':None,'direction':None,'topics':[],'reason':None,'status':'held','classification_available_at_utc':None,'record_available_at_utc':'2026-11-01T00:00:00Z'};rows.append(held);segments[-1].update(total_sources=3,status_counts={'judged':2,'held':1})
    folder=root/'worldview_output'/ident;folder.mkdir(parents=True);messages=folder/'messages.jsonl';messages.write_text(''.join(json.dumps(r)+'\n'for r in rows))
    m=dict(version='light-judge-mcp-snapshot-v2',asset='gold',snapshot_id=ident,dataset_id=ident,configuration_version=config,configuration=cfg,**cfg,published_at_utc='2026-11-02T01:00:00Z',publication_start_utc='2025-10-20T00:00:00Z',publication_end_inclusive_utc='2026-11-01T23:59:59.999999Z',messages_path=messages.relative_to(root).as_posix(),messages_sha256=sha(messages),total_sources=7,status_counts={'judged':6,'held':1},segments=segments,secret={'keyword_rules':['PRIVATE']})
    manifest=folder/'manifest.json';save(manifest,m);save(folder/'artifact_hashes.json',{n:sha(folder/n)for n in ['manifest.json','messages.jsonl']})
    return dict(configuration_version=config,manifest_path=manifest.relative_to(root).as_posix(),manifest_sha256=sha(manifest)),cfg

@pytest.fixture
def published(tmp_path):
    entry,cfg=dataset(tmp_path);reg=dict(version='light-judge-publication-v2',revision=1,default_configurations={'gold':'c1'},configurations={'gold':{'c1':cfg}},datasets={'gold':{'first':entry}},configuration_datasets={'gold':{'c1':'first'}},current={'gold':{k:entry[k]for k in ['manifest_path','manifest_sha256']}});save(tmp_path/j.PUBLICATION,reg)
    return tmp_path,reg

def query(published,**kwargs):return j.query(project=published[0],**kwargs)

def test_dated_segments_route_per_headline_and_do_not_use_future_cutoffs(published):
    result=query(published,as_of='2026-03-01')
    assert [r['source_id']for r in result['messages']]==[1,2,3]
    assert result['resolved']['latest_eligible_worldview_cutoff']=='2026-02-20T00:00:00Z'
    assert result['resolved']['eligible_segments']==['0','1']
    assert {r['source_id']:r['segment_id']for r in result['messages']}=={1:'0',2:'0',3:'1'}
    assert [s['segment_id']for s in result['dataset']['segments']]==['0','1']

def test_day_start_is_exclusive_for_headlines_and_inclusive_for_cutoffs(published):
    result=query(published,as_of='2026-02-20')
    assert result['resolved']['latest_eligible_worldview_cutoff']=='2026-02-20T00:00:00Z'
    assert [r['source_id']for r in result['messages']]==[1,2]
    assert query(published,as_of='2025-10-19')['status']=='no_eligible_worldview'

def test_strict_actual_availability_includes_publication_not_just_cutoff(published):
    assert query(published,as_of='2026-03-01',availability_mode='strict_available')['status']=='not_available_as_of'
    assert query(published,as_of='2026-11-02',availability_mode='strict_available')['total_count']==0
    assert query(published,as_of='2026-11-03',availability_mode='strict_available')['total_count']==6
    assert query(published,as_of='2026-11-03',availability_mode='strict_available',status='held')['total_count']==1
    with pytest.raises(ValueError,match='requires as_of'):query(published,availability_mode='strict_available')

def test_listing_filters_eligible_datasets_and_identifies_default(published):
    root,_=published
    result=j.list_datasets(project=root,as_of='2026-03-01');item=result['datasets'][0]
    assert item['is_default_configuration']and item['is_preferred_dataset']
    assert len(item['eligible_segments'])==2
    assert j.list_datasets(project=root,as_of='2025-01-01')['datasets']==[]
    assert j.list_datasets(project=root,as_of='2026-03-01',availability_mode='strict_available')['datasets']==[]

def test_strict_mode_checks_registration_time_as_well_as_built_snapshot(published):
    root,reg=published;reg['datasets']['gold']['first']['registered_at_utc']='2026-11-03T01:00:00Z';save(root/j.PUBLICATION,reg)
    assert query(published,as_of='2026-11-03',availability_mode='strict_available')['status']=='not_available_as_of'
    assert query(published,as_of='2026-11-04',availability_mode='strict_available')['total_count']==6

def test_held_and_legacy_technical_status_do_not_become_low(published):
    assert query(published)['total_count']==6
    result=query(published,status='held');assert result['total_count']==1
    assert result['messages'][0]['strength']is None and result['messages'][0]['kind']is None
    assert query(published,status='technical_pending')['total_count']==0
    assert query(published,status='all')['total_count']==7

def test_no_instrument_or_configuration_fallback_and_exact_selection(published):
    assert query(published,asset='oil')['status']=='no_default_judge_configuration'
    assert query(published,configuration_version='unknown')['status']=='unknown_judge_configuration'
    assert query(published,dataset_id='missing')['status']=='unknown_dataset'
    with pytest.raises(ValueError,match='disagree'):query(published,dataset_id='first',configuration_version='other')
    assert query(published,dataset_id='first',as_of='2025-01-01')['status']=='no_eligible_worldview'

def test_pagination_pins_original_dataset_after_hot_default_change(published):
    root,reg=published;page=query(published,limit=2)
    entry,cfg=dataset(root,'second',grade='low');reg['datasets']['gold']['second']=entry;reg['configuration_datasets']['gold']['c1']='second';save(root/j.PUBLICATION,reg)
    assert query(published)['messages'][0]['strength']=='low'
    rest=query(published,limit=2,cursor=page['next_cursor']);assert rest['resolved']['dataset_id']=='first'and rest['messages'][0]['strength']=='high'
    for change in [dict(limit=3),dict(limit=2,as_of='2026-03-01'),dict(limit=2,strength='low'),dict(limit=2,dataset_id='second')]:
        with pytest.raises(ValueError,match='Cursor'):query(published,cursor=page['next_cursor'],**change)

def test_registration_is_separate_from_default_promotion_and_scoped(published):
    root,reg=published;entry,cfg=dataset(root,'second',config='c2')
    reg['default_configurations']['oil']='oil-default';reg['datasets']['oil']={'untouched':{'private':'unchanged'}};save(root/j.PUBLICATION,reg)
    r=promotion.mutate(asset='gold',action='register',manifest_path=root/entry['manifest_path'],reason='test',expected_sha256=promotion.identity(root),project=root)
    assert r['default_configurations']['gold']=='c1'and r['datasets']['oil']==reg['datasets']['oil']
    identity=promotion.identity(root)
    promotion.mutate(asset='gold',action='register',manifest_path=root/entry['manifest_path'],reason='idempotent',expected_sha256=identity,project=root)
    assert promotion.identity(root)==identity
    with pytest.raises(ValueError,match='changed'):promotion.mutate(asset='gold',action='promote',configuration_version='c2',dataset_id='second',reason='stale',expected_sha256='stale',project=root)
    result=promotion.mutate(asset='gold',action='promote',configuration_version='c2',dataset_id='second',reason='test',expected_sha256=identity,project=root)
    assert result['default_configurations']['gold']=='c2'and result['default_configurations']['oil']=='oil-default'
    assert result['current']['gold']['manifest_path']==entry['manifest_path']

def test_multiple_revisions_require_preference_not_filename_order(published):
    root,reg=published;entry,_=dataset(root,'second');reg['datasets']['gold']['second']=entry;reg['configuration_datasets']['gold']={};save(root/j.PUBLICATION,reg)
    assert query(published)['status']=='ambiguous_judge_dataset'

def test_public_outputs_allowlist_nested_private_metadata(published):
    result=query(published);listing=j.list_datasets(project=published[0])
    assert 'PRIVATE'not in json.dumps(result)and 'PRIVATE'not in json.dumps(listing)
    assert 'messages_path'not in result['dataset']and 'private_audit'not in result['messages'][0]
    result['messages'][0]['topics'].append('mutated');assert query(published)['messages'][0]['topics']==['Monetary']

@pytest.mark.parametrize('name',['manifest.json','messages.jsonl'])
def test_hash_corruption_fails_closed(published,name):
    root,_=published;query(published)
    with(root/'worldview_output/first'/name).open('ab')as f:f.write(b' ')
    with pytest.raises(ValueError,match='hash mismatch'):query(published)

def test_overlap_or_future_cutoff_cannot_be_selected(published):
    root,reg=published;path=root/reg['datasets']['gold']['first']['manifest_path'];m=json.loads(path.read_bytes());m['segments'][0]['worldview_cutoff_exclusive_utc']='2026-01-01T00:00:00Z';save(path,m);reg['datasets']['gold']['first']['manifest_sha256']=sha(path);save(root/j.PUBLICATION,reg)
    with pytest.raises(ValueError,match='cutoff'):query(published)

def test_strict_date_format_and_coverage_gaps(published):
    with pytest.raises(ValueError,match='YYYY-MM-DD'):query(published,as_of='2026-3-1')
    result=query(published,start='2025-10-01',end='2025-10-21');assert result['coverage_gaps'][0]['start'].startswith('2025-10-01')

def test_publication_rejects_false_row_cutoff_even_when_hashes_match(published):
    root,_=published;folder=root/'worldview_output/first';file=folder/'messages.jsonl';rows=[json.loads(line)for line in file.read_text().splitlines()]
    rows[0]['worldview_cutoff_exclusive_utc']='2026-06-20T00:00:00Z';file.write_text(''.join(json.dumps(r)+'\n'for r in rows));m=json.loads((folder/'manifest.json').read_bytes());m['messages_sha256']=sha(file);save(folder/'manifest.json',m)
    with pytest.raises(ValueError,match='worldview metadata'):promotion.validate_export(root,folder/'manifest.json')

def test_unknown_registry_schema_is_not_silently_migrated(published):
    root,reg=published;reg['version']='future-schema';save(root/j.PUBLICATION,reg)
    with pytest.raises(ValueError,match='Unsupported'):query(published)

def test_mcp_registration_has_version_and_availability_fields():
    import asyncio
    from twits_mcp.server import mcp
    async def check():
        tools={t.name:t for t in await mcp.list_tools()}
        assert 'list_judge_datasets'in tools
        assert {'dataset_id','configuration_version','as_of','availability_mode'}<=tools['get_judged_messages'].inputSchema['properties'].keys()
    asyncio.run(check())

@pytest.fixture
def with_warmup(published):
    root,reg=published
    source=json.loads((root/'worldview_output/first/messages.jsonl').read_text().splitlines()[0])
    row={k:v for k,v in source.items() if k not in {'segment_id','configuration_version','dataset_id','private_audit','worldview_id'}}
    row.update(source_id=100,publication_time='2025-10-15T12:00:00Z',judge_version='judge-old',worldview_version='world-old',worldview_sha256='a'*64)
    cfg=dict(reg['configurations']['gold']['c1'],judge_version='judge-old',worldview_construction_version='world-old')
    folder=root/'worldview_output/legacy';folder.mkdir();file=folder/'messages.jsonl';file.write_text(json.dumps(row)+'\n')
    m=dict(version='light-judge-mcp-snapshot-v1',snapshot_id='legacy',asset='gold',**cfg,worldview_version='world-old',worldview_sha256='a'*64,worldview_cutoff_exclusive_utc='2025-10-20T00:00:00Z',worldview_available_at_utc=row['worldview_available_at_utc'],published_at_utc='2026-11-01T00:00:00Z',publication_start_utc='2025-10-10T00:00:00Z',publication_end_inclusive_utc='2025-10-19T23:59:59.999999Z',warmup_start_utc='2025-10-10T00:00:00Z',warmup_end_exclusive_utc='2025-10-20T00:00:00Z',warmup_sources=1,total_sources=1,status_counts={'judged':1},messages_path=file.relative_to(root).as_posix(),messages_sha256=sha(file))
    save(folder/'manifest.json',m)
    reg['configurations']['gold']['old']=cfg
    reg['datasets']['gold']['legacy']=dict(configuration_version='old',manifest_path=(folder/'manifest.json').relative_to(root).as_posix(),manifest_sha256=sha(folder/'manifest.json'))
    save(root/j.PUBLICATION,reg)
    path=promotion.add_warmup(asset='gold',dataset_id='combined',parent_dataset_id='first',warmup_dataset_id='legacy',project=root)
    promotion.mutate(asset='gold',action='register',manifest_path=path,reason='copy warmup',expected_sha256=promotion.identity(root),project=root)
    promotion.mutate(asset='gold',action='promote',configuration_version='c1',dataset_id='combined',reason='include warmup',expected_sha256=promotion.identity(root),project=root)
    return root,reg,row


def test_legacy_warmup_preserves_judgments_and_main_results(with_warmup):
    root,_,original=with_warmup
    combined=j.query(project=root)
    assert combined['total_count']==7
    warm=combined['messages'][0]
    assert warm['configuration_version']=='old' and warm['judge_version']=='judge-old'
    assert all(warm[k]==v for k,v in original.items())
    prior=j.query(project=root,dataset_id='first',status='all')['messages']
    later=j.query(project=root,start='2025-10-20',status='all')['messages']
    assert [{k:v for k,v in r.items()if k!='dataset_id'}for r in prior]==[{k:v for k,v in r.items()if k!='dataset_id'}for r in later]
    assert j.query(project=root,start='2025-10-10',end='2025-10-19')['total_count']==1
    assert j.query(project=root,status='held')['total_count']==1


def test_warmup_never_bypasses_as_of_cutoff_or_actual_availability(with_warmup):
    root,_,_=with_warmup
    assert j.query(project=root,as_of='2025-10-19')['status']=='no_eligible_worldview'
    at_cutoff=j.query(project=root,as_of='2025-10-20')
    assert [r['source_id']for r in at_cutoff['messages']]==[100]
    assert j.query(project=root,as_of='2026-03-01',availability_mode='strict_available')['status']=='not_available_as_of'
    assert 'PRIVATE'not in json.dumps(j.query(project=root))
    assert j.query(project=root,configuration_version='old')['total_count']==1


def test_warmup_requires_explicit_bounded_legacy_provenance(with_warmup):
    root,_,_=with_warmup
    folder=root/'worldview_output/combined';m=json.loads((folder/'manifest.json').read_bytes())
    m['warmup_segments'][0]['publication_end_exclusive_utc']='2025-10-21T00:00:00Z'
    save(folder/'manifest.json',m)
    with pytest.raises(ValueError,match='warmup coverage'):promotion.validate_export(root,folder/'manifest.json')
    with pytest.raises(ValueError,match='already exists'):promotion.add_warmup(asset='gold',dataset_id='combined',parent_dataset_id='first',warmup_dataset_id='legacy',project=root)
