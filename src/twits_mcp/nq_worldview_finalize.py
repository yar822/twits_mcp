"""Bounded validation repairs and isolated combined report for the worldview pilot."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import shutil
import re
from datetime import datetime, timezone

from .nq_worldview_pilot import Client, hourly, save, validate, VERSION, PROMPT, MODEL, schema

PRIMARY=Path('research/headline_judging/nq/nq_worldview_oct12_18_v1')
AUDIT=Path('research/reviews/nq/nq_worldview_oct12_18_coverage_audit')
ERRORS={'Missing earlier evidence','Invalid prior reference','Non-verbatim evidence','High conflicts with factual novelty gate','Missing/duplicate target','Incorrect fields'}


def run():
    roots=[PRIMARY,AUDIT];inputs={};rows={};targetmap={}
    for root in roots:
        inputs[root]=json.loads((root/'inputs.json').read_text(encoding='utf8'))
        source=root/'decisions_primary.jsonl'
        if not source.exists():shutil.copyfile(root/'decisions.jsonl',source)
        for line in source.read_text(encoding='utf8').splitlines():
            r=json.loads(line);rows[r['id']]=r
        targetmap.update({r['id']:r for r in inputs[root]['targets']})
    repairs=[targetmap[r['id']] for r in rows.values() if r['strength']=='pending' and r['reason'] in ERRORS]
    repairs.sort(key=lambda t:(t['publication_time'],int(t['id'].split(':')[-1])))
    client=Client(PRIMARY,Path('D:/PY/202607_algo_mcp/twits_mcp/_secrets/openrouter_api.txt'))
    before=dict(Counter(r['strength'] for r in rows.values()));resolved=[]
    def request(targets):
        return client.call({'worldview':inputs[PRIMARY]['opening'],'earlier_evidence_updates':[],
            'targets':targets,'repair_instruction':'Correct failed validation. prior_ids may contain ONLY IDs in this target earlier array, never another target ID. With no earlier evidence, use novelty unknown or new as justified; a low-impact routine item can be low with unknown novelty. Do not force high or invent missing facts. Evidence must be copied verbatim.',
            'validation_feedback':{t['id']:rows[t['id']]['reason'] for t in targets}})
    jobs=[repairs[i:i+20] for i in range(0,len(repairs),20)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        for targets,response in zip(jobs,pool.map(request,jobs)):
            valid,_=validate(response['raw'],targets)
            for t in targets:
                if t['id'] not in valid:continue
                old=rows[t['id']]
                rows[t['id']]={**old,**valid[t['id']],'classification_available_at':response['usage'].get('available_at'),
                    'classification_context_cutoff':targets[-1]['publication_time'],'validation_repaired':True}
                resolved.append(t['id'])
            print(f'Repair: {len(valid)}/{len(targets)} valid; cumulative primary+repairs=${client.cost:.6f}',flush=True)
    combined=sorted(rows.values(),key=lambda r:(r['publication_time'],int(r['id'].split(':')[-1])))
    primary_inputs=inputs[PRIMARY]
    auditids={t['id'] for t in inputs[AUDIT]['targets']}
    combined_inputs={**primary_inputs,'filtered_out':[r for r in primary_inputs['filtered_out'] if r['id'] not in auditids]}
    hours=hourly(combined,combined_inputs)
    # Manual review is an overlay: never rewrite model verdicts or prior published archives.
    out=PRIMARY/'combined';out.mkdir(exist_ok=True)
    (out/'decisions.jsonl').write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in combined),encoding='utf8')
    save(out/'hours.json',hours)
    changes=[{k:r[k] for k in ('id','publication_time','permalink','topic','direction','relation','reason','claim_status')} for r in combined if r['strength']=='high']
    save(out/'worldview_changes.json',changes)
    # Worldview evidence is broader than the high-impact event list. This preserves
    # credit stress, reported driver explanations, and counterevidence without forcing a signal.
    context=[{k:r[k] for k in ('id','publication_time','permalink','topic','strength','direction','relation','role','novelty','reason','claim_status')}
        for r in combined if r['topic']!='none' and r['strength'] in ('high','medium') and r['novelty']!='repeat']
    save(out/'worldview_evidence.json',context)
    save(out/'closing_state.json',{'opening':primary_inputs['opening'],'evidence_updates':context,
        'policy':'Evidence ledger, not a vote or net market forecast. Medium context can change topic attention without creating a high-impact event. Preserve disagreements and uncertain freshness.',
        'topic_updates':{t['id']:{'opening_balance':t['balance'],
            'latest_evidence':[r for r in context if r['topic']==t['id']][-6:]}
            for t in primary_inputs['opening']['topics']}})
    save(out/'validation_repair.json',{'before_strength_counts':before,'repair_targets':len(repairs),'validated_repairs':len(resolved),'resolved_ids':resolved})
    ledger=[json.loads(p.read_text(encoding='utf8')) for root in roots for p in (root/'requests').glob('*.json')]
    reported=sum(x['usage']['cost'] for x in ledger if x['usage'].get('cost_basis') not in ('unknown_charge_reserve','reserved_upper_bound'))
    reserve=sum(x['usage']['cost'] for x in ledger if x['usage'].get('cost_basis') in ('unknown_charge_reserve','reserved_upper_bound'))
    summary={'raw_messages':primary_inputs['raw_period_count'],'primary_candidates':len(primary_inputs['targets']),
        'coverage_audit_candidates':len(inputs[AUDIT]['targets']),'judged_candidates':len(combined),
        'filtered_out_after_audit':len(combined_inputs['filtered_out']),'exact_repeats':len(primary_inputs['exact_repeats']),
        'strength_counts':dict(Counter(r['strength'] for r in combined)),
        'high_direction_counts':dict(Counter(r['direction'] for r in combined if r['strength']=='high')),
        'hour_status_counts':dict(Counter(h['status'] for h in hours)),'requests_with_reported_cost':sum(x['usage'].get('cost_basis') not in ('unknown_charge_reserve','reserved_upper_bound') for x in ledger),
        'reported_cost_usd':reported,'unknown_or_upper_cost_reserve_usd':reserve,
        'limitations':['Model assessments of economic implications, not observed causal price impact.',
            'Shared batches expose other target text; invalid cross-target references were rejected, but this is not a lookahead-free historical trading signal.',
            'Four chronological batches share an earlier evidence state; state can lag by up to 80 candidates.',
            'Candidate filtering and limited lexical earlier retrieval can miss news or repetitions.',
            'No-high means none detected among selected candidates; pending-review hours are distinct.'],
        'Telegram_requests':0,'Oil_recalculated':False,'MCP_restarted':False,'published_results_changed':False}
    save(out/'summary.json',summary);print(json.dumps(summary,indent=2))


def run_expanded():
    root=Path('research/headline_judging/nq/nq_worldview_oct12_18_v2')
    inputs=json.loads((root/'inputs.json').read_text(encoding='utf8'))
    primary=root/'decisions_primary.jsonl'
    if not primary.exists():shutil.copyfile(root/'decisions.jsonl',primary)
    rows={r['id']:r for r in inputs['reused_decisions']}
    rows.update({r['id']:r for r in (json.loads(line) for line in primary.read_text(encoding='utf8').splitlines())})
    targets={r['id']:r for r in inputs['targets']}
    state_reference_recoveries=[]
    for path in (root/'requests').glob('*.json'):
        response=json.loads(path.read_text(encoding='utf8'))
        payload=response.get('payload',{})
        if not response.get('raw') or not payload.get('earlier_evidence_updates'):continue
        valid,_=validate(response['raw'],payload['targets'],payload['earlier_evidence_updates'])
        for identity,r in valid.items():
            if identity in rows and rows[identity]['strength']=='pending' and rows[identity]['reason']=='Invalid prior reference':
                rows[identity]={**rows[identity],**r,'validation_reference_policy':'own earlier records OR supplied strictly earlier worldview evidence',
                    'model_response_available_at':response['usage'].get('available_at'),
                    'classification_available_at':datetime.now(timezone.utc).isoformat().replace('+00:00','Z'),
                    'state_reference_revalidated':True}
                state_reference_recoveries.append(identity)
    failures=ERRORS|{'Regional survey alone is not high'}
    repairs=[targets[r['id']] for r in rows.values() if r['id'] in targets and r['strength']=='pending' and r['reason'] in failures]
    repairs.sort(key=lambda t:(t['publication_time'],int(t['id'].split(':')[-1])))
    before=dict(Counter(r['strength'] for r in rows.values()))
    client=Client(root,Path('D:/PY/202607_algo_mcp/twits_mcp/_secrets/openrouter_api.txt'))
    save(root/'repair_recipe.json',{'version':VERSION,'model':MODEL,'prompt':PROMPT,'schema':schema(),
        'reference_validation_policy':'own earlier OR supplied earlier worldview evidence; future references rejected'})
    def request(ts):
        return client.call({'worldview':inputs['opening'],'earlier_evidence_updates':[],'targets':ts,
            'repair_instruction':'Correct validation failures without forcing high. Prior IDs must belong to that target earlier list ONLY; empty earlier means empty prior_ids. Low/medium with unknown novelty is valid. Regional survey alone is not high. Copy evidence verbatim.',
            'validation_feedback':{t['id']:rows[t['id']]['reason'] for t in ts}})
    jobs=[repairs[i:i+20] for i in range(0,len(repairs),20)];resolved=[]
    with ThreadPoolExecutor(max_workers=4) as pool:
        for ts,response in zip(jobs,pool.map(request,jobs)):
            valid,_=validate(response['raw'],ts)
            for t in ts:
                if t['id'] in valid:
                    rows[t['id']]={**rows[t['id']],**valid[t['id']],'classification_available_at':response['usage'].get('available_at'),
                        'classification_context_cutoff':ts[-1]['publication_time'],'validation_repaired':True,'prompt_version':VERSION}
                    resolved.append(t['id'])
            print(f'Expanded repair: {len(valid)}/{len(ts)} valid',flush=True)
    combined=sorted(rows.values(),key=lambda r:(r['publication_time'],int(r['id'].split(':')[-1])))
    out=root/'combined';out.mkdir(exist_ok=True)
    (out/'decisions.jsonl').write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in combined),encoding='utf8')
    hours=hourly(combined,inputs);save(out/'hours.json',hours)
    context=[{k:r[k] for k in ('id','publication_time','permalink','topic','strength','direction','relation','role','novelty','reason','claim_status')}
        for r in combined if r['topic']!='none' and r['strength'] in ('high','medium') and r['novelty']!='repeat']
    save(out/'worldview_evidence.json',context)
    high=[r for r in combined if r['strength']=='high']
    groups={}
    for r in high:
        # Only explicit release families are grouped automatically, preserving all components.
        dt=r['publication_time'];text=r['text']
        if dt.startswith('2026-10-14T12:') and (re.search(r'\b(CPI|consumer prices?|Fed|yield|hikes?)\b',text,re.I)):
            family='us_cpi_september_2026'
        elif dt.startswith('2026-10-15T12:') and re.search(r'\b(PPI|producer prices?)\b',text,re.I):
            family='us_ppi_september_2026'
        elif re.search(r'\bASML\b',text) and dt.startswith('2026-10-14'):family='asml_q3_results_q4_guidance'
        elif re.search(r'\b(TSMC|TSM)\b',text) and dt.startswith('2026-10-15'):family='tsmc_q3_results_q4_guidance'
        else:family=r['id']
        group=groups.setdefault(family,{'event_id':'nq-worldview:'+family,'provisional':True,'updates':[]})
        group['updates'].append({k:r[k] for k in ('id','publication_time','permalink','topic','direction','reason','evidence','novelty','claim_status')})
    save(out/'high_event_groups.json',list(groups.values()))
    save(out/'closing_state.json',{'state_as_of_utc':'2026-10-19T00:00:00Z','opening':inputs['opening'],
        'evidence_updates':context,'policy':'Medium context updates market attention without forcing a high-impact event. Hypothesis support is separate from NQ direction. Evidence counts are not votes, independent confirmations or a net forecast.',
        'topic_updates':{t['id']:{'opening_balance':t['balance'],'latest_evidence':[r for r in context if r['topic']==t['id']][-8:]} for t in inputs['opening']['topics']}})
    save(out/'validation_repair.json',{'before_strength_counts':before,'repair_targets':len(repairs),'validated_repairs':len(resolved),
        'cached_state_reference_recoveries':state_reference_recoveries})
    ledger=[json.loads(p.read_text(encoding='utf8')) for base in (PRIMARY,AUDIT,root) for p in (base/'requests').glob('*.json')]
    reported=sum(x['usage']['cost'] for x in ledger if x['usage'].get('cost_basis') not in ('unknown_charge_reserve','reserved_upper_bound'))
    reserve=sum(x['usage']['cost'] for x in ledger if x['usage'].get('cost_basis') in ('unknown_charge_reserve','reserved_upper_bound'))
    summary={'raw_messages':inputs['raw_period_count'],'unique_messages_judged':len(combined),'exact_repeats':len(inputs['exact_repeats']),
        'filtered_out':0,'reused_prior_judgments':len(inputs['reused_decisions']),'new_or_revised_judgments':len(inputs['targets']),
        'strength_counts':dict(Counter(r['strength'] for r in combined)),'high_direction_counts':dict(Counter(r['direction'] for r in high)),
        'provisional_high_event_groups':len(groups),'hours':dict(Counter(r['status'] for r in hours)),
        'reported_cost_all_pilot_passes_usd':reported,'unknown_charge_reserve_usd':reserve,
        'requests_with_reported_cost':sum(x['usage'].get('cost_basis') not in ('unknown_charge_reserve','reserved_upper_bound') for x in ledger),
        'limitations':['Shared batches can expose later target text: not a lookahead-free historical signal.','Worldview snapshots lag by up to 160 candidates.','Limited earlier retrieval and semantic novelty can miss repeats; provisional grouping preserves components and does not prove event identity.','Impact is assessed economic significance, not a measured causal return or an actionable trading signal.'],
        'Telegram_requests':0,'Oil_recalculated':False,'MCP_restarted':False,'published_results_changed':False}
    assert len(combined)+len(inputs['exact_repeats'])==inputs['raw_period_count']
    save(out/'summary.json',summary);print(json.dumps(summary,indent=2))


if __name__=='__main__':
    import sys
    run_expanded() if '--expanded' in sys.argv else run()
