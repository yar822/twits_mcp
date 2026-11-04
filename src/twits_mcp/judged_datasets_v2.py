"""Date-aware immutable judge publications. No inference, fetching or live filtering."""
from collections import Counter
from copy import deepcopy
from datetime import datetime,timezone,timedelta
import base64
import json
from pathlib import Path
from .judged_messages import digest,local,instant,read_snapshot,PUBLICATION,PROJECT

VERSION='light-judge-publication-v2'
MODES={'historical_cutoff','strict_available'}
WARMUP_FIELDS={'application','configuration_version','configuration','judge_version','backend','model','reasoning','parent_dataset_id','parent_manifest_sha256'}
SEGMENT_FIELDS={'segment_id','publication_start_utc','publication_end_exclusive_utc','publication_end_inclusive_utc','worldview_id','worldview_version','worldview_sha256','worldview_cutoff_exclusive_utc','worldview_available_at_utc','judgments_available_at_utc','status_counts','total_sources','excluded_digest_count'}
MANIFEST_FIELDS={'version','snapshot_id','dataset_id','configuration_version','asset','instrument','source','published_at_utc','publication_start_utc','publication_end_inclusive_utc','judge_version','worldview_construction_version','backend','model','reasoning','output_fields','total_sources','status_counts','strength_counts','kind_counts','excluded_digest_count','application','parent_snapshot_id','warmup_sources','warmup_start_utc','warmup_end_exclusive_utc','worldview_version','worldview_sha256','worldview_cutoff_exclusive_utc','worldview_available_at_utc'}
ROW_FIELDS={'source_id','text','topics','reason','direction','kind','strength','status','publication_time','channel','classification_available_at_utc','original_output_available_at_utc','validation_available_at_utc','record_available_at_utc','technical_error','held_reason','hold_scope','segment_id','dataset_id','configuration_version','judge_version','worldview_id','worldview_version','worldview_sha256','worldview_cutoff_exclusive_utc','worldview_available_at_utc','backend','model','reasoning'}

def public_segment(s):return {k:deepcopy(v)for k,v in s.items()if k in SEGMENT_FIELDS or k in WARMUP_FIELDS and k!='configuration'}
def public_manifest(m,available=None):
    return {**{k:deepcopy(v)for k,v in m.items()if k in MANIFEST_FIELDS},'segments':[public_segment(s)for s in (segments(m)if available is None else available)]}

def day(value):
    if value is None:return None
    try:
        result=datetime.strptime(value,'%Y-%m-%d').replace(tzinfo=timezone.utc)
        if result.strftime('%Y-%m-%d')!=value:raise ValueError()
        return result
    except (ValueError,TypeError):raise ValueError('as_of must be YYYY-MM-DD, interpreted at 00:00 UTC')from None

def registry(mapping,root):
    if mapping.get('version')==VERSION:return mapping
    if mapping.get('version')not in (None,'light-judge-publication-v1'):raise ValueError('Unsupported judge publication registry version')
    # Legacy-only installations remain usable until their registry is migrated.
    out=dict(version=VERSION,default_configurations={},configurations={},datasets={},configuration_datasets={},current=deepcopy(mapping.get('current',{})))
    for asset,entry in mapping.get('current',{}).items():
        m=manifest(root,entry);ident=m['snapshot_id'];config='legacy:'+m['judge_version']+':'+m['worldview_version']+':'+m['model']+':'+m['reasoning']
        out['default_configurations'][asset]=config;out['configurations'][asset]={config:dict(judge_version=m['judge_version'],backend=m['backend'],model=m['model'],reasoning=m['reasoning'],worldview_construction_version=m.get('worldview_construction_version',m['worldview_version']))}
        out['datasets'][asset]={ident:{**entry,'configuration_version':config}};out['configuration_datasets'][asset]={config:ident}
    return out

def manifest(root,entry):
    raw=local(root,entry['manifest_path']).read_bytes()
    if digest(raw)!=entry['manifest_sha256']:raise ValueError('Published judge manifest hash mismatch')
    return json.loads(raw)

def segments(m):
    if 'segments'in m:return m.get('warmup_segments',[])+m['segments']
    return [dict(segment_id='legacy',publication_start_utc=m['publication_start_utc'],publication_end_inclusive_utc=m['publication_end_inclusive_utc'],worldview_version=m['worldview_version'],worldview_sha256=m['worldview_sha256'],worldview_cutoff_exclusive_utc=m['worldview_cutoff_exclusive_utc'],worldview_available_at_utc=m['worldview_available_at_utc'],judgments_available_at_utc=m.get('published_at_utc'))]

def eligible(s,boundary,mode,m,entry=None):
    if boundary is None:return True
    if instant(s['worldview_cutoff_exclusive_utc'])>boundary:return False
    if mode=='strict_available':
        for value in [s.get('worldview_available_at_utc'),s.get('judgments_available_at_utc'),m.get('published_at_utc'),(entry or{}).get('registered_at_utc',m.get('published_at_utc'))]:
            if not value or instant(value)>boundary:return False
    return True

def failure(code,**fields):
    return dict(status=code,messages=[],count=0,total_count=0,next_cursor=None,new_model_calls=0,telegram_fetches=0,**fields)

def validate_entry(reg,asset,ident,entry,m):
    if m['asset']!=asset or m.get('dataset_id',m['snapshot_id'])!=ident:raise ValueError('Published dataset identity mismatch')
    config=reg.get('configurations',{}).get(asset,{}).get(entry['configuration_version'])
    if config is None:raise ValueError('Unknown registered dataset configuration')
    for key in ['judge_version','model','backend','reasoning']:
        if m.get(key)!=config.get(key):raise ValueError('Published configuration mismatch: '+key)
    if 'segments'in m and m.get('worldview_construction_version')!=config.get('worldview_construction_version'):raise ValueError('Published worldview construction mismatch')
    if m.get('configuration_version',entry['configuration_version'])!=entry['configuration_version']:raise ValueError('Published configuration identity mismatch')
    if 'segments'in m:
        ordered=sorted(m['segments'],key=lambda s:instant(s['publication_start_utc']))
        if not ordered or len({s['segment_id']for s in ordered})!=len(ordered):raise ValueError('Ambiguous published segments')
        for s in ordered:
            if not instant(s['worldview_cutoff_exclusive_utc'])<=instant(s['publication_start_utc'])<instant(s['publication_end_exclusive_utc']):raise ValueError('Invalid segment cutoff/coverage')
        for left,right in zip(ordered,ordered[1:]):
            if instant(left['publication_end_exclusive_utc'])>instant(right['publication_start_utc'])or instant(left['worldview_cutoff_exclusive_utc'])>=instant(right['worldview_cutoff_exclusive_utc']):raise ValueError('Ambiguous segment coverage/cutoff')
        warmup=m.get('warmup_segments',[])
        if len(warmup)>1:raise ValueError('Only one explicit legacy warmup segment is supported')
        for s in warmup:
            if s['segment_id'] in {v['segment_id']for v in ordered}:raise ValueError('Duplicate warmup segment')
            if s.get('application')!='retrospective_legacy_warmup' or not s.get('parent_dataset_id') or not s.get('parent_manifest_sha256') or not s.get('configuration_version') or not s.get('configuration'):raise ValueError('Warmup requires explicit legacy provenance')
            if not instant(s['publication_start_utc'])<instant(s['publication_end_exclusive_utc'])==instant(s['worldview_cutoff_exclusive_utc'])==instant(ordered[0]['publication_start_utc']):raise ValueError('Invalid retrospective warmup coverage/cutoff')
            for key in ['judge_version','backend','model','reasoning']:
                if s.get(key)!=s['configuration'].get(key):raise ValueError('Warmup configuration mismatch')

def coverage_gaps(available,begin,finish,boundary):
    end=min(finish+timedelta(microseconds=1),boundary)if boundary else finish+timedelta(microseconds=1)
    if end<=begin:return []
    position=begin;gaps=[]
    for s in sorted(available,key=lambda s:instant(s['publication_start_utc'])):
        left=instant(s['publication_start_utc']);right=instant(s['publication_end_exclusive_utc'])if s.get('publication_end_exclusive_utc')else instant(s['publication_end_inclusive_utc'])+timedelta(microseconds=1)
        if right<=position or left>=end:continue
        if left>position:gaps.append(dict(start=position.isoformat(),end_exclusive=min(left,end).isoformat()))
        position=max(position,min(right,end))
    if position<end:gaps.append(dict(start=position.isoformat(),end_exclusive=end.isoformat()))
    return gaps

def resolve(reg,asset,configuration_version,dataset_id):
    inventory=reg.get('datasets',{}).get(asset,{})
    if dataset_id:
        entry=inventory.get(dataset_id)
        if not entry:return None,'unknown_dataset'
        if configuration_version and entry['configuration_version']!=configuration_version:raise ValueError('Dataset and configuration_version disagree')
        return (dataset_id,entry['configuration_version'],entry),None
    config=configuration_version or reg.get('default_configurations',{}).get(asset)
    if not config:return None,'no_default_judge_configuration'
    if config not in reg.get('configurations',{}).get(asset,{}):return None,'unknown_judge_configuration'
    candidates={k:v for k,v in inventory.items()if v['configuration_version']==config}
    chosen=reg.get('configuration_datasets',{}).get(asset,{}).get(config)
    if chosen:
        if chosen not in candidates:raise ValueError('Published dataset preference does not match configuration')
    elif len(candidates)==1:chosen=next(iter(candidates))
    elif len(candidates)>1:return None,'ambiguous_judge_dataset'
    else:return None,'no_published_judge_dataset'
    return (chosen,config,candidates[chosen]),None

def list_datasets(*,asset='gold',configuration_version=None,as_of=None,availability_mode='historical_cutoff',project=PROJECT):
    if availability_mode not in MODES:raise ValueError('Unknown availability_mode')
    if availability_mode=='strict_available'and as_of is None:raise ValueError('strict_available requires as_of')
    root=Path(project).resolve();reg=registry(json.loads((root/PUBLICATION).read_bytes()),root);boundary=day(as_of);items=[]
    for ident,entry in reg.get('datasets',{}).get(asset,{}).items():
        config=entry['configuration_version']
        if configuration_version and config!=configuration_version:continue
        m=manifest(root,entry);validate_entry(reg,asset,ident,entry,m);available=[s for s in segments(m)if eligible(s,boundary,availability_mode,m,entry)]
        if not available:continue
        items.append(dict(dataset_id=ident,configuration_version=config,registered_at_utc=entry.get('registered_at_utc',m.get('published_at_utc')),is_default_configuration=config==reg.get('default_configurations',{}).get(asset),is_preferred_dataset=reg.get('configuration_datasets',{}).get(asset,{}).get(config)==ident,latest_eligible_worldview_cutoff=max(s['worldview_cutoff_exclusive_utc']for s in available),eligible_segments=[public_segment(s)for s in available],dataset=public_manifest(m,available)))
    return dict(status='ok'if items else'no_eligible_judge_dataset',asset=asset,as_of=as_of,availability_mode=availability_mode,default_configuration_version=reg.get('default_configurations',{}).get(asset),datasets=items,new_model_calls=0,telegram_fetches=0)

def query(*,asset='gold',start=None,end=None,strength=None,kind=None,status='judged',topic=None,source_ids=None,limit=100,cursor=None,dataset_id=None,configuration_version=None,as_of=None,availability_mode='historical_cutoff',project=PROJECT,mapping=None):
    if type(limit)is not int or not 1<=limit<=500:raise ValueError('limit must be 1..500')
    if status not in {'judged','technical_pending','held','all'}:raise ValueError('Unknown status')
    if strength not in {None,'high','medium','low'}:raise ValueError('Unknown strength')
    if kind not in {None,'driver_information','price_only','unrelated','uncertain','excluded'}:raise ValueError('Unknown kind')
    if source_ids is not None and any(type(i)is not int or i<=0 for i in source_ids):raise ValueError('source_ids must be positive numeric IDs')
    if availability_mode not in MODES:raise ValueError('Unknown availability_mode')
    if availability_mode=='strict_available'and as_of is None:raise ValueError('strict_available requires as_of')
    root=Path(project).resolve();reg=registry(mapping or json.loads((root/PUBLICATION).read_bytes()),root);boundary=day(as_of);token=None
    if cursor:
        try:
            token=json.loads(base64.urlsafe_b64decode(cursor.encode()));assert token['version']==2
            if dataset_id and dataset_id!=token['dataset_id']:raise ValueError()
            if configuration_version and configuration_version!=token['configuration_version']:raise ValueError()
        except Exception:raise ValueError('Cursor does not match dataset/query; restart pagination')from None
    resolved,error=resolve(reg,asset,configuration_version,token['dataset_id']if token else dataset_id)
    if error:
        if token:raise ValueError('Cursor dataset is no longer registered')
        return failure(error,asset=asset,as_of=as_of,availability_mode=availability_mode)
    ident,config,entry=resolved;m=manifest(root,entry);validate_entry(reg,asset,ident,entry,m)
    if token and token['manifest_sha256']!=entry['manifest_sha256']:raise ValueError('Cursor snapshot hash changed')
    available=[s for s in segments(m)if eligible(s,boundary,availability_mode,m,entry)]
    if not available:return failure('no_eligible_worldview'if availability_mode=='historical_cutoff'else'not_available_as_of',dataset_id=ident,configuration_version=config,as_of=as_of)
    path=local(root,entry['manifest_path']);data=local(root,m['messages_path']);stat=lambda p:(p.stat().st_mtime_ns,p.stat().st_size)
    m,rows=read_snapshot(str(root),entry['manifest_path'],entry['manifest_sha256'],stat(path),stat(data))
    begin=instant(start)if start else instant(m['publication_start_utc']);finish=instant(end,True)if end else instant(m['publication_end_inclusive_utc'])
    if begin>finish:raise ValueError('start must not exceed end')
    filters=dict(asset=asset,start=begin.isoformat(),end=finish.isoformat(),strength=strength,kind=kind,status=status,topic=topic,source_ids=sorted(set(source_ids))if source_ids is not None else None,limit=limit,as_of=as_of,availability_mode=availability_mode,dataset_id=dataset_id,configuration_version=configuration_version)
    binding=digest(json.dumps([entry['manifest_sha256'],filters],sort_keys=True).encode());offset=0
    if token:
        if token.get('binding')!=binding or type(token.get('offset'))is not int or token['offset']<0:raise ValueError('Cursor does not match snapshot/query; restart pagination')
        offset=token['offset']
    by_id={s['segment_id']:s for s in available};selected=[]
    for row in rows:
        at=instant(row['publication_time']);segment=by_id.get(row.get('segment_id','legacy'))
        if not segment or not begin<=at<=finish or boundary is not None and at>=boundary:continue
        if 'segments'in m:
            # Never apply a later worldview backward, or carry an old view beyond
            # a newer registered cutoff simply because newer coverage is absent.
            cutoffs=[instant(s['worldview_cutoff_exclusive_utc'])for s in available if instant(s['worldview_cutoff_exclusive_utc'])<=at]
            if segment.get('application')!='retrospective_legacy_warmup' and (not cutoffs or instant(segment['worldview_cutoff_exclusive_utc'])!=max(cutoffs)):continue
            if not instant(segment['publication_start_utc'])<=at<instant(segment['publication_end_exclusive_utc']):raise ValueError('Published row outside bound segment')
            if row.get('worldview_sha256')!=segment['worldview_sha256']:raise ValueError('Published row/worldview binding mismatch')
        if availability_mode=='strict_available'and boundary is not None:
            available_at=row.get('classification_available_at_utc')if row['status']=='judged'else row.get('record_available_at_utc')
            if not available_at or instant(available_at)>boundary:continue
        if status!='all'and row['status']!=status:continue
        if strength is not None and row['strength']!=strength:continue
        if kind is not None and row['kind']!=kind:continue
        if topic is not None and topic not in row['topics']:continue
        if source_ids is not None and row['source_id']not in source_ids:continue
        selected.append(row)
    if offset>len(selected):raise ValueError('Cursor offset exceeds result set')
    next_cursor=base64.urlsafe_b64encode(json.dumps(dict(version=2,dataset_id=ident,configuration_version=config,manifest_sha256=entry['manifest_sha256'],binding=binding,offset=offset+limit)).encode()).decode()if offset+limit<len(selected)else None
    return dict(status='ok',messages=[{k:deepcopy(v)for k,v in row.items()if k in ROW_FIELDS}for row in selected[offset:offset+limit]],count=len(selected[offset:offset+limit]),total_count=len(selected),next_cursor=next_cursor,summary=dict(status=dict(Counter(r['status']for r in selected)),strength=dict(Counter(r['strength']for r in selected if r['strength']is not None)),kind=dict(Counter(r['kind']for r in selected if r['kind']is not None))),dataset=public_manifest(m,available),resolved=dict(dataset_id=ident,configuration_version=config,manifest_sha256=entry['manifest_sha256'],registered_at_utc=entry.get('registered_at_utc',m.get('published_at_utc')),as_of=as_of,availability_mode=availability_mode,latest_eligible_worldview_cutoff=max(s['worldview_cutoff_exclusive_utc']for s in available),eligible_segments=[s['segment_id']for s in available]),filters=filters,timezone='UTC',requested_outside_coverage=begin<instant(m['publication_start_utc'])or finish>instant(m['publication_end_inclusive_utc']),coverage_gaps=coverage_gaps(available,begin,finish,boundary),publication_clamped_by_as_of=boundary is not None and finish>=boundary,coverage_note='Saved selected headlines only; missing coverage is not unrelated. as_of is 00:00 UTC and excludes later headlines. historical_cutoff permits retrospective computation; strict_available also requires actual publication and classification availability.',new_model_calls=0,telegram_fetches=0)
