"""Validated immutable exports and atomic judge registry registration/promotion."""
from collections import Counter
from copy import deepcopy
from datetime import datetime,timezone,timedelta
import argparse
import json
from pathlib import Path
import re
import sqlite3
from . import workflow_settings as settings
from .judged_messages import PROJECT,PUBLICATION,digest,local,read_snapshot,instant
from .judged_datasets_v2 import registry,VERSION
from worldview_judge.unattended_state_v2 import run_lock

FIELDS=['source_id','text','topics','reason','direction','kind','strength']
def read(p):return json.loads(Path(p).read_bytes())
def sha(p):return digest(Path(p).read_bytes())
def now():return datetime.now(timezone.utc).isoformat().replace('+00:00','Z')
def write(p,value):
    Path(p).write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf8')

def build(*,asset,configuration_version,dataset_id,runs,project=PROJECT):
    from worldview_judge.job import frozen_protocol
    from importlib import import_module
    project=Path(project).resolve()
    if not re.fullmatch(r'[A-Za-z0-9_-]+',dataset_id):raise ValueError('Unsafe dataset ID')
    output=project/'worldview_output'/dataset_id
    if output.exists():raise ValueError('Dataset already exists; verify/register it, never overwrite')
    exported=[];segments=[];seen=set();configuration=None;evidence=[]
    for raw in runs:
        run=Path(raw).resolve();p=frozen_protocol(run);su=read(run/'SUMMARY.json');audit=read(run/'FINAL_AUDIT.json')
        if p['asset']!=asset or su['status']!='completed'or audit['status']!='passed'or not audit['checks']or not all(audit['checks'].values()):raise ValueError('Completed same-asset audited run required')
        if any(su.get(k,0)for k in ['technical','exhausted','untouched']):raise ValueError('Unresolved technical work cannot be published')
        resolved=read(run/'settings/resolved_settings.json');world_role=resolved['asset_settings']['unattended_bindings']['worldview'];worldview=read(run/resolved['resources'][world_role]['run_path'])
        construction=worldview.get('prompt_version')
        if not construction:raise ValueError('Explicit construction prompt_version required')
        config=dict(judge_version=p['workflow_version'],worldview_construction_version=construction,backend=p['effective_settings']['backend'],model=p['effective_settings']['model'],reasoning=p['effective_settings']['reasoning'],output_contract=p['validator_version'])
        if configuration is not None and config!=configuration:raise ValueError('Mixed judging configurations')
        configuration=config;cutoff=p['cutoff_exclusive_utc'];begin=p['start_utc'];end=p['end_exclusive_utc']
        if instant(begin)<instant(cutoff):raise ValueError('Future-cutoff worldview cannot be assigned to earlier headlines')
        segment_id='cutoff_'+cutoff[:10].replace('-','');world_id=f"{asset}/{p['worldview_version']}_cutoff_{cutoff[:10]}_{p['worldview_sha256'][:12]}"
        segment=dict(segment_id=segment_id,publication_start_utc=begin,publication_end_exclusive_utc=end,worldview_id=world_id,worldview_version=p['worldview_version'],worldview_sha256=p['worldview_sha256'],worldview_cutoff_exclusive_utc=cutoff,worldview_available_at_utc=p['worldview_available_at_utc'],judgments_available_at_utc=audit['at_utc'])
        names={t['name']for t in read(run/p['reference'])['topics']};contract=import_module(p['validator_module']);part=[];excluded=0
        with sqlite3.connect((run/'checkpoint.sqlite3').as_uri()+'?mode=ro',uri=True)as db:
            db.row_factory=sqlite3.Row;counts=dict(db.execute('SELECT status,COUNT(*)FROM sources GROUP BY status'))
            if sum(counts.values())!=p['total_sources']or counts.get('accepted',0)!=su['accepted']or counts.get('held',0)!=su['held']:raise ValueError('Run summary/checkpoint mismatch')
            for row in db.execute('SELECT *FROM sources ORDER BY ordinal'):
                sid=row['id'];metadata=json.loads(row['metadata']);publication=metadata['publication_time']
                if sid in seen:raise ValueError('Duplicate/cross-segment source ID')
                seen.add(sid)
                if not instant(begin)<=instant(publication)<instant(end):raise ValueError('Source outside bound date window')
                base=dict(source_id=sid,text=row['text'],topics=[],reason=None,direction=None,kind=None,strength=None)
                if row['status']=='accepted':
                    judgment=json.loads(row['judgment']);good,errors,extra=contract.partition({'results':[judgment]},[dict(source_id=str(sid),text=row['text'])],names)
                    if errors or extra or len(good)!=1 or good[0]['judgment']!=judgment:raise ValueError('Invalid accepted judgment')
                    if judgment['kind']=='excluded':excluded+=1;continue
                    item={**{k:judgment[k]for k in FIELDS},'status':'judged','classification_available_at_utc':audit['at_utc'],'validation_available_at_utc':audit['at_utc'],'technical_error':None}
                elif row['status']=='held':
                    scope=row['scope'];reason={'request_rejected':'Provider rejected this request; not retried.','uncertain_delivery':'Delivery/completion uncertain; not replayed.'}.get(scope,'Retained processing hold; not replayed.')
                    item={**base,'status':'held','classification_available_at_utc':None,'validation_available_at_utc':None,'technical_error':None,'hold_scope':scope,'held_reason':reason}
                else:raise ValueError('Unsupported unfinished source status')
                item.update(publication_time=publication,record_available_at_utc=audit['at_utc'],channel='marketfeed',segment_id=segment_id,dataset_id=dataset_id,configuration_version=configuration_version,judge_version=config['judge_version'],worldview_id=world_id,worldview_version=p['worldview_version'],worldview_sha256=p['worldview_sha256'],worldview_cutoff_exclusive_utc=cutoff,worldview_available_at_utc=p['worldview_available_at_utc'],backend=config['backend'],model=config['model'],reasoning=config['reasoning'])
                part.append(item)
        segment.update(total_sources=len(part),status_counts=dict(Counter(r['status']for r in part)),excluded_digest_count=excluded);segments.append(segment);exported+=part
        evidence.append(dict(run=str(run),protocol_sha256=sha(run/'protocol.json'),summary_sha256=sha(run/'SUMMARY.json'),audit_sha256=sha(run/'FINAL_AUDIT.json'),checkpoint_sha256=sha(run/'checkpoint.sqlite3')))
    segments.sort(key=lambda s:instant(s['publication_start_utc']))
    if not segments:raise ValueError('At least one segment required')
    for left,right in zip(segments,segments[1:]):
        if instant(left['publication_end_exclusive_utc'])>instant(right['publication_start_utc']):raise ValueError('Overlapping segment coverage')
        if instant(left['worldview_cutoff_exclusive_utc'])>=instant(right['worldview_cutoff_exclusive_utc']):raise ValueError('Ambiguous or reversed worldview cutoffs')
    exported.sort(key=lambda r:(r['publication_time'],r['source_id']));output.mkdir(parents=True)
    data=output/'messages.jsonl';data.write_text(''.join(json.dumps(row,ensure_ascii=False)+'\n'for row in exported),encoding='utf8')
    m=dict(version='light-judge-mcp-snapshot-v2',snapshot_id=dataset_id,dataset_id=dataset_id,configuration_version=configuration_version,configuration=configuration,asset=asset,instrument='GC1!'if asset=='gold'else asset,source='marketfeed',published_at_utc=now(),publication_start_utc=segments[0]['publication_start_utc'],publication_end_inclusive_utc=(instant(segments[-1]['publication_end_exclusive_utc'])-timedelta(microseconds=1)).isoformat().replace('+00:00','Z'),**configuration,output_fields=FIELDS,total_sources=len(exported),status_counts=dict(Counter(r['status']for r in exported)),strength_counts=dict(Counter(r['strength']for r in exported if r['strength']is not None)),kind_counts=dict(Counter(r['kind']for r in exported if r['kind']is not None)),excluded_digest_count=sum(s['excluded_digest_count']for s in segments),application='retrospective_dated_worldview_segments',segments=segments,messages_path=data.relative_to(project).as_posix(),messages_sha256=sha(data),new_model_calls=0)
    write(output/'manifest.json',m);write(output/'artifact_hashes.json',{name:sha(output/name)for name in ['manifest.json','messages.jsonl']});write(output/'publication_audit.json',dict(at_utc=now(),evidence=evidence,source_ids_seen=len(seen),exported=len(exported),excluded_digest_count=m['excluded_digest_count'],new_model_calls=0))
    validate_export(project,output/'manifest.json')
    return output/'manifest.json'

def add_warmup(*,asset,dataset_id,parent_dataset_id,warmup_dataset_id,project=PROJECT):
    """Copy legacy pre-cutoff judgments without relabeling their configuration."""
    from .judged_datasets_v2 import manifest,validate_entry
    project=Path(project).resolve();reg=registry(read(project/PUBLICATION),project)
    if not re.fullmatch(r'[A-Za-z0-9_-]+',dataset_id):raise ValueError('Unsafe dataset ID')
    output=project/'worldview_output'/dataset_id
    if output.exists():raise ValueError('Dataset already exists; never overwrite')
    def load(ident):
        entry=reg['datasets'][asset][ident];m=manifest(project,entry);validate_entry(reg,asset,ident,entry,m)
        path=local(project,entry['manifest_path']);data=local(project,m['messages_path']);stat=lambda p:(p.stat().st_mtime_ns,p.stat().st_size)
        _,rows=read_snapshot(str(project),entry['manifest_path'],entry['manifest_sha256'],stat(path),stat(data))
        return entry,m,rows
    parent_entry,parent,main=load(parent_dataset_id);legacy_entry,legacy,old=load(warmup_dataset_id)
    validate_export(project,local(project,parent_entry['manifest_path']))
    if parent.get('warmup_segments'):raise ValueError('Parent already includes warmup')
    begin=legacy.get('warmup_start_utc');end=legacy.get('warmup_end_exclusive_utc')
    if not begin or not end or instant(end)!=instant(parent['publication_start_utc']):raise ValueError('Legacy warmup must end at parent coverage start')
    if instant(end)!=instant(legacy['worldview_cutoff_exclusive_utc']):raise ValueError('Legacy warmup cutoff mismatch')
    warm=[deepcopy(r)for r in old if instant(begin)<=instant(r['publication_time'])<instant(end)]
    if not warm or len(warm)!=legacy['warmup_sources'] or any(r['status']!='judged'for r in warm):raise ValueError('Warmup accounting/status mismatch')
    if {r['source_id']for r in warm}&{r['source_id']for r in main}:raise ValueError('Warmup duplicates parent IDs')
    cfg=reg['configurations'][asset][legacy_entry['configuration_version']]
    segment=dict(segment_id='legacy_warmup',application='retrospective_legacy_warmup',configuration_version=legacy_entry['configuration_version'],configuration=cfg,**{k:cfg[k]for k in ['judge_version','backend','model','reasoning']},publication_start_utc=begin,publication_end_exclusive_utc=end,worldview_id=f"{asset}/{legacy['worldview_version']}_cutoff_{end[:10]}_{legacy['worldview_sha256'][:12]}",**{k:legacy[k]for k in ['worldview_version','worldview_sha256','worldview_cutoff_exclusive_utc','worldview_available_at_utc']},judgments_available_at_utc=legacy['published_at_utc'],parent_dataset_id=warmup_dataset_id,parent_manifest_sha256=legacy_entry['manifest_sha256'],total_sources=len(warm),status_counts={'judged':len(warm)},excluded_digest_count=0)
    for row in warm:
        for key in ['judge_version','backend','model','reasoning','worldview_version','worldview_sha256','worldview_cutoff_exclusive_utc','worldview_available_at_utc','configuration_version']:
            if key in row and row[key]!=segment[key]:raise ValueError('Conflicting original warmup identity: '+key)
        row.update(dataset_id=dataset_id,segment_id=segment['segment_id'],configuration_version=segment['configuration_version'],**{k:segment[k]for k in ['judge_version','backend','model','reasoning','worldview_id','worldview_version','worldview_sha256','worldview_cutoff_exclusive_utc','worldview_available_at_utc']})
    rows=[dict(r,dataset_id=dataset_id)for r in main]+warm;rows.sort(key=lambda r:(r['publication_time'],r['source_id']))
    output.mkdir(parents=True);data=output/'messages.jsonl';data.write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n'for r in rows),encoding='utf8')
    m=deepcopy(parent);m.update(snapshot_id=dataset_id,dataset_id=dataset_id,parent_snapshot_id=parent_dataset_id,published_at_utc=now(),publication_start_utc=begin,warmup_sources=len(warm),warmup_start_utc=begin,warmup_end_exclusive_utc=end,warmup_segments=[segment],total_sources=len(rows),status_counts=dict(Counter(r['status']for r in rows)),strength_counts=dict(Counter(r['strength']for r in rows if r['strength']is not None)),kind_counts=dict(Counter(r['kind']for r in rows if r['kind']is not None)),messages_path=data.relative_to(project).as_posix(),messages_sha256=sha(data),application='retrospective_dated_worldview_segments_with_legacy_warmup')
    write(output/'manifest.json',m)
    validate_export(project,output/'manifest.json')
    write(output/'artifact_hashes.json',{n:sha(output/n)for n in ['manifest.json','messages.jsonl']})
    write(output/'publication_audit.json',dict(at_utc=now(),parent_dataset_id=parent_dataset_id,parent_manifest_sha256=parent_entry['manifest_sha256'],warmup_dataset_id=warmup_dataset_id,warmup_manifest_sha256=legacy_entry['manifest_sha256'],copied_warmup=len(warm),main_rows_unchanged_except_dataset_id=len(main),new_model_calls=0))
    return output/'manifest.json'


def validate_export(project,path):
    from .judged_datasets_v2 import segments,validate_entry
    project=Path(project).resolve();path=Path(path).resolve();relative=path.relative_to(project).as_posix();m=read(path);data=local(project,m['messages_path']);stat=lambda p:(p.stat().st_mtime_ns,p.stat().st_size)
    m,rows=read_snapshot(str(project),relative,sha(path),stat(path),stat(data))
    if m.get('version')!='light-judge-mcp-snapshot-v2':raise ValueError('New registrations require v2 immutable snapshots')
    validate_entry({'configurations':{m['asset']:{m['configuration_version']:m['configuration']}}},m['asset'],m['dataset_id'],{'configuration_version':m['configuration_version']},m)
    if m.get('warmup_segments'):
        from .judged_datasets_v2 import manifest
        reg=registry(read(project/PUBLICATION),project)
        for s in m['warmup_segments']:
            original=reg.get('datasets',{}).get(m['asset'],{}).get(s['parent_dataset_id'])
            if not original or original['manifest_sha256']!=s['parent_manifest_sha256'] or original['configuration_version']!=s['configuration_version']:raise ValueError('Warmup parent publication mismatch')
            source=manifest(project,original)
            if s['configuration']!=reg['configurations'][m['asset']][original['configuration_version']]:raise ValueError('Warmup parent configuration mismatch')
            for key in ['judge_version','backend','model','reasoning','worldview_version','worldview_sha256','worldview_cutoff_exclusive_utc','worldview_available_at_utc']:
                if s[key]!=source[key]:raise ValueError('Warmup parent metadata mismatch: '+key)
    by_id={s['segment_id']:s for s in segments(m)}
    if len(by_id)!=len(segments(m)):raise ValueError('Duplicate segments')
    expected=Counter()
    for row in rows:
        s=by_id.get(row.get('segment_id'))
        if not s or row['worldview_sha256']!=s['worldview_sha256']or row['configuration_version']!=s.get('configuration_version',m['configuration_version'])or row['dataset_id']!=m['dataset_id']:raise ValueError('Row binding mismatch')
        if row['kind']=='excluded':raise ValueError('Digest exclusions must stay outside public messages')
        if type(row['source_id'])is not int or row['source_id']<=0 or not isinstance(row['text'],str)or not isinstance(row['topics'],list)or any(not isinstance(t,str)for t in row['topics']):raise ValueError('Invalid public source fields')
        for key in ['worldview_cutoff_exclusive_utc','worldview_available_at_utc','worldview_version','worldview_id']:
            if key in s and row.get(key)!=s[key]:raise ValueError('Row worldview metadata mismatch: '+key)
        for key in ['judge_version','model','backend','reasoning']:
            if row.get(key)!=s.get('configuration',m)[key]:raise ValueError('Row configuration mismatch: '+key)
        if row['status']=='held':
            if any(row[k]is not None for k in ['kind','strength','direction','reason','classification_available_at_utc'])or row['topics']:raise ValueError('Held sources must not contain inferred judgments')
        elif row['status']=='judged':
            if row['kind']not in {'driver_information','price_only','unrelated','uncertain'}or row['strength']not in {None,'high','medium','low','pending'}or row['direction']not in {'positive','negative','mixed','unclear'}or not isinstance(row['reason'],str)or not row['classification_available_at_utc']:raise ValueError('Invalid published judgment')
        else:raise ValueError('Unsupported public row status')
        if not instant(s['publication_start_utc'])<=instant(row['publication_time'])<instant(s['publication_end_exclusive_utc']):raise ValueError('Row coverage mismatch')
        expected[s['segment_id']]+=1
    for ident,s in by_id.items():
        if expected[ident]!=s['total_sources']:raise ValueError('Segment accounting mismatch')
    return m

def identity(project=PROJECT):return sha(Path(project)/PUBLICATION)

def mutate(*,asset,action,reason,expected_sha256,manifest_path=None,configuration_version=None,dataset_id=None,project=PROJECT):
    if not isinstance(reason,str)or not reason.strip():raise ValueError('Publication reason required')
    project=Path(project).resolve();path=project/PUBLICATION;lock=project/'config/judge_publication_lock';lock.mkdir(exist_ok=True)
    with run_lock(lock):
        previous=path.read_bytes()
        if digest(previous)!=expected_sha256:raise ValueError('Publication registry changed; inspect and retry with current identity')
        reg=registry(json.loads(previous),project);candidate=deepcopy(reg)
        if action=='register':
            m=validate_export(project,manifest_path)
            if m['asset']!=asset:raise ValueError('Instrument mismatch')
            ident=m['dataset_id'];config=m['configuration_version'];entry=dict(configuration_version=config,manifest_path=Path(manifest_path).resolve().relative_to(project).as_posix(),manifest_sha256=sha(manifest_path))
            old=candidate.setdefault('datasets',{}).setdefault(asset,{}).get(ident)
            if old and any(old.get(k)!=v for k,v in entry.items()):raise ValueError('Immutable dataset ID already registered with different contents')
            entry['registered_at_utc']=(old or{}).get('registered_at_utc',now())
            configured=candidate.setdefault('configurations',{}).setdefault(asset,{}).get(config)
            if configured and configured!=m['configuration']:raise ValueError('Configuration identity collision')
            candidate['datasets'][asset][ident]=entry;candidate['configurations'][asset][config]=m['configuration']
        elif action=='promote':
            entry=candidate.get('datasets',{}).get(asset,{}).get(dataset_id)
            if not entry or entry['configuration_version']!=configuration_version:raise ValueError('Registered matching configuration/dataset required')
            raw=local(project,entry['manifest_path']);m=read(raw);data=local(project,m['messages_path']);stat=lambda p:(p.stat().st_mtime_ns,p.stat().st_size)
            read_snapshot(str(project),entry['manifest_path'],entry['manifest_sha256'],stat(raw),stat(data))
            if m.get('version')=='light-judge-mcp-snapshot-v2':validate_export(project,raw)
            candidate.setdefault('default_configurations',{})[asset]=configuration_version;candidate.setdefault('configuration_datasets',{}).setdefault(asset,{})[configuration_version]=dataset_id
            # Backward-compatible hot pointer for an already running pre-v2 reader.
            candidate.setdefault('current',{})[asset]={k:entry[k]for k in ['manifest_path','manifest_sha256']}
        else:raise ValueError('Unknown publication action')
        if candidate==reg and json.loads(previous).get('version')==VERSION:return reg
        candidate['version']=VERSION;candidate['revision']=reg.get('revision',0)+1;candidate['updated_at_utc']=now()
        journal=project/'_journal/JUDGE_PUBLICATION_CHANGELOG.jsonl';journal.parent.mkdir(exist_ok=True)
        event=dict(at_utc=now(),action=action,asset=asset,reason=reason,before_sha256=digest(previous),after_sha256=digest((json.dumps(candidate,ensure_ascii=False,indent=2)+'\n').encode()),previous_default=reg.get('default_configurations',{}).get(asset),new_default=candidate.get('default_configurations',{}).get(asset),dataset_id=dataset_id or(m['dataset_id']if action=='register'else None))
        with journal.open('a',encoding='utf8')as handle:handle.write(json.dumps({**event,'phase':'intent'})+'\n');handle.flush();__import__('os').fsync(handle.fileno())
        settings.atomic_write(path,(json.dumps(candidate,ensure_ascii=False,indent=2)+'\n').encode())
        with journal.open('a',encoding='utf8')as handle:handle.write(json.dumps({**event,'phase':'committed'})+'\n')
        return candidate

def main():
    parser=argparse.ArgumentParser();sub=parser.add_subparsers(dest='action',required=True);sub.add_parser('identity')
    b=sub.add_parser('build');b.add_argument('--asset',required=True);b.add_argument('--configuration-version',required=True);b.add_argument('--dataset-id',required=True);b.add_argument('--chain-file',type=Path,required=True)
    w=sub.add_parser('add-warmup')
    for name in ['asset','dataset-id','parent-dataset-id','warmup-dataset-id']:w.add_argument('--'+name,required=True)
    for action in ['register','promote']:
        p=sub.add_parser(action);p.add_argument('--asset',required=True);p.add_argument('--reason',required=True);p.add_argument('--expected-sha256',required=True)
        if action=='register':p.add_argument('--manifest-path',type=Path,required=True)
        else:p.add_argument('--configuration-version',required=True);p.add_argument('--dataset-id',required=True)
    args=vars(parser.parse_args());action=args.pop('action')
    if action=='identity':result={'sha256':identity()}
    elif action=='build':result={'manifest':str(build(runs=[p['run']for p in read(args.pop('chain_file'))['periods']],**args))}
    elif action=='add-warmup':result={'manifest':str(add_warmup(**args))}
    else:result=mutate(action=action,expected_sha256=args.pop('expected_sha256'),**args)
    print(json.dumps(result,indent=2))

if __name__=='__main__':main()
