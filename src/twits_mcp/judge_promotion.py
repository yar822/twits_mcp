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

def load_processed_pool(run, protocol):
    from worldview_judge.job import frozen_protocol
    from worldview_judge.sonnet_backup_v1 import audited, eligible, identity as judge_identity

    folder = run / 'processed_pool'
    pool = read(folder / 'SUMMARY.json')
    backup = run / 'sonnet_backup'
    alternate = frozen_protocol(backup) if backup.exists() else None
    if (pool['status'] != 'completed' or pool['accepted'] != protocol['total_sources']
            or pool['pending'] or pool['primary_protocol_sha256'] != sha(run / 'protocol.json')
            or pool['backup_protocol_sha256'] != (sha(backup / 'protocol.json') if alternate else None)
            or (alternate and (alternate['backup_parent_sha256'] != pool['primary_protocol_sha256']
                or judge_identity(alternate) != judge_identity(protocol)))):
        raise ValueError('Complete bound primary and backup pool required')
    for name in ('judgments.jsonl', 'judgment_provenance.jsonl'):
        if sha(folder / name) != pool['files'][name]:
            raise ValueError('Processed pool hash mismatch: ' + name)
    _, _, originals = audited(run, protocol)
    backup_rows = audited(backup, alternate)[2] if alternate else []
    expected = {row['id']: row for row in originals if eligible(row)}
    if set(expected) != {row['id'] for row in backup_rows} or any(
        row['status'] != 'accepted' or row['text'] != expected[row['id']]['text'] for row in backup_rows
    ):
        raise ValueError('Backup did not complete the eligible original sources')
    origin_rows = {
        'primary': [row for row in originals if row['status'] == 'accepted'],
        'sonnet_backup': backup_rows,
    }
    bindings = {origin: {key: p['effective_settings'][key] for key in ('backend', 'model', 'reasoning')}
                for origin, p in [('primary', protocol), ('sonnet_backup', alternate or protocol['sonnet_backup'])]}
    if bindings['sonnet_backup'] != {key: protocol['sonnet_backup']['effective_settings'][key]
                                    for key in ('backend', 'model', 'reasoning')}:
        raise ValueError('Backup model differs from the frozen plan')
    inventory = {row['id']: (origin, json.loads(row['judgment'])) for origin, rows in origin_rows.items()
                 for row in rows}
    judgments = [json.loads(line) for line in (folder / 'judgments.jsonl').read_bytes().splitlines()]
    provenance = [json.loads(line) for line in (folder / 'judgment_provenance.jsonl').read_bytes().splitlines()]
    if len(judgments) != len(provenance) or len(inventory) != len(judgments) or {
        row['source_id'] for row in judgments
    } != inventory.keys():
        raise ValueError('Processed pool inventory differs from audited checkpoints')
    primary_available = read(run / 'FINAL_AUDIT.json')['at_utc']
    availability = {'primary': primary_available,
                    'sonnet_backup': read(backup / 'FINAL_AUDIT.json')['at_utc'] if alternate else primary_available}
    result = {}
    for judgment, record in zip(judgments, provenance):
        sid = judgment['source_id']
        origin, expected_judgment = inventory[sid]
        if (judgment != expected_judgment or record['source_id'] != sid or record['origin'] != origin
                or any(record.get(key) != value for key, value in bindings[origin].items())):
            raise ValueError('Processed pool row differs from its checkpoint or model binding')
        result[sid] = (judgment, bindings[origin], availability[origin])
    evidence = dict(summary_sha256=sha(folder / 'SUMMARY.json'), files=pool['files'])
    if alternate:
        evidence.update(backup_protocol_sha256=sha(backup / 'protocol.json'),
                        backup_audit_sha256=sha(backup / 'FINAL_AUDIT.json'),
                        backup_checkpoint_sha256=sha(backup / 'checkpoint.sqlite3'))
    return result, bindings, availability['sonnet_backup'], evidence


def build(*,asset,configuration_version,dataset_id,runs,project=PROJECT,reconcile_partial=False,processed_pool=False,warmup_anchor_dataset_id=None,include_authorized_lookahead=False):
    from worldview_judge.job import frozen_protocol
    from importlib import import_module
    project=Path(project).resolve()
    if processed_pool and reconcile_partial:
        raise ValueError('Select one recovery export mode')
    if not re.fullmatch(r'[A-Za-z0-9_-]+',dataset_id):raise ValueError('Unsafe dataset ID')
    output=project/'worldview_output'/dataset_id
    if output.exists():raise ValueError('Dataset already exists; verify/register it, never overwrite')
    if include_authorized_lookahead and (not processed_pool or not warmup_anchor_dataset_id):
        raise ValueError('Authorized look-ahead export requires audited pools and a published worldview anchor')
    exported=[];segments=[];warmup=None;seen=set();configuration=None;evidence=[]
    authorized_windows=[]
    export_at=now()
    for raw in runs:
        run=Path(raw).resolve();p=frozen_protocol(run);su=read(run/'SUMMARY.json');audit=read(run/'FINAL_AUDIT.json')
        if p['asset']!=asset or su['status']!='completed'or audit['status']!='passed'or not audit['checks']or not all(audit['checks'].values()):raise ValueError('Completed same-asset audited run required')
        unfinished = ('technical', 'untouched') if processed_pool else ('technical', 'untouched', 'exhausted')
        if any(su.get(k,0)for k in unfinished):raise ValueError('Unresolved technical work cannot be published')
        resolved=read(run/'settings/resolved_settings.json');world_role=resolved['asset_settings']['unattended_bindings']['worldview'];worldview=read(run/resolved['resources'][world_role]['run_path'])
        construction=worldview.get('prompt_version')
        if not construction:raise ValueError('Explicit construction prompt_version required')
        config=dict(judge_version=p['workflow_version'],worldview_construction_version=construction,backend=p['effective_settings']['backend'],model=p['effective_settings']['model'],reasoning=p['effective_settings']['reasoning'],output_contract=p['validator_version'])
        pooled, pool_evidence = {}, None
        if processed_pool:
            pooled, bindings, backup_available, pool_evidence = load_processed_pool(run, p)
            config.update(backend='mixed', model='GLM-5.3 + Sonnet 5.5', model_bindings=bindings)
        if configuration is not None and config!=configuration:raise ValueError('Mixed judging configurations')
        configuration=config;cutoff=p['cutoff_exclusive_utc'];begin=p['start_utc'];end=p['end_exclusive_utc']
        retrospective = instant(begin) < instant(cutoff)
        if retrospective:
            from worldview_judge.unattended_v24 import validate_retrospective_authorization

            if not include_authorized_lookahead and (warmup is not None or not warmup_anchor_dataset_id or instant(end) != instant(cutoff)):
                raise ValueError('Future-cutoff worldview requires one explicitly authorized warmup ending at cutoff')
            validate_retrospective_authorization(p.get('retrospective_authorization'), asset,
                                                 begin, end, p['worldview_sha256'], cutoff)
            if not include_authorized_lookahead and instant(end) - instant(begin) != timedelta(days=7):
                raise ValueError('Authorized warmup must cover seven days')

        segment_id='cutoff_'+cutoff[:10].replace('-','');world_id=f"{asset}/{p['worldview_version']}_cutoff_{cutoff[:10]}_{p['worldview_sha256'][:12]}"
        segment=dict(segment_id=segment_id,publication_start_utc=begin,publication_end_exclusive_utc=end,worldview_id=world_id,worldview_version=p['worldview_version'],worldview_sha256=p['worldview_sha256'],worldview_cutoff_exclusive_utc=cutoff,worldview_available_at_utc=p['worldview_available_at_utc'],judgments_available_at_utc=audit['at_utc'])
        if retrospective:
            reg = registry(read(project/PUBLICATION), project)
            anchor = reg['datasets'][asset][warmup_anchor_dataset_id]
            anchor_path = local(project, anchor['manifest_path'])
            anchor_manifest = read(anchor_path)
            if (sha(anchor_path) != anchor['manifest_sha256']
                    or (not include_authorized_lookahead and (
                        anchor['configuration_version'] != configuration_version
                        or anchor_manifest['configuration'] != config))
                    or not any(v['worldview_sha256'] == p['worldview_sha256']
                               and v['worldview_cutoff_exclusive_utc'] == cutoff
                               for v in anchor_manifest['segments'])):
                raise ValueError('Warmup anchor must publish the exact worldview and judge configuration')
            # Existing MCP readers recognize this wire marker for explicitly
            # pre-cutoff coverage. The source mode and exact run are sealed below.
            segment_id = 'authorized_lookahead_warmup'
            segment.update(segment_id=segment_id, application='retrospective_legacy_warmup',
                           configuration_version=configuration_version, configuration=config,
                           **{k:config[k] for k in ('judge_version', 'backend', 'model', 'reasoning')},
                           parent_dataset_id=warmup_anchor_dataset_id,
                           parent_manifest_sha256=anchor['manifest_sha256'],
                           warmup_source_mode='new_judgments_user_authorized_lookahead',
                           warmup_run=run.relative_to(project).as_posix(),
                           warmup_protocol_sha256=sha(run/'protocol.json'),
                           retrospective_authorization=p['retrospective_authorization'])
        if processed_pool:
            segment['judgments_available_at_utc'] = max(audit['at_utc'], backup_available, key=instant)
        names={t['name']for t in read(run/p['reference'])['topics']};contract=import_module(p['validator_module']);part=[];excluded=0
        recovered = {}
        recovery = None
        if reconcile_partial:
            from tempfile import TemporaryDirectory
            from worldview_judge.reconcile_partial_v1 import reconcile

            with TemporaryDirectory(prefix='judge-publication-reconcile-') as folder:
                recovery = reconcile(run, folder)
                recovered = {row['source_id']: row for row in (
                    json.loads(line) for line in (Path(folder)/'recovered.jsonl').read_bytes().splitlines()
                )}
            if len(recovered) != recovery['recovered'] or recovery['eligible_corrective_ids']:
                raise ValueError('Reconciliation accounting or correction eligibility mismatch')
        with sqlite3.connect((run/'checkpoint.sqlite3').as_uri()+'?mode=ro',uri=True)as db:
            db.row_factory=sqlite3.Row;counts=dict(db.execute('SELECT status,COUNT(*)FROM sources GROUP BY status'))
            if sum(counts.values())!=p['total_sources']or counts.get('accepted',0)!=su['accepted']or counts.get('held',0)!=su['held']:raise ValueError('Run summary/checkpoint mismatch')
            for row in db.execute('SELECT *FROM sources ORDER BY ordinal'):
                sid=row['id'];metadata=json.loads(row['metadata']);publication=metadata['publication_time']
                if sid in seen:raise ValueError('Duplicate/cross-segment source ID')
                seen.add(sid)
                if not instant(begin)<=instant(publication)<instant(end):raise ValueError('Source outside bound date window')
                base=dict(source_id=sid,text=row['text'],topics=[],reason=None,direction=None,kind=None,strength=None)
                row_binding = {key: config[key] for key in ('backend', 'model', 'reasoning')}
                if processed_pool:
                    judgment, row_binding, available = pooled.pop(sid)
                    good,errors,extra=contract.partition({'results':[judgment]},[dict(source_id=str(sid),text=row['text'])],names)
                    if errors or extra or len(good)!=1 or good[0]['judgment']!=judgment:raise ValueError('Invalid pooled judgment')
                    if judgment['kind']=='excluded':excluded+=1;continue
                    item={**{k:judgment[k]for k in FIELDS},'status':'judged','classification_available_at_utc':available,'validation_available_at_utc':available,'technical_error':None}
                elif row['status']=='accepted' or sid in recovered:
                    recovered_judgment = recovered.pop(sid, None)
                    if recovered_judgment is not None and row['status']!='held':
                        raise ValueError('Recovered judgment does not belong to a held source')
                    judgment=recovered_judgment if recovered_judgment is not None else json.loads(row['judgment'])
                    available=export_at if recovered_judgment is not None else audit['at_utc']
                    good,errors,extra=contract.partition({'results':[judgment]},[dict(source_id=str(sid),text=row['text'])],names)
                    if errors or extra or len(good)!=1 or good[0]['judgment']!=judgment:raise ValueError('Invalid accepted judgment')
                    if judgment['kind']=='excluded':excluded+=1;continue
                    item={**{k:judgment[k]for k in FIELDS},'status':'judged','classification_available_at_utc':available,'validation_available_at_utc':available,'technical_error':None}
                elif row['status']=='held':
                    scope=row['scope'];reason={'request_rejected':'Provider rejected this request; not retried.','uncertain_delivery':'Delivery/completion uncertain; not replayed.'}.get(scope,'Retained processing hold; not replayed.')
                    item={**base,'status':'held','classification_available_at_utc':None,'validation_available_at_utc':None,'technical_error':None,'hold_scope':scope,'held_reason':reason}
                else:raise ValueError('Unsupported unfinished source status')
                item.update(publication_time=publication,record_available_at_utc=item['classification_available_at_utc'] or audit['at_utc'],channel='marketfeed',segment_id=segment_id,dataset_id=dataset_id,configuration_version=configuration_version,judge_version=config['judge_version'],worldview_id=world_id,worldview_version=p['worldview_version'],worldview_sha256=p['worldview_sha256'],worldview_cutoff_exclusive_utc=cutoff,worldview_available_at_utc=p['worldview_available_at_utc'],**row_binding)
                part.append(item)
        if pooled:
            raise ValueError('Processed pool included sources outside the checkpoint')
        if recovered:
            raise ValueError('Reconciliation included sources outside the checkpoint')
        segment.update(total_sources=len(part),status_counts=dict(Counter(r['status']for r in part)),excluded_digest_count=excluded)
        if retrospective and include_authorized_lookahead:
            authorized_windows.append(segment)
        elif retrospective:
            warmup = segment
        else:
            segments.append(segment)
        exported += part
        evidence.append(dict(run=str(run),protocol_sha256=sha(run/'protocol.json'),summary_sha256=sha(run/'SUMMARY.json'),audit_sha256=sha(run/'FINAL_AUDIT.json'),checkpoint_sha256=sha(run/'checkpoint.sqlite3')))
        if pool_evidence is not None:
            evidence[-1]['processed_pool'] = pool_evidence
        if recovery is not None:
            evidence[-1]['partial_reconciliation'] = recovery
    segments.sort(key=lambda s:instant(s['publication_start_utc']))
    if not segments:raise ValueError('At least one segment required')
    merged = [segments[0]]
    for right in segments[1:]:
        left = merged[-1]
        left_end = instant(left['publication_end_exclusive_utc'])
        right_start = instant(right['publication_start_utc'])
        if left_end > right_start:
            raise ValueError('Overlapping segment coverage')
        if instant(left['worldview_cutoff_exclusive_utc']) == instant(right['worldview_cutoff_exclusive_utc']):
            identity_fields = ('segment_id', 'worldview_id', 'worldview_version',
                               'worldview_sha256', 'worldview_available_at_utc')
            if left_end != right_start or any(left[k] != right[k] for k in identity_fields):
                raise ValueError('Same-cutoff segments require contiguous identical worldview bindings')
            left['publication_end_exclusive_utc'] = right['publication_end_exclusive_utc']
            left['judgments_available_at_utc'] = max(left['judgments_available_at_utc'],
                                                     right['judgments_available_at_utc'], key=instant)
            for key in ('total_sources', 'excluded_digest_count'):
                left[key] += right[key]
            left['status_counts'] = dict(Counter(left['status_counts']) + Counter(right['status_counts']))
        elif instant(left['worldview_cutoff_exclusive_utc']) > instant(right['worldview_cutoff_exclusive_utc']):
            raise ValueError('Reversed worldview cutoffs')
        else:
            merged.append(right)
    segments = merged
    if authorized_windows:
        authorized_windows.sort(key=lambda window: instant(window['publication_start_utc']))
        warmup = dict(authorized_windows[0])
        for key in ('warmup_run', 'warmup_protocol_sha256', 'retrospective_authorization'):
            del warmup[key]
        warmup.update(
            warmup_source_mode='exact_authorized_lookahead_windows',
            publication_end_exclusive_utc=authorized_windows[-1]['publication_end_exclusive_utc'],
            judgments_available_at_utc=max((window['judgments_available_at_utc'] for window in authorized_windows), key=instant),
            total_sources=sum(window['total_sources'] for window in authorized_windows),
            excluded_digest_count=sum(window['excluded_digest_count'] for window in authorized_windows),
            status_counts={'judged': sum(window['total_sources'] for window in authorized_windows)},
            authorized_windows=[{key: window[key] for key in (
                'warmup_run', 'warmup_protocol_sha256', 'publication_start_utc',
                'publication_end_exclusive_utc', 'retrospective_authorization'
            )} for window in authorized_windows],
        )
    if warmup and warmup['worldview_sha256'] != segments[0]['worldview_sha256']:
        raise ValueError('Authorized warmup must use the first main segment worldview')
    exported.sort(key=lambda r:(r['publication_time'],r['source_id']));output.mkdir(parents=True)
    data=output/'messages.jsonl';data.write_text(''.join(json.dumps(row,ensure_ascii=False)+'\n'for row in exported),encoding='utf8')
    m=dict(version='light-judge-mcp-snapshot-v2',snapshot_id=dataset_id,dataset_id=dataset_id,configuration_version=configuration_version,configuration=configuration,asset=asset,instrument='GC1!'if asset=='gold'else asset,source='marketfeed',published_at_utc=now(),publication_start_utc=segments[0]['publication_start_utc'],publication_end_inclusive_utc=(instant(segments[-1]['publication_end_exclusive_utc'])-timedelta(microseconds=1)).isoformat().replace('+00:00','Z'),**configuration,output_fields=FIELDS,total_sources=len(exported),status_counts=dict(Counter(r['status']for r in exported)),strength_counts=dict(Counter(r['strength']for r in exported if r['strength']is not None)),kind_counts=dict(Counter(r['kind']for r in exported if r['kind']is not None)),excluded_digest_count=sum(s['excluded_digest_count']for s in segments),application='retrospective_dated_worldview_segments',segments=segments,messages_path=data.relative_to(project).as_posix(),messages_sha256=sha(data),new_model_calls=0)
    if warmup:
        m.update(warmup_segments=[warmup], warmup_sources=warmup['total_sources'],
                 warmup_start_utc=warmup['publication_start_utc'],
                 warmup_end_exclusive_utc=warmup['publication_end_exclusive_utc'],
                 publication_start_utc=warmup['publication_start_utc'],
                 excluded_digest_count=m['excluded_digest_count']+warmup['excluded_digest_count'],
                 application='retrospective_dated_worldview_segments_with_authorized_lookahead_warmup')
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


def supplemental_rows(project, parent, manifest):
    """Reconstruct supplemental judgments from sealed, completed runs."""
    from importlib import import_module
    from worldview_judge.job import frozen_protocol
    from worldview_judge.unattended_v24 import validate_retrospective_authorization
    from .judged_datasets_v2 import segments

    added = {}
    excluded = Counter()
    availability = {}
    seen = {}
    parent_segments = {segment['segment_id']: segment for segment in segments(parent)}
    window = manifest.get('replacement_window')
    if window and len(manifest['supplemental_runs']) != 1:
        raise ValueError('A window replacement requires exactly one completed run')
    for evidence in manifest['supplemental_runs']:
        run = local(project, evidence['run'])
        protocol = frozen_protocol(run)
        audit = read(run / 'FINAL_AUDIT.json')
        if (any(sha(run / name) != expected for name, expected in evidence['hashes'].items())
                or protocol['asset'] != parent['asset']
                or protocol['validator_version'] != parent['configuration']['output_contract']
                or audit['status'] != 'passed' or not audit['checks'] or not all(audit['checks'].values())):
            raise ValueError('Supplemental run audit or contract mismatch')
        segment = parent_segments[evidence['segment_id']]
        segment_id = segment['segment_id']
        begin = instant(window['start_utc'] if window else segment['publication_start_utc'])
        end = instant(window['end_exclusive_utc'] if window else segment['publication_end_exclusive_utc'])
        if not instant(segment['publication_start_utc']) <= begin < end <= instant(segment['publication_end_exclusive_utc']):
            raise ValueError('Replacement window must stay inside one published segment')
        if (instant(protocol['start_utc']), instant(protocol['end_exclusive_utc'])) != (begin, end):
            raise ValueError('Supplemental run must match the explicit publication window')
        for run_key, segment_key in (
            ('cutoff_exclusive_utc', 'worldview_cutoff_exclusive_utc'),
            ('worldview_available_at_utc', 'worldview_available_at_utc'),
        ):
            if instant(protocol[run_key]) != instant(segment[segment_key]):
                raise ValueError('Supplemental run must match the segment date binding')
        if any(protocol[key] != segment[key] for key in ('worldview_sha256', 'worldview_version')):
            raise ValueError('Supplemental run worldview differs from parent')
        validate_retrospective_authorization(
            protocol.get('retrospective_authorization'), parent['asset'],
            protocol['start_utc'], protocol['end_exclusive_utc'],
            protocol['worldview_sha256'], protocol['cutoff_exclusive_utc'])
        pool, _, _, _ = load_processed_pool(run, protocol)
        contract = import_module(protocol['validator_module'])
        names = {topic['name'] for topic in read(run / protocol['reference'])['topics']}
        with sqlite3.connect((run / 'checkpoint.sqlite3').as_uri() + '?mode=ro', uri=True) as db:
            for sid, text, metadata in db.execute('SELECT id,text,metadata FROM sources'):
                if sid in seen:
                    raise ValueError('Duplicate supplemental source')
                publication = json.loads(metadata)['publication_time']
                if not begin <= instant(publication) < end:
                    raise ValueError('Supplemental source outside its frozen window')
                seen[sid] = (text, instant(publication))
                judgment, binding, available = pool.pop(sid)
                valid, errors, extra = contract.partition(
                    {'results': [judgment]}, [{'source_id': str(sid), 'text': text}], names)
                if errors or extra or len(valid) != 1 or valid[0]['judgment'] != judgment:
                    raise ValueError('Invalid supplemental judgment')
                if judgment['kind'] == 'excluded':
                    excluded[segment_id] += 1
                    continue
                added[sid] = dict(judgment, **binding, status='judged', channel=parent['source'],
                    dataset_id=manifest['dataset_id'], segment_id=segment_id,
                    configuration_version=segment.get('configuration_version', parent['configuration_version']),
                    judge_version=protocol['workflow_version'], publication_time=publication,
                    classification_available_at_utc=available, validation_available_at_utc=available,
                    record_available_at_utc=available, technical_error=None,
                    **{key: segment[key] for key in ('worldview_id', 'worldview_version', 'worldview_sha256',
                        'worldview_cutoff_exclusive_utc', 'worldview_available_at_utc')})
                availability[segment_id] = max(
                    available, availability.get(segment_id, segment['judgments_available_at_utc']), key=instant)
        if pool:
            raise ValueError('Supplemental pool contains unexpected sources')
    return added, excluded, availability, seen


def replace_window_rows(parent_rows, seen, window):
    begin, end = (instant(window[key]) for key in ('start_utc', 'end_exclusive_utc'))
    inside, outside = {}, []
    for row in parent_rows:
        sid = row['source_id']
        timestamp = instant(row['publication_time'])
        if begin <= timestamp < end:
            if sid not in seen:
                raise ValueError(f'Window run is missing published source {sid}')
            if seen[sid] != (row['text'], timestamp):
                raise ValueError(f'Window source identity changed: {sid}')
            inside[sid] = row
        else:
            if sid in seen:
                raise ValueError(f'Window source {sid} overlaps an out-of-window publication')
            outside.append(row)
    return inside, outside


def supplemental_export(project, manifest):
    from .judged_datasets_v2 import segments

    reg = registry(read(project / PUBLICATION), project)
    entry = reg['datasets'][manifest['asset']][manifest['parent_snapshot_id']]
    parent_path = local(project, entry['manifest_path'])
    if sha(parent_path) != entry['manifest_sha256'] or sha(parent_path) != manifest['supplemental_parent_sha256']:
        raise ValueError('Supplemental parent manifest hash mismatch')
    parent = validate_export(project, parent_path)
    parent_rows = [json.loads(line) for line in local(project, parent['messages_path']).read_bytes().splitlines()]
    added, excluded, availability, seen = supplemental_rows(project, parent, manifest)
    window = manifest.get('replacement_window')
    replaced = {}
    if window:
        replaced, parent_rows = replace_window_rows(parent_rows, seen, window)
        # Count newly excluded public rows. Earlier exclusions stay in the parent
        # audit, even when a repeated run reports the same excluded source.
        excluded = Counter(row['segment_id'] for sid, row in replaced.items() if sid not in added)
    elif seen.keys() & {row['source_id'] for row in parent_rows}:
        raise ValueError('Supplemental sources overlap the published parent')
    rows = [dict(row, dataset_id=manifest['dataset_id']) for row in parent_rows] + list(added.values())
    rows.sort(key=lambda row: (instant(row['publication_time']), row['source_id']))
    expected = deepcopy(parent)
    expected.pop('replacement_window', None)
    expected.pop('replacement_counts', None)
    for key in ('dataset_id', 'snapshot_id', 'parent_snapshot_id', 'published_at_utc',
                'messages_path', 'messages_sha256', 'supplemental_parent_sha256', 'supplemental_runs'):
        expected[key] = manifest[key]
    expected.update(application='retrospective_dated_worldview_segments_with_supplemental_judgments',
        total_sources=len(rows), status_counts=dict(Counter(row['status'] for row in rows)),
        strength_counts=dict(Counter(row['strength'] for row in rows if row['strength'] is not None)),
        kind_counts=dict(Counter(row['kind'] for row in rows if row['kind'] is not None)),
        excluded_digest_count=parent['excluded_digest_count'] + sum(excluded.values()))
    if window:
        expected.update(application='retrospective_dated_worldview_segments_with_replaced_window',
            replacement_window=window, replacement_counts=dict(
                replaced=len(replaced.keys() & added.keys()), new=len(added.keys() - replaced.keys()),
                previously_public_excluded=len(replaced.keys() - added.keys()),
                run_excluded=len(seen.keys() - added.keys())))
    added_counts = Counter(row['segment_id'] for row in added.values())
    removed_counts = Counter(row['segment_id'] for row in replaced.values())
    for segment in segments(expected):
        sid = segment['segment_id']
        segment['total_sources'] += added_counts[sid] - removed_counts[sid]
        counts = Counter(segment['status_counts'])
        counts.subtract(row['status'] for row in replaced.values() if row['segment_id'] == sid)
        if added_counts[sid]:
            counts['judged'] += added_counts[sid]
        segment['status_counts'] = dict(+counts)
        segment['excluded_digest_count'] += excluded[sid]
        segment['judgments_available_at_utc'] = availability.get(sid, segment['judgments_available_at_utc'])
    if expected.get('warmup_segments'):
        expected['warmup_sources'] = expected['warmup_segments'][0]['total_sources']
    return expected, rows


def append_supplement(*, asset, dataset_id, parent_dataset_id, runs, project=PROJECT,
                      replacement_window=None):
    if not re.fullmatch(r'[A-Za-z0-9_-]+', dataset_id) or not runs:
        raise ValueError('Safe dataset ID and explicit runs required')
    project = Path(project).resolve()
    output = project / 'worldview_output' / dataset_id
    if output.exists():
        raise ValueError('Dataset already exists; verify/register it, never overwrite')
    data = output / 'messages.jsonl'
    parent = registry(read(project / PUBLICATION), project)['datasets'][asset][parent_dataset_id]
    evidence = []
    for segment_id, supplied in runs.items():
        run = Path(supplied).resolve()
        evidence.append(dict(segment_id=segment_id, run=run.relative_to(project).as_posix(),
            hashes={name: sha(run / name) for name in ('protocol.json', 'FINAL_AUDIT.json',
                'checkpoint.sqlite3', 'processed_pool/SUMMARY.json')}))
    manifest = dict(asset=asset, dataset_id=dataset_id, snapshot_id=dataset_id,
        parent_snapshot_id=parent_dataset_id, published_at_utc=now(),
        messages_path=data.relative_to(project).as_posix(), messages_sha256=None,
        supplemental_parent_sha256=parent['manifest_sha256'], supplemental_runs=evidence)
    if replacement_window is not None:
        manifest['replacement_window'] = replacement_window
    manifest, rows = supplemental_export(project, manifest)
    raw = ''.join(json.dumps(row, ensure_ascii=False) + '\n' for row in rows).encode()
    manifest['messages_sha256'] = digest(raw)
    output.mkdir(parents=True)
    data.write_bytes(raw)
    path = output / 'manifest.json'
    write(path, manifest)
    return path


def replace_window(*, asset, dataset_id, parent_dataset_id, segment_id, run, start_utc,
                   end_exclusive_utc, project=PROJECT):
    return append_supplement(asset=asset, dataset_id=dataset_id, parent_dataset_id=parent_dataset_id,
        runs={segment_id: run}, project=project,
        replacement_window=dict(start_utc=start_utc, end_exclusive_utc=end_exclusive_utc))


def validate_export(project,path):
    from .judged_datasets_v2 import segments,validate_entry
    project=Path(project).resolve();path=Path(path).resolve();relative=path.relative_to(project).as_posix();m=read(path);data=local(project,m['messages_path']);stat=lambda p:(p.stat().st_mtime_ns,p.stat().st_size)
    m,rows=read_snapshot(str(project),relative,sha(path),stat(path),stat(data))
    if m.get('version')!='light-judge-mcp-snapshot-v2':raise ValueError('New registrations require v2 immutable snapshots')
    validate_entry({'configurations':{m['asset']:{m['configuration_version']:m['configuration']}}},m['asset'],m['dataset_id'],{'configuration_version':m['configuration_version']},m)
    if 'btc_publication' in m:
        from .judge_promotion_btc_v1 import validate_source_export
        validate_source_export(project, m, rows)
    if 'mx_publication' in m:
        from .judge_promotion_mx_v1 import validate_source_export
        validate_source_export(project, m, rows)
    if 'mx_series_publication' in m:
        from .judge_promotion_mx_series_v1 import validate_source_export
        validate_source_export(project, m, rows)
    if 'oil_publication' in m:
        from .judge_promotion_oil_v1 import validate_source_export
        validate_source_export(project, m, rows)
    if 'si_publication' in m:
        from .judge_promotion_si_v1 import validate_source_export
        validate_source_export(project, m, rows)
    if 'nq_publication' in m:
        from .judge_promotion_nq_v1 import validate_source_export
        validate_source_export(project, m, rows)
    if 'nq_high_upgrade_publication' in m:
        from .judge_promotion_nq_upgrades_v1 import validate_source_export
        validate_source_export(project, m, rows)
    if 'supplemental_runs' in m:
        expected, expected_rows = supplemental_export(project, m)
        if m != expected or rows != expected_rows:
            raise ValueError('Supplemental publication differs from its audited inputs')
        return m
    if m.get('warmup_segments'):
        from .judged_datasets_v2 import manifest
        reg=registry(read(project/PUBLICATION),project)
        for s in m['warmup_segments']:
            original=reg.get('datasets',{}).get(m['asset'],{}).get(s['parent_dataset_id'])
            if s.get('warmup_source_mode') == 'exact_authorized_lookahead_windows':
                if not original or original['manifest_sha256'] != s['parent_manifest_sha256']:
                    raise ValueError('Warmup worldview anchor publication mismatch')
                validate_authorized_windows(project, m, s, manifest(project, original))
                continue
            if not original or original['manifest_sha256']!=s['parent_manifest_sha256'] or original['configuration_version']!=s['configuration_version']:raise ValueError('Warmup parent publication mismatch')
            source=manifest(project,original)
            if s['configuration']!=reg['configurations'][m['asset']][original['configuration_version']]:raise ValueError('Warmup parent configuration mismatch')
            world_source = source
            if s.get('warmup_source_mode') == 'btc_exact_scope_retrospective':
                if 'btc_publication' not in m:
                    raise ValueError('BTC warmup requires audited BTC publication provenance')
                world_source = next((v for v in source['segments'] if v['worldview_sha256'] == s['worldview_sha256']), {})
            if s.get('warmup_source_mode') == 'mx_exact_scope_retrospective':
                if 'mx_publication' not in m:
                    raise ValueError('MX warmup requires audited MX publication provenance')
                world_source = next((v for v in source['segments'] if v['worldview_sha256'] == s['worldview_sha256']), {})
            if s.get('warmup_source_mode') == 'new_judgments_user_authorized_lookahead':
                from worldview_judge.job import frozen_protocol
                from worldview_judge.unattended_v24 import validate_retrospective_authorization

                run = local(project, s['warmup_run'])
                p = frozen_protocol(run)
                if (sha(run/'protocol.json') != s['warmup_protocol_sha256']
                        or p['retrospective_authorization'] != s['retrospective_authorization']
                        or p['workflow_version'] != s['judge_version']
                        or p['worldview_sha256'] != s['worldview_sha256']):
                    raise ValueError('Warmup does not match the sealed authorized run')
                validate_retrospective_authorization(p['retrospective_authorization'], m['asset'],
                    s['publication_start_utc'], s['publication_end_exclusive_utc'], s['worldview_sha256'],
                    s['worldview_cutoff_exclusive_utc'])
                world_source = next((v for v in source['segments'] if v['worldview_sha256'] == s['worldview_sha256']), {})
            for key in ('judge_version','backend','model','reasoning'):
                if s[key]!=source[key]:raise ValueError('Warmup parent metadata mismatch: '+key)
            for key in ('worldview_version','worldview_sha256','worldview_cutoff_exclusive_utc','worldview_available_at_utc'):
                if s[key]!=world_source.get(key):raise ValueError('Warmup parent metadata mismatch: '+key)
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
        config = s.get('configuration', m)
        if (row.get('judge_version') != config['judge_version']
                and not (any(key in m for key in ('mx_publication', 'mx_series_publication',
                                                  'nq_high_upgrade_publication')) and row.get('judge_version') in
                         config.get('inherited_judge_versions', []))):
            raise ValueError('Row configuration mismatch: judge_version')
        binding = {key: row.get(key) for key in ('model', 'backend', 'reasoning')}
        if binding not in list(config.get('model_bindings', {'default': {
            key: config[key] for key in binding
        }}).values()):
            raise ValueError('Row model binding mismatch')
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


def validate_authorized_windows(project, manifest, segment, anchor):
    from worldview_judge.job import frozen_protocol
    from worldview_judge.unattended_v24 import validate_retrospective_authorization

    world_fields = ('worldview_version', 'worldview_sha256', 'worldview_cutoff_exclusive_utc',
                    'worldview_available_at_utc')
    world = tuple(segment[key] for key in world_fields)
    first_main = min(manifest['segments'], key=lambda part: instant(part['publication_start_utc']))
    if (segment['configuration_version'] != manifest['configuration_version']
            or segment['configuration'] != manifest['configuration']
            or world != tuple(first_main[key] for key in world_fields)
            or not any(world == tuple(part.get(key) for key in world_fields) for part in anchor['segments'])):
        raise ValueError('Authorized windows must match the main configuration and published worldview')
    position = instant(segment['publication_start_utc'])
    cutoff = segment['worldview_cutoff_exclusive_utc']
    for window in segment['authorized_windows']:
        begin, end = (window[key] for key in ('publication_start_utc', 'publication_end_exclusive_utc'))
        if instant(begin) != position or not position < instant(end) <= instant(cutoff):
            raise ValueError('Authorized windows must be contiguous and end at the worldview cutoff')
        run = local(project, window['warmup_run'])
        protocol = frozen_protocol(run)
        if (sha(run/'protocol.json') != window['warmup_protocol_sha256']
                or protocol['retrospective_authorization'] != window['retrospective_authorization']
                or protocol['workflow_version'] != manifest['judge_version']
                or protocol['worldview_sha256'] != segment['worldview_sha256']
                or instant(protocol['start_utc']) != instant(begin)
                or instant(protocol['end_exclusive_utc']) != instant(end)):
            raise ValueError('Warmup does not match the sealed authorized run')
        validate_retrospective_authorization(window['retrospective_authorization'], manifest['asset'],
                                            begin, end, segment['worldview_sha256'], cutoff)
        position = instant(end)
    if position != instant(cutoff):
        raise ValueError('Authorized windows must cover the entire published warmup')

def apply_reprint_review(*, asset, parent_dataset_id, dataset_id, review_file, model_run=None, project=PROJECT):
    """Export reviewed High corrections while preserving the original publication."""
    project = Path(project).resolve()
    review_file = Path(review_file).resolve()
    review_path = review_file.relative_to(project).as_posix()
    review_bytes = review_file.read_bytes()
    review = json.loads(review_bytes)
    reg = registry(read(project / PUBLICATION), project)
    entry = reg['datasets'][asset][parent_dataset_id]
    parent_path = local(project, entry['manifest_path'])
    if (review['parent_dataset'] != parent_dataset_id
            or review['parent_manifest_sha256'] != entry['manifest_sha256']
            or sha(parent_path) != entry['manifest_sha256']):
        raise ValueError('Review must pin the exact registered parent')
    parent = validate_export(project, parent_path)
    sources = [json.loads(line) for line in local(project, parent['messages_path']).read_bytes().splitlines()]
    by_id = {row['source_id']: row for row in sources}
    decisions = review['decisions']
    model_rows = None
    model_evidence = None
    if model_run is not None:
        from worldview_judge.job import frozen_protocol
        from worldview_judge.sonnet_backup_v1 import audited

        model_run = Path(model_run).resolve()
        protocol = frozen_protocol(model_run)
        design = read(model_run / 'inputs/review_design.json')
        settings = protocol['effective_settings']
        binding = {key: settings[key] for key in ('backend', 'model', 'reasoning')}
        if (design['source_review_sha256'] != digest(review_bytes)
                or protocol['asset'] != asset or protocol['workflow_version'] != parent['judge_version']
                or binding != parent['configuration']['model_bindings']['primary']):
            raise ValueError('Model review configuration or source evidence mismatch')
        summary, _, checkpoint = audited(model_run, protocol)
        model_rows = {row['id']: json.loads(row['judgment']) for row in checkpoint
                      if row['status'] == 'accepted'}
        if summary['pending'] or set(model_rows) != {case['source_id'] for case in decisions}:
            raise ValueError('Complete model review required')
        for sid, judgment in model_rows.items():
            if (judgment['source_id'] != sid or judgment['text'] != by_id[sid]['text']
                    or set(judgment) != set(FIELDS)
                    or by_id[sid]['worldview_sha256'] != protocol['worldview_sha256']):
                raise ValueError('Model review source or worldview mismatch')
        model_evidence = dict(run=model_run.relative_to(project).as_posix(),
                              protocol_sha256=sha(model_run / 'protocol.json'),
                              audit_sha256=sha(model_run / 'FINAL_AUDIT.json'), **binding)
    if len({case['source_id'] for case in decisions}) != len(decisions):
        raise ValueError('Duplicate review source IDs')
    reviewed_at = instant(review['reviewed_at_utc'])
    cutoff = instant(review['cutoff_exclusive'])
    stamp = now()
    corrections = []
    for case in decisions:
        row = by_id[case['source_id']]
        links = case['linked_reports']
        if (row != case['original'] or row['status'] != 'judged' or row['strength'] != 'medium'
                or row['kind'] != 'driver_information'
                or len({link['source_id'] for link in links}) != len(links) or len(links) < 3):
            raise ValueError('Review does not match an eligible original Medium')
        published = instant(row['publication_time'])
        for link in links:
            if (link['source_id'] == row['source_id']
                    or not published <= instant(link['publication_time']) < cutoff
                    or digest(link['text'].encode('utf8')) != link['source_text_sha256']):
                raise ValueError('Linked review evidence is invalid')
        third = sorted(instant(link['publication_time']) for link in links)[2]
        if instant(case['third_reprint_published_at']) != third or reviewed_at < third:
            raise ValueError('Invalid review timing')
        judgment = model_rows[row['source_id']] if model_rows is not None else None
        if (judgment['strength'] != 'high' if judgment is not None else case['decision'] != 'propose_high'):
            continue
        reason = judgment['reason'] if judgment is not None else case['review_reason']
        if not reason.strip():
            raise ValueError('High correction requires a review reason')
        corrections.append(dict(source_id=row['source_id'], original=deepcopy(row),
                                review_reason=reason, reviewed_at_utc=review['reviewed_at_utc'],
                                third_reprint_published_at=case['third_reprint_published_at']))
        available = max(instant(stamp), reviewed_at, instant(row['classification_available_at_utc']))
        available_utc = available.isoformat().replace('+00:00', 'Z')
        row.update(strength='high', reason=reason, classification_available_at_utc=available_utc,
                   validation_available_at_utc=available_utc, record_available_at_utc=available_utc)
        if judgment is not None:
            row.update(judgment)
            row.update(binding)
    if not corrections:
        raise ValueError('Review contains no approved High corrections')
    if not re.fullmatch(r'[A-Za-z0-9_-]+', dataset_id):
        raise ValueError('Unsafe dataset ID')
    output = project / 'worldview_output' / dataset_id
    output.mkdir(parents=True)
    messages = output / 'messages.jsonl'
    messages.write_bytes(''.join(json.dumps(dict(row, dataset_id=dataset_id), ensure_ascii=False)
                                 + '\n' for row in sources).encode('utf8'))
    parent.update(dataset_id=dataset_id, snapshot_id=dataset_id, parent_snapshot_id=parent_dataset_id,
                  published_at_utc=stamp, messages_path=messages.relative_to(project).as_posix(),
                  messages_sha256=sha(messages),
                  strength_counts=dict(Counter(row['strength'] for row in sources if row['strength'] is not None)))
    audit = output / 'publication_audit.json'
    write(audit, dict(at_utc=stamp, parent_manifest_sha256=entry['manifest_sha256'],
                      review_path=review_path, review_sha256=digest(review_bytes),
                      corrections=corrections, model_review=model_evidence, new_model_calls=0))
    parent['reprint_review_audit_sha256'] = sha(audit)
    manifest = output / 'manifest.json'
    write(manifest, parent)
    validate_export(project, manifest)
    write(output / 'artifact_hashes.json', {path.name: sha(path) for path in (manifest, messages, audit)})
    return manifest


def identity(project=PROJECT):return sha(Path(project)/PUBLICATION)

def mutate(*,asset,action,reason,expected_sha256,manifest_path=None,configuration_version=None,dataset_id=None,prefer=False,project=PROJECT):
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
            if prefer:
                if config == reg.get('default_configurations', {}).get(asset):
                    raise ValueError('Use promote to change the default configuration dataset')
                preferred = reg.get('configuration_datasets', {}).get(asset, {}).get(config)
                if 'supplemental_runs' in m and preferred not in (m['parent_snapshot_id'], ident):
                    raise ValueError('Supplemental parent is no longer the preferred dataset')
                candidate.setdefault('configuration_datasets', {}).setdefault(asset, {})[config] = ident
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
    review=sub.add_parser('apply-reprint-review')
    for name in ('asset','parent-dataset-id','dataset-id'):
        review.add_argument('--'+name,required=True)
    review.add_argument('--review-file',type=Path,required=True)
    review.add_argument('--model-run',type=Path)
    b=sub.add_parser('build');b.add_argument('--asset',required=True);b.add_argument('--configuration-version',required=True);b.add_argument('--dataset-id',required=True);b.add_argument('--chain-file',type=Path,required=True)
    b.add_argument('--reconcile-partial',action='store_true',help='Verify and include complete records from held partial streams')
    b.add_argument('--processed-pool',action='store_true',help='Verify and export a completed primary and Sonnet pool')
    b.add_argument('--warmup-anchor-dataset-id',help='Existing publication that pins an authorized warmup worldview and configuration')
    b.add_argument('--include-authorized-lookahead',action='store_true',help='Include contiguous exact-window authorizations using a published worldview anchor')
    w=sub.add_parser('add-warmup')
    for name in ['asset','dataset-id','parent-dataset-id','warmup-dataset-id']:w.add_argument('--'+name,required=True)
    supplement = sub.add_parser('append-supplement')
    for name in ('asset', 'dataset-id', 'parent-dataset-id'):
        supplement.add_argument('--' + name, required=True)
    supplement.add_argument('--runs-file', type=Path, required=True, help='JSON mapping of segment IDs to completed run paths')
    window = sub.add_parser('replace-window')
    for name in ('asset', 'dataset-id', 'parent-dataset-id', 'segment-id', 'start-utc', 'end-exclusive-utc'):
        window.add_argument('--' + name, required=True)
    window.add_argument('--run', type=Path, required=True)
    for action in ['register','promote']:
        p=sub.add_parser(action);p.add_argument('--asset',required=True);p.add_argument('--reason',required=True);p.add_argument('--expected-sha256',required=True)
        if action=='register':
            p.add_argument('--manifest-path',type=Path,required=True)
            p.add_argument('--prefer',action='store_true',help='Prefer this dataset within a non-default configuration')
        else:p.add_argument('--configuration-version',required=True);p.add_argument('--dataset-id',required=True)
    args=vars(parser.parse_args());action=args.pop('action')
    if action=='identity':result={'sha256':identity()}
    elif action=='apply-reprint-review':result={'manifest':str(apply_reprint_review(**args))}
    elif action=='build':result={'manifest':str(build(runs=[p['run']for p in read(args.pop('chain_file'))['periods']],**args))}
    elif action=='add-warmup':result={'manifest':str(add_warmup(**args))}
    elif action=='append-supplement':result={'manifest':str(append_supplement(runs=read(args.pop('runs_file')),**args))}
    elif action=='replace-window':result={'manifest':str(replace_window(**args))}
    else:result=mutate(action=action,expected_sha256=args.pop('expected_sha256'),**args)
    print(json.dumps(result,indent=2))

if __name__=='__main__':main()
