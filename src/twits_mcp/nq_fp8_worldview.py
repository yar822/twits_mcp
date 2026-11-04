"""Finite file-only DeepSeek FP8 dedup -> worldview replay, four processes.

Consumes the frozen 1,608 topic candidates. Never reloads Telegram, writes a
database, starts a service, or overwrites published Oil/NQ classifications.
"""
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, wait, FIRST_COMPLETED
from datetime import datetime, timedelta
import argparse
import hashlib
import json
import multiprocessing
import os
from pathlib import Path
import re
import time

from . import nq_deepseek_topic as api
from . import nq_qwen_pipeline as rules
from . import nq_worldview_pilot as worldview
from .nq_qwen38_week import RetrievalIndex
from .topic_router_benchmark import save, digest

VERSION = 'nq-fp8-worldview-v1'
SOURCE = Path('research/headline_judging/nq/nq_deepseek_fp8_topics_oct12_18_v1')
HISTORY = Path('research/headline_judging/nq/nq_qwen38_flash_oct12_18_v2/inputs.json')
START, END = worldview.START, worldview.END
JUDGE_PROMPT = worldview.PROMPT + '''
IMPLEMENTATION: Target id is a short numeric STRING. Earlier candidates use p0/p1/p2, scoped to that target. Rolling evidence uses w0/w1/...; only these aliases may appear in prior_ids. Never copy another target id as a reference. Output exactly one result per target. Each batch is independent; use only that target's earlier candidates and rolling evidence, not peer targets.
Materiality remains separate from direction: high with direction unclear is allowed for a consequential new factual development with genuinely unresolved NQ direction. Unresolved materiality/novelty is pending instead. A financing offer, loan size, investment ambition or routine CEO confidence alone is not high; require changed funding access, exceptional terms versus baseline, broad credit stress or consequential earnings/supply-chain transmission. Pure equity-price ticks and broker targets alone are low, regardless of company name. Do not invent disruption size, realized defaults, completed financing or confirmed closure from a claim. Explain the incremental fact and NQ mechanism; scenarios can affect topic attention without being high.
Use the supplied generic positive/negative patterns. Relation supports/challenges describes the topic hypothesis, not NQ direction. Rolling evidence is already dated earlier; it need not be overturned by every update. Retain conflicting evidence rather than forcing a net market forecast.
Output JSON matching this schema: ''' + json.dumps(worldview.schema())


def load(path):
    return json.loads(path.read_text(encoding='utf8'))


def judge_schema(config=None):
    schema=worldview.schema()
    if config:
        props=schema['properties']['results']['items']['properties']
        props['topic']['enum']=[*config['topics'],'new_driver','none']
        props['impact_kind']={'type':'string','enum':['fundamental','market_reaction','context','uncertain']}
        schema['properties']['results']['items']['required']=list(props)
    return schema


def validate_judge(raw, targets, state=(), config=None):
    good, errors = {}, {}
    props = judge_schema(config)['properties']['results']['items']['properties']
    results = raw.get('results', []) if isinstance(raw, dict) else []
    for target in targets:
        ident = target['id']
        try:
            matches = [r for r in results if isinstance(r, dict) and str(r.get('id')) == ident]
            if len(matches) != 1:
                raise ValueError('Missing/duplicate target')
            row = {**matches[0], 'id': ident}
            if set(row) != set(props):
                raise ValueError('Incorrect fields')
            for key, spec in props.items():
                if spec['type'] == 'string' and (not isinstance(row[key], str) or
                    len(row[key]) > spec.get('maxLength', 1000) or
                    ('enum' in spec and row[key] not in spec['enum'])):
                    raise ValueError('Invalid '+key)
            priors = {p['id']: p for p in [*target['earlier'], *state]}
            refs = row['prior_ids']
            if not isinstance(refs, list) or len(refs) > 3 or any(not isinstance(i, str) or i not in priors for i in refs):
                raise ValueError('Invalid prior reference')
            if any(priors[i]['publication_time'] > target['publication_time'] for i in refs):
                raise ValueError('Future reference')
            if row['novelty'] in ('update', 'repeat') and not refs:
                raise ValueError('Missing earlier evidence')
            quote = rules.quote_in(row['evidence'], target['text'])
            if not quote:
                raise ValueError('Non-verbatim evidence')
            row['evidence'] = quote
            eligible_role=row['role']=='fact'
            if config:
                eligible_role=(row['impact_kind']=='fundamental' and row['role']=='fact' or
                               row['impact_kind']=='market_reaction' and row['role'] in ('fact','attribution'))
            if row['strength'] == 'high' and (row['topic'] == 'none' or not eligible_role or
                                              row['novelty'] not in ('new', 'update')):
                raise ValueError('High conflicts with factual novelty gate')
            if row['strength'] == 'high' and re.match(r'(?:NY FED MANUFACTURING|PHILLY FED (?:MANUFACTURING|NON-MANUFACTURING)|CHICAGO PMI)', target['text'], re.I):
                raise ValueError('Regional survey alone is not high')
            good[ident] = row
        except (ValueError, KeyError, TypeError) as exc:
            errors[ident] = str(exc)
    return good, errors


def batch_job(job):
    kind, directory, key_file, payload = job[:4]
    config=job[4] if len(job)>4 else None
    policy=(config or {}).get('transport_policy')
    folder = Path(directory)
    folder.mkdir(parents=True, exist_ok=True); (folder/'requests').mkdir(exist_ok=True)
    prompt = rules.DEDUP_PROMPT if kind == 'dedup' else config['prompt'] if config else JUDGE_PROMPT
    max_tokens = 6000 if kind == 'dedup' else 8000
    stamp = digest(api.request_body(payload, max_tokens, prompt))
    targets = payload['messages'] if kind == 'dedup' else payload['targets']
    def validate(raw, subset):
        return rules.validate_novelty(raw, subset) if kind == 'dedup' else validate_judge(raw, subset, payload['earlier_evidence_updates'],config)
    path = folder/'batch.json'
    if path.exists():
        previous = load(path)
        if previous['input_hash'] != stamp:
            raise ValueError('Frozen batch differs')
        return api.recover_transport_batch(folder,key_file,payload,max_tokens,prompt,previous,policy,validate,
            'messages' if kind=='dedup' else 'targets') if policy else previous
    caller=api.resilient_call_retry if policy else api.call_retry
    options={'prompt':prompt,**({'policy':policy} if policy else {})}
    response = caller(folder, key_file, payload, 'primary', max_tokens, **options)
    valid, errors = validate(response['raw'], targets)
    primary = dict(errors)
    available = {i: response['available_at_utc'] for i in valid}
    bad = [r for r in targets if r['id'] in errors]
    if bad:
        key = 'messages' if kind == 'dedup' else 'targets'
        repair = caller(folder, key_file, {**payload, key: bad, 'validation_feedback': errors},
                                'repair', max_tokens, **options)
        fixed, remaining = validate(repair['raw'], bad)
        valid.update(fixed); errors.update(remaining)
        available.update({i: repair['available_at_utc'] for i in fixed})
    cutoff = max(r['publication_time'] for r in targets)
    done = api.now()
    out = {'input_hash': stamp, 'worker_pid': os.getpid(), 'rows': [
        {'id': r['id'], 'result': valid.get(r['id']),
         'error': errors.get(r['id']) if r['id'] not in valid else None,
         'primary_error': primary.get(r['id']), 'available_at_utc': available.get(r['id']),
         'validation_available_at_utc': done, 'context_cutoff_utc': cutoff} for r in targets]}
    save(path, out)
    return out


def run_batches(pool, folder, key, kind, payloads, offset=0, config=None):
    folder.mkdir(parents=True, exist_ok=True)
    cost = api.costs(folder)
    budget=(config or {}).get('transport_policy',{}).get('stage_budget_usd',2)
    if cost['reported_cost_usd'] + cost['unknown_charge_reserve_usd'] > budget-.5:
        raise RuntimeError('Finite stage budget reached; cached checkpoints preserved')
    # Only four processes can send requests concurrently. No shared request loop.
    jobs = [(kind, str(folder/'batches'/f'{offset+i:04d}'), str(key), p, config) for i, p in enumerate(payloads)]
    result = []
    submitted = completed = 0
    active = set()
    while submitted < len(jobs) or active:
        cost = api.costs(folder)
        spent = cost['reported_cost_usd'] + cost['unknown_charge_reserve_usd']
        while submitted < len(jobs) and len(active) < 4:
            if spent + .08*(len(active)+1) > budget:
                raise RuntimeError('Finite stage budget reached; checkpoints preserved')
            active.add(pool.submit(batch_job, jobs[submitted])); submitted += 1
        done, _ = wait(active, return_when=FIRST_COMPLETED)
        for future in done:
            result.extend(future.result()['rows']); active.remove(future); completed += 1
        if completed % 10 == 0 or completed == len(jobs):
            print(json.dumps({'stage': kind, 'completed_batches': completed, 'wave_batches': len(jobs), 'offset': offset}), flush=True)
    rules.write_rows(folder/f'wave_{offset:04d}_results.jsonl',result)
    return result


def freeze(root):
    if (root/'inputs.json').exists():
        return load(root/'inputs.json')
    selected = sorted(rules.read_rows(SOURCE/'selected.jsonl'), key=rules.order)
    assert len(selected) == 1608 and all(r['selection']['decision'] == 'K' for r in selected)
    old = load(HISTORY)
    opening = load(Path('research/worldview_construction/nq/nq_worldview_opening_20261012/judge_context.json'))
    assert opening['state_as_of_utc'] == START
    inputs = {'selected': selected, 'history': old['history'], 'raw': old['raw'],
              'exact_earlier': old['exact_earlier'], 'opening': opening,
              'upstream_pending': rules.read_rows(SOURCE/'pending.jsonl')}
    save(root/'inputs.json', inputs)
    return inputs


def dedup_export(inputs, outputs, mappings, version=VERSION):
    history = {r['id']: r for r in inputs['history']}
    records, kept = [], {}
    for i, source in enumerate(inputs['selected']):
        row = {**source, 'model': api.MODEL, 'requested_provider': api.PROVIDER,
               'pipeline_version': version, 'prompt_version': rules.VERSION,
               'input_hash': digest(source['text']), 'related_message_id': None,
               'worldview_as_of_utc': inputs.get('opening', {}).get('state_as_of_utc', START), 'suppressed': False, 'dedup_review_required': False}
        if source['id'] in inputs['exact_earlier']:
            row.update(novelty='exact_repeat', suppressed=True,
                       related_message_id=inputs['exact_earlier'][source['id']],
                       classification_available_at_utc=api.now(), context_cutoff_utc=source['publication_time'],
                       processing_source='existing_local_exact_rule')
        else:
            response = outputs[i]; decision = response['result']
            row.update(classification_available_at_utc=response['validation_available_at_utc'],
                       context_cutoff_utc=response['context_cutoff_utc'],
                       model_response_available_at_utc=response['available_at_utc'], processing_source='deepseek_fp8')
            if decision is None:
                row.update(novelty='validation_pending', dedup_review_required=True, dedup_error=response['error'])
            else:
                row.update(novelty={'N':'new_or_unmatched','U':'update','R':'repeat','Q':'uncertain'}[decision['novelty']],
                           related_message_id=mappings[i].get(decision['candidate_alias']),
                           dedup_reason=decision['reason'], repeat_proof=decision['proof'],
                           suppressed=decision['novelty'] == 'R', dedup_review_required=decision['novelty'] == 'Q')
        records.append(row)
        if not row['suppressed']:
            kept[row['id']] = row
    byid = {r['id']: r for r in records}
    preperiod = {}
    for row in records:
        if not row['suppressed']:
            continue
        ident, seen = row['related_message_id'], {row['id']}
        while ident in byid and byid[ident]['suppressed']:
            if ident in seen:
                raise ValueError('Repeat cycle')
            seen.add(ident); ident = byid[ident]['related_message_id']
        assert rules.order(history[ident]) < rules.order(history[row['id']])
        row['repeat_root_id'] = ident
        if history[ident]['publication_time'] < inputs.get('start_utc', START):
            preperiod[ident] = history[ident]
        elif ident not in kept:
            kept[ident] = {**history[ident], 'model': api.MODEL, 'requested_provider': api.PROVIDER,
                'pipeline_version': version, 'processing_source': 'earlier_repeat_representative',
                'represented_target_id': row['id'], 'relevance_inferred_from_validated_repeat': True,
                'classification_available_at_utc': row['classification_available_at_utc'],
                'context_cutoff_utc': row['context_cutoff_utc'], 'dedup_review_required': False}
    return records, sorted(kept.values(), key=rules.order), list(preperiod.values())


def rolling_state(rows, before, topics=None, allow_reactions=False):
    eligible = [r for r in rows if r['publication_time'] < before and r['strength'] in ('high','medium')
                and r['topic'] != 'none' and r['novelty'] in ('new','update') and
                (r['role'] == 'fact' or allow_reactions and r.get('impact_kind')=='market_reaction' and r['role']=='attribution')]
    result = []
    for topic in topics or ['ai_returns','inflation_rates','energy_geopolitics','china_trade_competition','new_driver']:
        result.extend([r for r in eligible if r['topic'] == topic][-2:])
    result.sort(key=rules.order)
    state, aliases = [], {}
    for i, row in enumerate(result):
        alias = f'w{i}'; aliases[alias] = row['id']
        state.append({'id': alias, **{k: row[k] for k in ('publication_time','topic','direction','relation','reason','claim_status')},
                      **({'impact_kind':row['impact_kind']} if 'impact_kind' in row else {})})
    return state, aliases


def run(root, key, inputs=None, config=None, version=VERSION):
    root.mkdir(parents=True, exist_ok=True)
    inputs = freeze(root) if inputs is None else inputs
    recipe = {'version': version, 'model': api.MODEL, 'provider': api.PROVIDER_OPTIONS,
              'input_hash': digest(inputs), 'dedup_prompt': rules.DEDUP_PROMPT, 'judge_prompt': config['prompt'] if config else JUDGE_PROMPT,
              'batch_size': 20, 'workers': 4, 'judge_wave_size': 80,
              'temperature': 0, 'seed': 42, 'reasoning_enabled': False,
              'deduplication_rules_changed': False,
              'context_policy': 'Frozen preweek worldview plus own earlier raw records and two latest earlier factual updates per topic from completed waves.'}
    if (root/'recipe.json').exists() and load(root/'recipe.json') != recipe:
        raise ValueError('Frozen replay differs; choose new output directory')
    save(root/'inputs.json',inputs)
    save(root/'recipe.json', recipe)
    if (config or {}).get('transport_policy'):save(root/'transport_policy.json',config['transport_policy'])
    started = time.monotonic(); index = RetrievalIndex(inputs['history'])
    dedup_targets, mappings = [], {}
    for i, source in enumerate(inputs['selected']):
        if source['id'] in inputs['exact_earlier']:
            continue
        priors = index.retrieve(source)
        assert all(rules.order(p) < rules.order(source) for p in priors)
        mappings[i] = {j:p['id'] for j,p in enumerate(priors)}
        dedup_targets.append({'id': i, 'publication_time': source['publication_time'], 'text': source['text'],
            'earlier': [{'id': j, 'publication_time': p['publication_time'], 'text': p['text']} for j,p in enumerate(priors)]})
    rules.write_rows(root/'dedup_inputs.jsonl', dedup_targets)
    history = {r['id']:r for r in inputs['history']}
    with ProcessPoolExecutor(max_workers=4, mp_context=multiprocessing.get_context('spawn')) as pool:
        t0 = time.monotonic()
        outputs = run_batches(pool, root/'dedup', key, 'dedup', [{'messages':dedup_targets[i:i+20]} for i in range(0,len(dedup_targets),20)])
        dedup_seconds = time.monotonic()-t0
        rows, retained, preperiod = dedup_export(inputs, {r['id']:r for r in outputs}, mappings,version)
        rules.write_rows(root/'dedup_decisions.jsonl', rows)
        rules.write_rows(root/'deduplicated.jsonl', retained)
        rules.write_rows(root/'preperiod_references.jsonl', preperiod)
        print(json.dumps({'dedup_complete':True,'input':len(rows),'suppressed':sum(r['suppressed'] for r in rows),
                          'retained_for_judge':len(retained),'pending_retained':sum(r['dedup_review_required'] for r in rows)}),flush=True)
        judged, judge_inputs, all_judge_aliases = [], [], {}
        t0 = time.monotonic()
        for wave_start in range(0,len(retained),80):
            wave = retained[wave_start:wave_start+80]
            state, state_aliases = rolling_state(judged, wave[0]['publication_time'],
                 [*config['topics'],'new_driver'] if config else None, bool(config))
            targets, alias_maps = [], {}
            for j, source in enumerate(wave, wave_start):
                priors = index.retrieve(source)
                assert all(rules.order(p) < rules.order(source) for p in priors)
                aliases = {f'p{k}': p['id'] for k,p in enumerate(priors)}
                alias_maps[str(j)] = {**aliases, **state_aliases}
                targets.append({'id':str(j),'publication_time':source['publication_time'],'text':source['text'],
                    'earlier':[{'id':f'p{k}','publication_time':p['publication_time'],'text':p['text']} for k,p in enumerate(priors)]})
            payloads = [{'worldview':inputs['opening'],'earlier_evidence_updates':state,
                         'state_evidence_cutoff_exclusive_utc':wave[0]['publication_time'],'targets':targets[i:i+20]}
                        for i in range(0,len(targets),20)]
            judge_inputs.extend(payloads); save(root/'judge_payloads.json', judge_inputs)
            all_judge_aliases.update(alias_maps); save(root/'judge_aliases.json',all_judge_aliases)
            responses = run_batches(pool, root/'judge', key, 'judge', payloads, wave_start//20,config)
            byindex = {r['id']:r for r in responses}
            for j, source in enumerate(wave,wave_start):
                response = byindex[str(j)]; decision = response['result']
                verdict = decision or {'strength':'pending','direction':'unclear','topic':'none','relation':'uncertain',
                                      'role':'unclear','novelty':'unknown','claim_status':'unclear',
                                      'reason':response['error'],'evidence':'','prior_ids':[],
                                      **({'impact_kind':'uncertain'} if config else {})}
                prior_ids = [alias_maps[str(j)][a] for a in verdict['prior_ids']]
                judged.append({**source, **{k:v for k,v in verdict.items() if k != 'id'},
                    'prior_ids':prior_ids,'model':api.MODEL,'requested_provider':api.PROVIDER,
                    'prompt_version':version,'classification_available_at_utc':response['validation_available_at_utc'],
                    'model_response_available_at_utc':response['available_at_utc'],
                    'classification_context_cutoff_utc':max(source.get('context_cutoff_utc',source['publication_time']),response['context_cutoff_utc']),
                    'worldview_as_of_utc':inputs['opening'].get('state_as_of_utc',START),'processing_status':'completed' if decision else 'processing_failed',
                    'event_id':'nq-fp8:'+source['id'],'event_link_provisional':True,
                    'validation_error':response['error']})
            rules.write_rows(root/'decisions.jsonl', judged)
            print(json.dumps({'judge_progress':len(judged),'total':len(retained),
                              'high':sum(r['strength']=='high' for r in judged),'pending':sum(r['strength']=='pending' for r in judged)}),flush=True)
        judge_seconds = time.monotonic()-t0
    export(root, inputs, rows, retained, preperiod, judged, dedup_seconds, judge_seconds, time.monotonic()-started,version)


def export(root, inputs, dedup, retained, preperiod, judged, dedup_seconds, judge_seconds, wall_seconds,version=VERSION):
    high = [r for r in judged if r['strength']=='high']
    rules.write_rows(root/'high_impact.jsonl', high)
    rules.write_rows(root/'pending.jsonl', [r for r in judged if r['strength']=='pending'])
    rules.write_rows(root/'non_high.jsonl', [r for r in judged if r['strength'] not in ('high','pending')])
    rules.write_rows(root/'upstream_pending.jsonl', inputs['upstream_pending'])
    changes = [{k:r[k] for k in ('id','publication_time','topic','strength','direction','relation','reason','claim_status','prior_ids')}
               | ({'impact_kind':r['impact_kind']} if 'impact_kind' in r else {})
               for r in judged if r['strength'] in ('high','medium') and
               (r['role']=='fact' or r.get('impact_kind')=='market_reaction' and r['role']=='attribution')
               and r['novelty'] in ('new','update') and r['topic']!='none']
    save(root/'worldview_changes.json', changes)
    start, end = inputs.get('start_utc', START), inputs.get('end_exclusive_utc', END)
    save(root/'closing_state.json', {'state_as_of_utc':end,'opening':inputs['opening'],'evidence_updates':changes,
         'topic_balances':{t['id']:dict(Counter(r['relation'] for r in changes if r['topic']==t['id'])) for t in inputs['opening']['topics']},
         'policy':'Chronological support/challenge ledger, not a net forecast or proven price causation. Contradictory evidence remains visible.'})
    hours = []
    duration = (datetime.fromisoformat(end)-datetime.fromisoformat(start)).total_seconds()
    for n in range(int((duration+3599)//3600)):
        prefix=(datetime.fromisoformat(start)+timedelta(hours=n)).strftime('%Y-%m-%dT%H')
        hh=[r for r in high if r['publication_time'].startswith(prefix)]
        pending=[r['id'] for r in judged if r['strength']=='pending' and r['publication_time'].startswith(prefix)]
        upstream=[r['id'] for r in inputs['upstream_pending'] if r['publication_time'].startswith(prefix)]
        dedup_pending=[r['id'] for r in dedup if r['dedup_review_required'] and r['publication_time'].startswith(prefix)]
        hours.append({'hour_start_utc':prefix+':00:00Z','status':'high_impact' if hh else 'pending_review' if pending or upstream or dedup_pending else 'no_high_impact_detected',
                      **{f'high_{d}_ids':[r['id'] for r in hh if r['direction']==d] for d in ('positive','negative','mixed','unclear')},
                      'judge_pending_ids':pending,'upstream_pending_ids':upstream,'dedup_pending_ids':dedup_pending,
                      'scope':f"Selected {len(inputs['selected'])} candidates only; no-high does not establish absence of market-moving news elsewhere."})
    save(root/'hours.json',hours)
    preservation=load(Path('research/reviews/nq/nq_significance_pilot40_v1/preservation.json'))
    changed=[p for p,h in preservation.items() if not Path(p).exists() or hashlib.sha256(Path(p).read_bytes()).hexdigest()!=h]
    save(root/'preservation_check.json',{'checked':len(preservation),'changed':changed})
    costs={stage:api.costs(root/stage) for stage in ('dedup','judge')}
    streams={}
    for stage in ('dedup','judge'):
        ledger=[load(p) for p in (root/stage).glob('batches/*/requests/*.json')]
        active=peak=0
        for _,delta in sorted([(r['started_at_utc'],1) for r in ledger]+[(r['available_at_utc'],-1) for r in ledger]):
            active+=delta;peak=max(peak,active)
        streams[stage]={'requests_per_pid':dict(Counter(r['worker_pid'] for r in ledger)),'peak_concurrent_requests':peak}
    save(root/'parallel_evidence.json',streams)
    summary={'version':version,'model':api.MODEL,'provider':api.PROVIDER,'batch_size':20,'workers':4,
        'topic_candidates':len(dedup),'dedup_model_inputs':sum(r['processing_source']=='deepseek_fp8' for r in dedup),
        'dedup_counts':dict(Counter(r['novelty'] for r in dedup)), 'suppressed_repeats':sum(r['suppressed'] for r in dedup),
        'retained_targets':sum(not r['suppressed'] for r in dedup),
        'earlier_representatives_added':sum(r.get('processing_source')=='earlier_repeat_representative' for r in retained),
        'preperiod_references':len(preperiod),'dedup_pending_retained':sum(r['dedup_review_required'] for r in dedup),
        'worldview_judged':len(judged),'strength_counts':dict(Counter(r['strength'] for r in judged)),
        'high_direction_counts':dict(Counter(r['direction'] for r in high)),
        'judge_processing_failures':sum(r['processing_status']=='processing_failed' for r in judged),
        'upstream_topic_pending_not_judged':len(inputs['upstream_pending']),
        'hour_status_counts':dict(Counter(h['status'] for h in hours)), 'costs':costs,
        'reported_new_cost_usd':sum(c['reported_cost_usd'] for c in costs.values()),
        'unknown_charge_reserve_usd':sum(c['unknown_charge_reserve_usd'] for c in costs.values()),
        'dedup_wall_seconds':dedup_seconds,'judge_wall_seconds':judge_seconds,'total_wall_seconds':wall_seconds,
        'completed_at_utc':api.now(),'Telegram_requests':0,'database_writes':0,'Oil_recalculated':False,'MCP_restarted':False,
        'limitations':['Reconstructed preweek worldview; peers within batches are visible. Not a lookahead-free historical simulation.',
          'Up to three earlier raw candidates; unmatched is not proven first publication.',
          'Exact and semantic dedup rules are unchanged, including cross-day identical-wording risk.',
          'High is model-assessed potential NQ impact, not a measured price response or trading recommendation.',
          'High headline count includes distinct updates/components, not independent market shocks.']}
    save(root/'summary.json',summary)
    lines=[f'# NQ DeepSeek FP8: deduplication and worldview, {start} to {end} exclusive','',
        f"{len(inputs['selected'])} topic candidates → {summary['retained_targets']} retained targets + {summary['earlier_representatives_added']} earlier representatives → {len(judged)} worldview judgments → {len(high)} high-impact headlines.",'',
        f"Strengths: {summary['strength_counts']}. High directions: {summary['high_direction_counts']}.",
        f"New reported cost: ${summary['reported_new_cost_usd']:.6f}; elapsed {wall_seconds:.1f} seconds.",'',
        '## High-impact examples','']
    for direction in ('positive','negative','mixed','unclear'):
        lines.extend([f'### {direction}', ''])
        examples=[r for r in high if r['direction']==direction]
        for row in examples:
            lines.append(f"- **{row['publication_time']}** [{row['id'].split(':')[-1]}]({row['permalink']}): {row['text'].replace(chr(10),' ')} — {row['reason']} (claim: {row['claim_status']}; {row['relation']} {row['topic']}).")
    lines+=['','## Scope and files','',
        f"All high headlines are in `high_impact.jsonl`; all judgments in `decisions.jsonl`; duplicate lineage in `dedup_decisions.jsonl`; pending is explicit in `pending.jsonl`. Upstream {len(inputs['upstream_pending'])} unresolved topic candidates are preserved separately and not judged.",
        'The period hours.json returns high-impact IDs or explicit no-high/pending status. worldview_changes.json and closing_state.json preserve earlier support/challenge evidence; no forced net forecast.',
        'Requests are pinned to inference-net/fp8, with four independent process streams. `parallel_evidence.json` records process IDs and measured overlap.',
        *summary['limitations'],f"Protected cached files checked: {len(preservation)}; changed: {changed}."]
    (root/'report.md').write_text('\n'.join(lines)+'\n',encoding='utf8')
    print(json.dumps(summary,indent=2),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--key-file',type=Path,required=True)
    args=parser.parse_args();run(args.output,args.key_file)
