"""New offline v2.9 preparation/recovery boundaries; no inference or saved-run IO.

Existing frozen v2.8 runners deliberately do not import this opt-in workflow.
"""
from copy import deepcopy
from datetime import datetime,timezone
import hashlib
import re

from worldview_create.digest_filter_v3 import VERSION as DIGEST_POLICY,digest_exclusion_reason
from research.llm_benchmarks.worldview_retrieval_v2 import hits
from twits_mcp.text_dedup import deduplicate_sources
from . import light_contract_v291 as contract
from . import light_output_recovery_v1 as legacy_recovery
from .light_retry_workflow_v2 import assert_plan_complete

VERSION='light-digest-workflow-v1.9-scoped-exclusions'
RECOVERY_VERSION='light-seven-field-recovery-v1.1'


def instant(value):
    value=datetime.fromisoformat(value.replace('Z','+00:00'))
    if value.tzinfo is None:raise ValueError('Timezone required')
    return value.astimezone(timezone.utc)


def numeric(source):return int(str(source['source_id']).split(':')[-1])


def split_excluded(sources,stage):
    kept=[];excluded=[]
    for source in sources:
        reason=digest_exclusion_reason(source['text'])
        if reason:
            excluded.append({**deepcopy(source),'filter_status':'excluded_digest','excluded_by':reason,
                'exclusion_policy':DIGEST_POLICY,'exclusion_stage':stage,
                'source_text_sha256':hashlib.sha256(source['text'].encode('utf8')).hexdigest()})
        else:kept.append(deepcopy(source))
    return kept,excluded


def select_sources(raw,rules,done,start,end):
    """Digest gate precedes rules,Gold fallback,1%audit,48hcopy and accepted reuse."""
    audit=[];candidates=[]
    begin,finish=instant(start),instant(end)
    if begin>=finish:raise ValueError('Invalid publication window')
    seen=set()
    for ident,at,text in raw:
        if ident in seen:raise ValueError('Duplicate input ID')
        seen.add(ident)
        if not begin<=instant(at)<finish:raise ValueError('Publication outside requested UTC window')
        if ident in done and done[ident]['text']!=text:raise ValueError('Previously judged source text differs')
        source={'source_id':f'marketfeed:{ident}','publication_time':at,'text':text}
        keep,excluded=split_excluded([source],'before_all_retrieval_lanes')
        if excluded:
            audit.append({**excluded[0],'matched_topics':[],'lane':'excluded_digest'});continue
        topics=hits(text,rules)
        lane=('worldview_rules' if topics else 'unmatched_gold' if re.search(r'\b(?:gold|bullion|XAUUSD|XAU)\b',text,re.I)
              else 'unmatched_audit' if int(hashlib.sha256(str(ident).encode()).hexdigest(),16)%100==0 else 'not_selected')
        row={**source,'matched_topics':topics,'lane':lane}
        audit.append(row)
        if lane!='not_selected':candidates.append(row)
    kept,duplicates=deduplicate_sources(candidates,48)
    # Reuse is checked independently so pre-selected/cache inputs cannot bypass.
    reuse_candidates=[{**deepcopy(value),'source_id':f'marketfeed:{ident}'} for ident,value in done.items()]
    eligible_reuse,excluded_reuse=split_excluded(reuse_candidates,'before_accepted_reuse')
    eligible_ids={numeric(r) for r in eligible_reuse}
    reused={ident:deepcopy(value) for ident,value in done.items() if ident in eligible_ids}
    new=[s for s in kept if numeric(s) not in reused]
    return {'audit':audit,'selected':kept,'duplicates':duplicates,'new':new,'reused':reused,
        'excluded_sources':[r for r in audit if r['lane']=='excluded_digest'],
        'excluded_reuse':excluded_reuse,'filter_version':VERSION,'digest_policy':DIGEST_POLICY}


def batch_sources(sources,size=20):
    if type(size) is not int or size<1:raise ValueError('Invalid batch size')
    eligible,excluded=split_excluded(sources,'before_batching')
    ids=[numeric(r) for r in eligible]
    if len(set(ids))!=len(ids):raise ValueError('Duplicate/colliding message IDs')
    payloads=[{'source_id':numeric(r),'text':r['text']} for r in eligible]
    return [{'sources':payloads[i:i+size]} for i in range(0,len(payloads),size)],excluded


def partition(raw,sources,names,require_echo_match=False):
    """Same audited canonical-text recovery as v1; v2.9 validates excluded rows."""
    expected={numeric(s):s for s in sources}
    if len(expected)!=len(sources):raise ValueError('Input IDs must be unique')
    canonical=deepcopy(raw);echoes={}
    if isinstance(canonical,dict) and isinstance(canonical.get('results'),list):
        for row in canonical['results']:
            if not isinstance(row,dict) or type(row.get('source_id')) is not int:continue
            sid=row['source_id']
            if sid not in expected or not isinstance(row.get('text'),str):continue
            original=expected[sid]['text']
            if row['text']!=original:
                if require_echo_match and re.sub(r'\s+',' ',row['text']).strip()!=re.sub(r'\s+',' ',original).strip():
                    continue
                echoes[sid]={'kind':'canonical_text_by_exact_id','model_text':row['text'],
                    'note':'Returned text retained here;final text joined by exact unique ID.'}
                row['text']=original
    good,errors,extras=contract.partition(canonical,sources,names)
    for item in good:
        item['text_echo_recovery']=echoes.get(item['judgment']['source_id']) or item['text_echo_recovery']
    return good,errors,extras


def recover(text,sources,names,require_echo_match=False):
    raw,proof=legacy_recovery.decode(text)
    proof={**proof,'syntax_decoder_version':proof['version'],'version':RECOVERY_VERSION,
           'validator_version':contract.VERSION}
    good,errors,extras=partition(raw,sources,names,require_echo_match)
    return {'valid':good,'errors':errors,'extras':extras,'recovery':proof}


def eligible_corrections(sources,accepted,errors,held,planned_batches,completed_outcomes):
    """Call only after the initial plan; excluded/accepted/semantic/held never retry."""
    assert_plan_complete(planned_batches,completed_outcomes)
    eligible,excluded=split_excluded(sources,'before_post_plan_corrections')
    accepted_ids={int(str(sid).split(':')[-1]) for sid in accepted}
    held_ids={int(str(sid).split(':')[-1]) for sid in held}
    error_by_id={int(str(sid).split(':')[-1]):error for sid,error in errors.items()}
    pending={numeric(r):error_by_id[numeric(r)] for r in eligible
        if numeric(r) in error_by_id and numeric(r) not in accepted_ids|held_ids}
    return pending,excluded
