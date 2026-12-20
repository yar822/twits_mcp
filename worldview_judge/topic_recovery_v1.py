"""Conservative topic hierarchy repair; pure, no model calls or state mutation.

A child label may be removed only when it belongs to exactly one frozen topic
and that exact parent is already explicitly selected by the model. This does
not map an unknown label or invent a topic selection. The full contract must
accept the resulting item before any repair is returned as usable.
"""
from collections import Counter,defaultdict
from copy import deepcopy
import hashlib
import json

from .light_output_recovery_v1 import decode
from .unattended_recovery_v1 import recover as base_recover

VERSION='topic-hierarchy-recovery-v1'


def identity(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,
        separators=(',',':'),allow_nan=False).encode()).hexdigest()


def hierarchy(reference):
    names=[];owners=defaultdict(set)
    for topic in reference['topics']:
        name=topic['name']
        if not isinstance(name,str) or not name or name in names:raise ValueError('Unique frozen topic names required')
        names.append(name)
        for child in topic.get('subtopics',[]):
            if not isinstance(child,str) or not child:raise ValueError('Literal frozen subtopic names required')
            owners[child].add(name)
    if not names:raise ValueError('Frozen topic hierarchy is empty')
    return names,owners


def recover(text,sources,reference,contract):
    """Return a validated candidate and explicit topic edit proof, never commit it."""
    names,owners=hierarchy(reference)
    before=base_recover(text,sources,names,contract)
    raw,syntax=decode(text);candidate=deepcopy(raw)
    counts=Counter(r.get('source_id') for r in candidate['results'] if isinstance(r,dict)
        and type(r.get('source_id')) is int)
    proposed={};diagnostics=[]
    for row in candidate['results']:
        if not isinstance(row,dict):continue
        sid=row.get('source_id')
        if type(sid) is not int or counts[sid]!=1 or before['errors'].get(sid)!='Invalid topic names':continue
        topics=row.get('topics')
        if not isinstance(topics,list) or any(not isinstance(t,str) for t in topics):continue
        if len(topics)!=len(set(topics)):continue
        selected={t for t in topics if t in names};changes=[];invalid=[t for t in topics if t not in names]
        for label in invalid:
            parents=owners.get(label,set())
            if len(parents)==1 and next(iter(parents)) in selected:
                changes.append(dict(kind='remove_redundant_subtopic',removed=label,existing_parent=next(iter(parents))))
        diagnostics.append(dict(source_id=sid,error_code='invalid_topic_names',invalid_topics=invalid,
            allowed_topics=names,subtopic_parents={t:sorted(owners.get(t,set())) for t in invalid},
            selected_valid_topics=sorted(selected)))
        if changes:
            removed={c['removed'] for c in changes}
            row['topics']=[t for t in topics if t not in removed]
            proposed[sid]=changes
    normalized=json.dumps(candidate,ensure_ascii=False,separators=(',',':'))
    after=base_recover(normalized,sources,names,contract)
    old_good={r['judgment']['source_id']:r for r in before['valid']}
    new_good={r['judgment']['source_id']:r for r in after['valid']}
    if any(new_good.get(sid)!=row for sid,row in old_good.items()):
        raise ValueError('Topic repair changed a previously valid judgment')
    repaired={sid:edits for sid,edits in proposed.items() if sid in new_good and sid not in old_good}
    # Do not expose a partly repaired invalid row as accepted. Baseline errors
    # remain unchanged for everything outside the fully validated repair set.
    usable=[*before['valid'],*(new_good[sid] for sid in repaired)]
    errors={sid:error for sid,error in before['errors'].items() if sid not in repaired}
    proof=dict(version=VERSION,original_response_sha256=hashlib.sha256(text.encode()).hexdigest(),
        reference_object_sha256=identity(reference),syntax_recovery=syntax,
        edits=[dict(source_id=sid,**edit) for sid,edits in repaired.items() for edit in edits],
        accepted_original_ids=sorted(old_good),locally_recovered_ids=sorted(repaired),
        preserved_fields=['source_id','reason','direction','kind','strength'],
        text_policy='Inherited exact numeric-ID join to the frozen original text',
        selection_rule='Only remove an exact unambiguous child of an already selected exact parent',
        model_calls=0,validator_version=contract.VERSION)
    return dict(valid=usable,errors=errors,extras=before['extras'],recovery=proof,diagnostics=diagnostics)


def correction_feedback(text,sources,reference,contract):
    """Structured technical feedback for the next already-budgeted correction."""
    result=recover(text,sources,reference,contract)
    raw,_=decode(text)
    rejected={sid:[deepcopy(r) for r in raw['results'] if isinstance(r,dict)
        and type(r.get('source_id')) is int and r['source_id']==sid]
        for sid in result['errors']}
    return dict(version=VERSION,unresolved_source_ids=sorted(result['errors']),
        locally_recovered_source_ids=result['recovery']['locally_recovered_ids'],
        errors=[dict(source_id=sid,error=error,rejected_outputs=rejected[sid])
            for sid,error in result['errors'].items()],
        topic_diagnostics=[d for d in result['diagnostics'] if d['source_id'] in result['errors']],
        instruction='Return one result per unresolved numeric source ID. Use only exact allowed top-level topic names. '
            'Subtopics are supporting reference text, not output labels. Preserve already usable judgment fields. '
            'Do not return accepted neighboring items.')
