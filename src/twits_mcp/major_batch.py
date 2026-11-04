"""Finite per-instrument major-news pilot; read-only news cache, isolated ledger.

No service lifecycle management. Oil never runs through this workflow.
"""
from __future__ import annotations

import argparse
import asyncio
import copy
import json
import re
import time
import urllib.error
import urllib.request
from .llm_transport import gated_urlopen
from collections import Counter
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

from .major_profiles import BATCH_VERSION, COMMON_VERSION, ITEM_SCHEMA, NORMALIZED_SCHEMA, apply_asset_policy, profile_for
from .oil_batch_benchmark import ExperimentStore, order
from .oil_major import MODEL, JudgeConfig, RequestBudget, digest, validate_result
from .oil_major_pilot import cached_messages
from .storage import parse_utc, utc_iso
from .sync import parse_datetime

WORKFLOW_VERSION = "asset-major-workflow-v4"
VALIDATION_VERSION = "asset-major-validation-v4.3"
MAX_PRIOR = 24
MAX_CONTEXT_CHARS = 20000


def atomic_json(path, value):
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf8")
    temp.replace(path)


def protected_text(text):
    """Strip URLs and observed index/asset price clauses; retain stated causes."""
    text = re.sub(r"https?://\S+", "", text)
    pattern = re.compile(r"\b(?:nasdaq(?:[- ]100)?|nq(?: futures)?|s&p(?: 500)?|dow|bitcoin|btc|gold)\b.{0,20}\b(?:rose|fell|rises|falls|surged|slumped|jumped|dropped|gained|lost|up|down)\b", re.I)
    result = []
    for line in re.split(r"\n|;", text):
        # These are outcome observations, not new releases/decisions. Leave
        # credit-default spreads untouched: they may describe funding stress.
        reaction = re.compile(r"\b(?:traders?.{0,45}(?:bets?|pric)|(?:kalshi|polymarket).{0,60}(?:pric|odds)|(?:fed|rate[- ]hike).{0,25}odds.{0,30}(?:jump|rise|explode|surge)|(?:treasury|treasuries|bond).{0,25}yield.{0,30}(?:rise|fall|up|down|jump|drop))", re.I)
        if reaction.search(line) and not re.search(r"actual|\bcpi\b|\bppi\b|payroll|announc|orders?",line,re.I):
            continue
        match = pattern.search(line)
        if match:
            cause = re.search(r"\b(?:after|because|following|due to|amid)\b\s+(.+)", line[match.end():], re.I)
            line = line[:match.start()] + (cause[1] if cause else "")
        if line.strip() and set(re.findall(r"[a-z]+",line.casefold()))-{"the","and","as","while"}:
            result.append(line.strip())
    return "\n".join(result)


def context_families(text, instrument):
    found = []
    for label, pattern in (
        ("cpi", r"\bcpi\b|consumer price index"),
        ("ppi", r"\bppi\b|producer price"),
        ("pce", r"\bpce\b|personal consumption expenditures"),
        ("retail", r"retail sales|control group"),
        ("jobs", r"payroll|unemployment|jobless|employment report"),
        ("beige_book",r"beige book"),
        ("gdp", r"\bgdp\b"), ("fed", r"\bfed\b|fomc|powell"),
        ("apple",r"\bapple\b|\baapl\b"),
        ("microsoft",r"microsoft|\bmsft\b|\bazure\b"),
        ("anthropic",r"anthropic|blackstone.{0,40}(?:chip|debt)"),
        ("asml",r"\basml\b"), ("tsmc",r"\btsmc\b|\btsm\b"),
        ("netflix",r"netflix|\bnflx\b"), ("amazon",r"amazon|\bamzn\b"),
        ("google",r"google|alphabet|\bgoogl?\b"),
        ("cloud_credit", r"coreweave|oracle|cloud.{0,30}(?:credit|debt|financ)"),
        ("chips", r"nvidia|semiconductor|chip.{0,30}(?:export|restrict)")):
        if re.search(pattern, text, re.I):
            found.append(f"{instrument}:{label}")
    return found or [f"{instrument}:other"]


def context_family(text, instrument):
    return context_families(text,instrument)[0]


def prepare(messages, start, end, instrument):
    history, updates = [], []
    for message in sorted(messages, key=order):
        at = parse_utc(message["ts"])
        history = [p for p in history if at-parse_utc(p["ts"]) <= timedelta(hours=72)]
        text = protected_text(message["text"])
        families = context_families(text, instrument)
        family = families[0]
        words = set(re.findall(r"\w+", text.casefold()))-{"the","a","an","of","to","in","on","as","is","and","for","with","says","said","us","u","s"}
        useful_families = set(families)-{f"{instrument}:other"}
        candidates = [p for p in history if p['judge_text'] and (useful_families & set(p['context_families'])
                      or len(words & p["_words"]) >= max(3,int(len(words)*.4)))]
        def score(p):
            return (p['judge_text']==text, p['ts'][:10]==message['ts'][:10],
                len(words & p['_words'])/max(1,len(words|p['_words'])),parse_utc(p['ts']))
        ranked=sorted(candidates,key=score,reverse=True)
        selected=[]
        # Compilations must retrieve all constituent release families, rather
        # than become 'jobs' and lose their earlier PPI/retail prints.
        for topic in families:
            selected.extend(p for p in [p for p in ranked if topic in p['context_families']][:2] if p not in selected)
        for p in ranked:
            if len(selected)>=MAX_PRIOR:
                break
            if p not in selected and not any(p['judge_text']==q['judge_text'] for q in selected):
                selected.append(p)
        selected=sorted(selected[:MAX_PRIOR],key=order)
        prior, remaining = [], MAX_CONTEXT_CHARS
        for p in selected:
            if len(p["judge_text"]) <= remaining:
                prior.append({"id":p["id"], "ts":p["ts"], "text":p["judge_text"]})
                remaining -= len(p["judge_text"])
        repeat = next((p for p in reversed(history) if text and p["judge_text"] == text), None)
        row = {**message, "judge_text":text, "context_family":family,"context_families":families, "_words":words}
        if start <= at <= end:
            updates.append({"message":{k:v for k,v in row.items() if k!="_words"},
                "prior":prior, "context_truncated":len(prior)!=len(candidates),
                "repeat_of":repeat["id"] if repeat else None})
        history.append(row)
    return updates


def payload_for(group, instrument):
    pool, targets = {}, []
    for position,update in enumerate(group):
        m=update["message"]
        current={"id":m["id"],"ts":m["ts"],"text":m["judge_text"]}
        assert all(order(p)<order(current) for p in update["prior"])
        for p in [current,*update["prior"]]:
            entry={key:p[key] for key in ('id','ts','text')}
            if p["id"] in pool and pool[p["id"]]!=entry:
                raise ValueError("Conflicting cached headline")
            pool[p["id"]]=entry
        targets.append({"id":m["id"],"result_key":f"T{position+1:02}","as_of":m["ts"],
            "allowed_prior_ids":[p["id"] for p in update["prior"]],
            "context_truncated":update["context_truncated"]})
    messages=sorted(pool.values(),key=order)
    keys={m['id']:f"P{i+1:03}" for i,m in enumerate(messages)}
    for message in messages:
        message['pool_key']=keys[message['id']]
    for target in targets:
        target['allowed_prior_keys']=[keys[key] for key in target['allowed_prior_ids']]
    return {"instrument":instrument,"context_hours":72,"targets":targets,
        "message_pool":messages}


def batch_schema(count, pool_keys=None):
    schema = {"type":"object","additionalProperties":False,"required":["results"],
        "properties":{"results":{"type":"array","minItems":count,"maxItems":count,
            "items":{"type":"object","additionalProperties":False,
                "properties":{"id":{"type":"string","enum":[f"T{i+1:02}" for i in range(count)]},**copy.deepcopy(ITEM_SCHEMA["properties"])},
                "required":["id",*ITEM_SCHEMA["required"]]}}}}
    if pool_keys:
        schema['properties']['results']['items']['properties']['prior_refs']['items']['enum']=pool_keys
    return schema


def numeric_facts(text):
    """Compare literal reported quantities without guessing units/conversions."""
    text=re.sub(r'(?<=\d)[\-–—](?=\d)',' ',text)
    values=set()
    for value in re.findall(r'(?<![\w.])[+-]?(?:\d[\d,]*(?:\.\d+)?|\.\d+)',text):
        try:
            values.add(Decimal(value.replace(',','')))
        except InvalidOperation:
            pass
    for word,value in {'one':1,'two':2,'three':3,'four':4,'five':5,'six':6,'seven':7,'eight':8,'nine':9,'ten':10,'eleven':11,'twelve':12}.items():
        if re.search(r'\b'+word+r'\b',text,re.I):
            values.add(Decimal(value))
    return values


def restore_verbatim_span(quote,current):
    """Recover exact original spelling only for the same ordered word/number tokens.

    Signs, units and comparisons remain significant; never repair paraphrases.
    """
    token=re.compile(r'\d+(?:[.,]\d+)*|[+\-−–—<>=%$€£¥]|[^\W\d_]+',re.UNICODE)
    def parts(text):
        return [(m.group().casefold().replace('−','-').replace('–','-').replace('—','-'),m.start(),m.end()) for m in token.finditer(text)]
    target=parts(quote);source=parts(current)
    if len(target)<3:
        return None
    wanted=[p[0] for p in target]
    for i in range(len(source)-len(target)+1):
        if [p[0] for p in source[i:i+len(target)]]==wanted:
            span=current[source[i][1]:source[i+len(target)-1][2]]
            if len(span)<=250:
                return span
    return None


def validate_batch(raw, payload):
    expected={t["id"] for t in payload["targets"]}
    texts={p["id"]:p["text"] for p in payload["message_pool"]}
    if not isinstance(raw,dict) or set(raw)!={"results"} or not isinstance(raw["results"],list):
        return {},{key:"invalid_batch_envelope" for key in expected}
    rows=raw["results"]
    aliases={t["result_key"]:t["id"] for t in payload["targets"] if t.get("result_key")}
    rows=[{**r,"id":aliases.get(r.get("id"),r.get("id"))} if isinstance(r,dict) and isinstance(r.get("id"),str) else r for r in rows]
    # A malformed/unexpected row must not erase valid judgments for other
    # requested IDs. Never repair or map a short/foreign ID to a target.
    rows=[r for r in rows if isinstance(r,dict) and isinstance(r.get("id"),str) and r["id"] in expected]
    counts=Counter(r["id"] for r in rows)
    valid,errors={},{}
    for key in expected:
        if counts[key]!=1:
            errors[key]="missing_or_duplicate_id"
            continue
        row=next(r for r in rows if r["id"]==key)
        try:
            raw={k:v for k,v in row.items() if k!='id'}
            if set(raw)!=set(ITEM_SCHEMA['required']):
                raise ValueError('judge response has incorrect fields')
            consequence={'material':True,'not_material':False,'unclear':None}
            specificity={'specific':True,'generic':False,'incomplete':None}
            if raw['consequence'] not in consequence or raw['specificity'] not in specificity:
                raise ValueError('invalid categorical test assessment')
            refs=raw['prior_refs']
            target=next(t for t in payload['targets'] if t['id']==key)
            raw_refs=copy.deepcopy(refs)
            source_keys={p['id']:p['pool_key'] for p in payload['message_pool']}
            target_aliases={t['result_key']:t['id'] for t in payload['targets']}
            if isinstance(refs,list):
                # Resolve only explicit request aliases or complete original
                # IDs, never numeric suffixes or guessed partial identities.
                refs=[source_keys.get(target_aliases.get(ref,ref),ref) if isinstance(ref,str) else ref for ref in refs]
            self_key=next(p['pool_key'] for p in payload['message_pool'] if p['id']==key)
            # Some models cite both sides of a comparison. The current target
            # can never count as prior evidence. Remove ONLY its explicit key;
            # still reject all future/foreign/disallowed references and require
            # a real earlier reference for updates/repeats.
            if isinstance(refs,list):
                refs=[ref for ref in refs if ref!=self_key]
            if not isinstance(refs,list) or len(refs)>4 or any(not isinstance(ref,str) or ref not in target['allowed_prior_keys'] for ref in refs) or len(set(refs))!=len(refs):
                raise ValueError('novelty references must identify allowed earlier headlines')
            novelty=raw['novelty']
            unresolved_novelty=False
            if novelty in ('meaningful_update','repeat') and not refs:
                if raw['consequence']=='not_material' or raw['specificity']=='generic':
                    # A failed independent materiality/specificity test remains
                    # minor, but do not pretend its unsupported novelty is known.
                    novelty='unclear'
                    unresolved_novelty=True
                else:
                    raise ValueError('update/repeat lacks a supplied prior reference')
            comparison=raw['comparison']
            comparison_missing=not isinstance(comparison,str) or not comparison.strip()
            if comparison_missing:
                if raw['consequence']=='not_material' or raw['specificity']=='generic':
                    comparison='No comparison supplied; materiality/specificity independently fails.'
                else:
                    raise ValueError('missing novelty comparison')
            base={k:v for k,v in raw.items() if k not in ('prior_refs','comparison')}
            base.update(consequence=consequence[raw['consequence']],specificity=specificity[raw['specificity']],novelty=novelty)
            restored=None
            if isinstance(base.get('evidence'),str) and base['evidence'] and base['evidence'] not in texts[key]:
                restored=restore_verbatim_span(base['evidence'],texts[key])
                if restored:
                    base['evidence']=restored
            normalized=validate_result(base,texts[key],schema=NORMALIZED_SCHEMA)
            placeholder=(bool(re.search(r'\b(?:report|beige book|debt buyback)\b',texts[key],re.I))
                and len(texts[key].split())<=12 and not re.search(r'\d+(?:\.\d+)?%',texts[key]))
            if (raw['specificity']=='incomplete' and texts[key].strip() and normalized['major'] is False
                and (raw['update_type']=='unclear' or raw['novelty']=='unclear' or placeholder)):
                normalized={**normalized,'decision_resolution_override':{
                    'rule':'incomplete_source_pending','original_judgment':copy.deepcopy(normalized)},
                    'major':None,'consequence':None}
            lookup={p['pool_key']:p['id'] for p in payload['message_pool']}
            year={Decimal(parse_utc(target['as_of']).year)}
            if numeric_facts(raw['new_information'])-numeric_facts(texts[key])-year:
                raise ValueError('new_information contains a quantity absent from current text')
            allowed_text='\n'.join(p['text'] for p in payload['message_pool'] if p['id'] in target['allowed_prior_ids'])
            if numeric_facts(raw['reason'])-numeric_facts(texts[key]+'\n'+allowed_text)-year:
                raise ValueError('reason contains a quantity absent from current/allowed earlier text')
            valid[key]={**normalized,'consequence_assessment':raw['consequence'],
                'specificity_assessment':raw['specificity'],'comparison':comparison[:300],
                'comparison_full':raw['comparison'],'comparison_truncated':len(comparison)>300,'prior_refs':refs,
                'comparison_missing':comparison_missing,'raw_prior_refs':raw_refs,
                'self_reference_removed':isinstance(raw_refs,list) and len(raw_refs)>len(refs),
                'reference_alias_normalized':raw_refs!=refs,
                'raw_novelty':raw['novelty'],'novelty_unresolved':unresolved_novelty,
                'evidence_original':raw['evidence'],'evidence_token_restored':bool(restored),
                'prior_reference_role':'novelty_evidence' if novelty in ('repeat','meaningful_update') else 'background',
                'related_prior_ids':[lookup[ref] for ref in refs]}
        except (ValueError,TypeError,KeyError) as exc:
            errors[key]=str(exc) if isinstance(exc,ValueError) else "invalid_result"
    return valid,errors


class AssetBatchJudge:
    def __init__(self, profile, root, config, transport=None):
        self.profile,self.config=profile,config
        self.store=ExperimentStore(root/"batch20.sqlite3")
        self.transport=transport or self.complete
        self.budget=RequestBudget(config)
        self.semaphore=asyncio.Semaphore(config.concurrency)
        self.prompt_hash=digest({"system":profile.system,"schema":ITEM_SCHEMA,"model":MODEL,
            "common_version":COMMON_VERSION,"batch_version":BATCH_VERSION,"profile_version":profile.version,
            "workflow_version":WORKFLOW_VERSION,
            "temperature":0,"seed":42,"reasoning_enabled":False})
        # A resumed run shares the original budget, including unknown-charge failures.
        for row in self.store.ledger():
            self.budget.calls+=1
            if row.get("cost") is not None:
                self.budget.cost+=float(row["cost"])
            else:
                self.budget.reserved+=float(row.get("reserved_upper_usd",config.max_cost))
        self.new_calls=0
        self.new_cost=0.0
        self.cache_hits=0
        self.repair_errors=False

    def recover_saved_rows(self, updates):
        """Reuse valid retry rows when a failed-row subset has changed.

        Match the full prompt and each target's exact earlier context; never
        use a judgment from another recipe or silently choose a disagreement.
        """
        def fingerprint(payload,target):
            pool={p['id']:p for p in payload['message_pool']}
            keys=[target['id'],*target['allowed_prior_ids']]
            return digest({'prompt_hash':self.prompt_hash,'target':target['id'],'as_of':target['as_of'],
                'context_truncated':target['context_truncated'],
                'messages':[{k:pool[identity][k] for k in ('id','ts','text')} for identity in keys]})
        desired={}
        for u in updates:
            p=payload_for([u],self.profile.instrument)
            desired[fingerprint(p,p['targets'][0])]=u['message']['id']
        found={}
        with self.store.connect() as db:
            attempts=db.execute('SELECT request_key,request_json,response_json,usage_json FROM batch_attempts WHERE error IS NULL ORDER BY attempt_id').fetchall()
        for request_key,encoded,response,encoded_usage in attempts:
            payload=json.loads(encoded)
            payload.pop('_billing_phase',None)
            tokens=min(12000,512+len(payload['targets'])*500)
            expected=digest({'payload':payload,'prompt_hash':self.prompt_hash,'max_tokens':tokens,
                'schema':batch_schema(len(payload['targets']),[p['pool_key'] for p in payload['message_pool']])})
            if expected!=request_key:
                continue
            valid,_=validate_batch(json.loads(response),payload)
            usage=json.loads(encoded_usage)
            cutoff=max((p['ts'] for p in payload['message_pool']),key=parse_utc)
            for target in payload['targets']:
                key=fingerprint(payload,target)
                if key in desired and target['id'] in valid:
                    current=next(p['text'] for p in payload['message_pool'] if p['id']==target['id'])
                    result=apply_asset_policy(self.profile,valid[target['id']],current)
                    found.setdefault(desired[key],[]).append((result,request_key,usage,cutoff))
        recovered={}
        for identity,candidates in found.items():
            if len({(r['major'],r['novelty']) for r,_,_,_ in candidates})!=1:
                continue
            result,key,usage,cutoff=candidates[0]
            recovered[identity]={**result,'recovered_from_saved_row':True,'recovered_request_key':key,
                'classification_available_at':usage.get('classification_completed_at'),
                'classification_context_cutoff':cutoff}
        return recovered

    def complete(self,payload,max_tokens):
        try:
            key=self.config.key_file.read_text(encoding="utf-8-sig").strip()
        except (OSError,AttributeError):
            raise RuntimeError("Private OpenRouter key file unavailable") from None
        if not key or "\n" in key or "\r" in key:
            raise RuntimeError("Invalid private key file")
        body={"model":MODEL,"temperature":0,"seed":42,"reasoning":{"enabled":False},
            "max_tokens":max_tokens,"provider":{"require_parameters":True},
            "messages":[{"role":"system","content":self.profile.system},
                {"role":"user","content":json.dumps(payload,ensure_ascii=False)}],
            "response_format":{"type":"json_schema","json_schema":{"name":"asset_major_batch",
                "strict":True,"schema":batch_schema(len(payload["targets"]),[p['pool_key'] for p in payload['message_pool']])}}}
        request=urllib.request.Request("https://openrouter.ai/api/v1/chat/completions",
            data=json.dumps(body).encode(),headers={"Authorization":"Bearer "+key,
                "Content-Type":"application/json","X-OpenRouter-Title":"Asset Major Pilot"})
        try:
            with gated_urlopen(request,timeout=90) as response:
                data=json.load(response)
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f"OpenRouter HTTP {exc.code}") from None
        except Exception:
            raise RuntimeError("OpenRouter transport failed; charge unknown") from None
        usage={**data.get("usage",{}),"response_model":data.get("model"),
            "response_provider":data.get("provider"),"generation_id":data.get("id")}
        try:
            choice=data["choices"][0]
            raw=json.loads(choice["message"]["content"]) if choice["finish_reason"]=="stop" else None
        except (KeyError,IndexError,TypeError,ValueError):
            raw=None
        return raw,usage

    async def call(self,group,phase,repair_feedback=None):
        payload=payload_for(group,self.profile.instrument)
        payload["request_phase"]=phase
        if repair_feedback:
            payload['validation_feedback']={target['result_key']:repair_feedback[target['id']] for target in payload['targets']}
            payload['repair_instruction']=("Re-evaluate these failed rows under the SAME rubric. Correct only grounded target facts. "
                "Evidence must be a short exact substring of current text. Copy literal current quantities; do not invent consensus or convert units. "
                "Prior refs must be ONLY allowed_prior_keys, never the current pool_key or another target's key. "
                "A genuinely new claim can use new and []; do not invent a prior. Keep incomplete facts pending.")
        max_tokens=min(12000,512+len(group)*500)
        response_schema=batch_schema(len(group),[p['pool_key'] for p in payload['message_pool']])
        key=digest({"payload":payload,"prompt_hash":self.prompt_hash,"max_tokens":max_tokens,
            "schema":response_schema})
        cached=self.store.get(key)
        if cached:
            raw,usage=cached
            self.cache_hits+=1
        else:
            if self.config.max_calls==0:
                return {},{u['message']['id']:'cache_miss_new_calls_disabled' for u in group},key,{}
            async with self.semaphore:
                # Conservative byte-based reservation, not a price quote. Actual cost comes from usage.
                upper=(len(self.profile.system.encode())+len(json.dumps(payload).encode())+
                       len(json.dumps(response_schema))+512)*.00000035+max_tokens*.0000015
                try:
                    self.budget.reserve(upper)
                except RuntimeError as exc:
                    return {},{u["message"]["id"]:str(exc) for u in group},key,{}
                started=datetime.now(timezone.utc).isoformat()
                clock=time.monotonic()
                self.new_calls+=1
                try:
                    raw,usage=await asyncio.to_thread(self.transport,payload,max_tokens)
                    cost=usage.get("cost")
                    metered=cost is not None
                    accounted=float(cost) if metered else upper
                    self.budget.reserved=max(0.0,self.budget.reserved-upper)
                    self.budget.cost+=accounted
                    self.new_cost+=accounted
                    usage={**usage,"cost":accounted,"cost_basis":"reported" if metered else "reserved_upper_bound",
                        "request_started_at":started,"classification_completed_at":datetime.now(timezone.utc).isoformat(),
                        "elapsed_seconds":round(time.monotonic()-clock,3)}
                    self.store.save(key,{**payload,"_billing_phase":phase},raw,usage)
                except Exception as exc:
                    self.store.save(key,{**payload,"_billing_phase":phase},None,
                        {"reserved_upper_usd":upper,"request_started_at":started},"request_failed_charge_unknown")
                    return {},{u["message"]["id"]:"request_failed_charge_unknown" for u in group},key,{}
        valid,errors=validate_batch(raw,payload)
        current={p["id"]:p["text"] for p in payload["message_pool"]}
        valid={identity:apply_asset_policy(self.profile,result,current[identity]) for identity,result in valid.items()}
        return valid,errors,key,usage


async def classify(updates,judge):
    candidates=[u for u in updates if not u["repeat_of"]]
    results={}
    async def group_run(group,index):
        cutoff=max((p["ts"] for p in payload_for(group,judge.profile.instrument)["message_pool"]),key=parse_utc)
        valid,errors,key,usage=await judge.call(group,"primary")
        attempts={u["message"]["id"]:[key] for u in group}
        available={identity:usage.get("classification_completed_at") for identity in valid}
        if errors:
            initial_errors=dict(errors)
            retry=[u for u in group if u["message"]["id"] in errors]
            recovered,remaining,retry_key,retry_usage=await judge.call(retry,"retry")
            for u in retry:
                attempts[u["message"]["id"]].append(retry_key)
            valid.update(recovered)
            available.update({identity:retry_usage.get("classification_completed_at") for identity in recovered})
            errors={identity:(initial_errors[identity]+'; retry cache miss (new calls disabled)'
                if reason=='cache_miss_new_calls_disabled' else reason) for identity,reason in remaining.items()}
        if errors and judge.repair_errors:
            repair=[u for u in group if u['message']['id'] in errors]
            repaired,remaining,repair_key,repair_usage=await judge.call(repair,'repair',repair_feedback=errors)
            for u in repair:
                attempts[u['message']['id']].append(repair_key)
            valid.update(repaired)
            available.update({identity:repair_usage.get('classification_completed_at') for identity in repaired})
            errors=remaining
        for u in group:
            identity=u["message"]["id"]
            results[identity]={**valid.get(identity,{"major":None,"reason":errors.get(identity,"unresolved"),"novelty":"unclear"}),
                "decision_source":("local_policy" if valid[identity].get("policy_override") else "llm") if identity in valid else "pending",
                "classification_context_cutoff":cutoff,"classification_available_at":available.get(identity),
                "batch_request_keys":attempts[identity],"research_batch_id":digest([x["message"]["id"] for x in group])}
        print(f"{judge.profile.instrument} batch {index+1}: {len(valid)}/{len(group)} valid; cumulative USD {judge.budget.cost:.6f}",flush=True)
    await asyncio.gather(*(group_run(candidates[i:i+20],i//20) for i in range(0,len(candidates),20)))
    failed=[u for u in candidates if results[u['message']['id']]['decision_source']=='pending']
    if failed:
        for identity,recovered in judge.recover_saved_rows(failed).items():
            old=results[identity]
            results[identity]={**old,**recovered,
                'decision_source':'local_policy' if recovered.get('policy_override') else 'llm',
                'batch_request_keys':list(dict.fromkeys([*old['batch_request_keys'],recovered['recovered_request_key']])),
                'classification_context_cutoff':max(old['classification_context_cutoff'],recovered['classification_context_cutoff'],key=parse_utc)}
    decisions=[]
    by_id={}
    for u in updates:
        m=u["message"]
        result=results.get(m["id"])
        if u["repeat_of"]:
            result={"major":False,"novelty":"repeat","reason":"Exact protected-text repeat in supplied 72h history",
                "decision_source":"local_exact_repeat","repeat_of":u["repeat_of"],
                "classification_context_cutoff":m["ts"],"classification_available_at":None}
        parents=[]
        prior_lookup={p['id']:p for p in u['prior']}
        links=[u['repeat_of']] if u['repeat_of'] else result.get('related_prior_ids',[]) if result.get('novelty') in ('repeat','meaningful_update') else []
        for identity in links:
            prior=prior_lookup.get(identity)
            if not prior:
                continue
            shared=set(m['context_families']) & set(context_families(prior['text'],judge.profile.instrument))
            if not u['repeat_of'] and (not shared or shared=={judge.profile.instrument+':other'}):
                continue
            if result.get('update_type')=='policy_guidance':
                speakers=re.findall(r'\b(?:williams|hammack|collins|daly|goolsbee|bowman|barkin|warsh)\b',m['judge_text'],re.I)
                if speakers and not any(re.search(r'\b'+re.escape(speaker)+r'\b',prior['text'],re.I) for speaker in speakers):
                    continue
            parent=by_id.get(identity) or {**prior,
                'event_id':'asset-event:'+digest({'instrument':judge.profile.instrument,'root':identity,'version':'asset-event-prior-v2'})[:24],
                'event_first_headline_id':identity,'event_first_publication_time':prior['ts']}
            if parse_utc(m['ts'])-parse_utc(parent['event_first_publication_time'])<=timedelta(hours=72):
                parents.append(parent)
        linked=parents[-1] if len({p['event_id'] for p in parents})==1 else None
        event_id=linked["event_id"] if linked else "asset-event:"+digest({"instrument":judge.profile.instrument,"root":m["id"],"version":"asset-event-prior-v2"})[:24]
        d={**m,**result,"instrument":judge.profile.instrument,"publication_time":m["ts"],
            "model":MODEL if result["decision_source"]!="local_exact_repeat" else None,
            "prompt_version":judge.profile.version,"common_prompt_version":COMMON_VERSION,
            "batch_version":BATCH_VERSION,"prompt_hash":judge.prompt_hash,
            "workflow_version":WORKFLOW_VERSION,
            "validation_version":VALIDATION_VERSION,
            "prior_source_ids":[p["id"] for p in u["prior"]],"context_truncated":u["context_truncated"],
            "pending":result["major"] is None,"classification_status":"pending" if result["major"] is None else "major" if result["major"] else "minor",
            "pending_reason":result.get("reason") if result["major"] is None else None,
            "novelty_status":{"meaningful_update":"update","new":"new","repeat":"repeat","none":"none"}.get(result.get("novelty"),"unknown"),
            "direction":"not_assessed","actionable":None,"event_id":event_id,"event_id_provisional":True,
            "event_link_status":"linked" if linked else "unresolved","event_linked_to":linked["id"] if linked else None,
            "event_link_method":("cached_exact_repeat" if u['repeat_of'] else "validated_model_prior_refs") if linked else "ambiguous_prior_events" if parents else "no_confident_prior_link",
            "event_link_version":"asset-event-prior-v2",
            "event_first_headline_id":linked["event_first_headline_id"] if linked else m["id"],
            "event_first_publication_time":linked["event_first_publication_time"] if linked else m["ts"],
            "classification_availability_status":"recorded_processing_time_not_historical" if result.get("classification_available_at") else "not_recorded",
            "verification":"not_independently_verified"}
        d.update(classification_model=d["model"],classification_prompt_version=d["prompt_version"],
            classification_prompt_hash=d["prompt_hash"],metadata_version="asset-major-metadata-v3")
        d["pending_fields"]=[]
        if d["pending"] and d["decision_source"]=="llm":
            d["pending_fields"]=[field for field in ("consequence","specificity") if d.get(field) is None]
            d["pending_fields"] += [field for field in ("novelty","update_type") if d.get(field) in (None,"unclear")]
            d["pending_reason"]="Unresolved judge fields: "+", ".join(d["pending_fields"])+". "+d["reason"]
        # Source channel and economic channel must never overwrite each other.
        if result.get("channel"):
            d["impact_channel"]=result["channel"]
        d["channel"]="marketfeed"
        decisions.append(d)
        by_id[m["id"]]=d
    return decisions


async def run(args,transport=None):
    profile=profile_for(args.instrument)
    start,exclusive=parse_datetime(args.start),parse_datetime(args.end)
    backfill = getattr(args, 'backfill', False)
    max_days = 366 if backfill else 7
    if not timedelta(0)<exclusive-start<=timedelta(days=max_days):
        raise ValueError(f"{'Backfill' if backfill else 'Pilot'} must be positive and at most {max_days} days; end is exclusive")
    end=exclusive-timedelta(microseconds=1)
    frozen_input=None
    if getattr(args,'source_snapshot',None):
        source=Path(args.source_snapshot)
        frozen_input=json.loads(source.read_text(encoding='utf8'))
        parent=json.loads((source.parent/'recipe.json').read_text(encoding='utf8'))
        if (frozen_input['recipe_hash']!=digest(parent) or digest(frozen_input['messages'])!=frozen_input['messages_hash']
            or parent['instrument']!=profile.instrument or parse_datetime(parent['start'])!=start
            or parse_datetime(parent['end_exclusive'])!=exclusive):
            raise ValueError('Frozen input must match instrument, full period and original recipe/source hashes')
    root=args.output
    root.mkdir(parents=True,exist_ok=True)
    recipe={"instrument":profile.instrument,"model":MODEL,"batch_size":20,
        "common_version":COMMON_VERSION,"profile_version":profile.version,"batch_version":BATCH_VERSION,
        "workflow_version":WORKFLOW_VERSION,
        "system":profile.system,"schema":ITEM_SCHEMA,"start":utc_iso(start),"end_exclusive":utc_iso(exclusive),
        "temperature":0,"seed":42,"context_hours":72,"relevance":"direct+macro"}
    recipe.update(max_prior=MAX_PRIOR,max_context_chars=MAX_CONTEXT_CHARS,
        input_source_hash=frozen_input['messages_hash'] if frozen_input else None)
    if backfill:
        recipe['range_mode'] = 'cached_backfill'
    recipe_path=root/"recipe.json"
    if recipe_path.exists() and json.loads(recipe_path.read_text(encoding="utf8"))!=recipe:
        raise ValueError("Frozen recipe changed; use a new output directory")
    atomic_json(recipe_path,recipe)
    snapshot_path=root/"source_snapshot.json"
    if snapshot_path.exists():
        snapshot=json.loads(snapshot_path.read_text(encoding="utf8"))
        if snapshot["recipe_hash"]!=digest(recipe) or digest(snapshot["messages"])!=snapshot["messages_hash"]:
            raise ValueError("Frozen source identity/hash mismatch")
        messages=snapshot["messages"]
    else:
        if frozen_input:
            messages=frozen_input['messages']
            fingerprint=frozen_input['relevance_fingerprint']
        else:
            settings,messages=cached_messages(start,end,instrument=profile.instrument)
            from .relevance import TopicClassifier
            fingerprint=TopicClassifier(settings.project_root).fingerprint
        snapshot={"recipe_hash":digest(recipe),"messages_hash":digest(messages),"messages":messages,
            "relevance_fingerprint":fingerprint,
            "captured_at":datetime.now(timezone.utc).isoformat(),"database_read_only":True}
        atomic_json(snapshot_path,snapshot)
    updates=prepare(messages,start,end,profile.instrument)
    plan={"instrument":profile.instrument,"candidate_messages":len(updates),
        "local_exact_repeats":sum(bool(u["repeat_of"]) for u in updates),
        "llm_targets":sum(not u["repeat_of"] for u in updates),"batch_size":20,
        "source_hash":snapshot["messages_hash"],"start":utc_iso(start),"end_exclusive":utc_iso(exclusive)}
    atomic_json(root/"plan.json",plan)
    if not args.live and not getattr(args,"cache_only",False):
        print(json.dumps(plan,indent=2))
        return plan
    config=JudgeConfig(key_file=args.key_file,max_cost=args.max_cost,
        max_calls=0 if getattr(args,"cache_only",False) else args.max_calls,
        concurrency=getattr(args,'concurrency',2))
    judge=AssetBatchJudge(profile,root,config,transport)
    judge.repair_errors=getattr(args,'repair_errors',False)
    review_path=root/'review_flags.json'
    flags=json.loads(review_path.read_text(encoding='utf8')) if review_path.exists() else None
    if flags:
        if flags['source_hash']!=snapshot['messages_hash'] or flags['prompt_hash']!=judge.prompt_hash:
            raise ValueError('Review flags do not match this source/prompt')
        ids={u['message']['id'] for u in updates}
        if len({f['id'] for f in flags['flags']})!=len(flags['flags']) or any(f['id'] not in ids for f in flags['flags']):
            raise ValueError('Review flags contain duplicate/foreign headline IDs')
        if any(f['action']!='hold' or not f['reason'].strip() for f in flags['flags']):
            raise ValueError('Review flags must be explicit reasoned holds')
        parse_utc(flags['created_at'])
    decisions=await classify(updates,judge)
    before_review=Counter(d['classification_status'] for d in decisions)
    review_count=0
    if flags:
        indexed={d['id']:d for d in decisions}
        for flag in flags['flags']:
            d=indexed[flag['id']]
            old={k:copy.deepcopy(d.get(k)) for k in ('major','classification_status','decision_source','reason','classification_available_at')}
            d.update(major=None,pending=True,classification_status='pending',decision_source='review_hold',
                review_previous_judgment=old,review_reason=flag['reason'],review_version=flags['version'],
                review_available_at=flags['created_at'],judge_classification_available_at=d['classification_available_at'],
                pending_reason='Review hold: '+flag['reason'],pending_fields=['review'],
                classification_available_at=max(filter(None,[d['classification_available_at'],flags['created_at']]),key=parse_utc))
            review_count+=1
    counts=Counter(d["classification_status"] for d in decisions)
    raw_counts=Counter("pending" if (original:=d.get("policy_override",{}).get("original_judgment",d.get('review_previous_judgment',d)))["major"] is None
        else "major" if original["major"] else "minor" for d in decisions)
    for name,rows in (("decisions",decisions),("major",[d for d in decisions if d["major"] is True]),
                      ("pending",[d for d in decisions if d["major"] is None]),
                      ("novelty_pending",[d for d in decisions if d.get('novelty')=='unclear' or d.get('novelty_unresolved')])):
        path=root/f"{name}.jsonl"
        temp=path.with_suffix(".tmp")
        temp.write_text("".join(json.dumps(d,ensure_ascii=False)+"\n" for d in rows),encoding="utf8")
        temp.replace(path)
    summary={**plan,"counts":dict(counts),"model":MODEL,"profile_version":profile.version,
        "counts_before_review":dict(before_review),
        "counts_before_local_policy":dict(raw_counts),
        "local_policy_version":"nq-local-policy-v1" if profile.instrument=="NQ1!" else None,
        "local_policy_overrides":sum(bool(d.get("policy_override")) for d in decisions),
        "review_holds":review_count,
        "recovered_from_saved_rows":sum(bool(d.get('recovered_from_saved_row')) for d in decisions),
        "self_references_removed":sum(bool(d.get('self_reference_removed')) for d in decisions),
        "minor_with_unresolved_novelty":sum(d['major'] is False and bool(d.get('novelty_unresolved')) for d in decisions),
        "common_version":COMMON_VERSION,"prompt_hash":judge.prompt_hash,
        "validation_version":VALIDATION_VERSION,
        "repair_pass_enabled":judge.repair_errors,
        "new_api_calls":judge.new_calls,"new_accounted_cost_usd":judge.new_cost,
        "cumulative_calls":judge.budget.calls,"cumulative_accounted_cost_usd":judge.budget.cost,
        "unknown_charge_reserve_usd":judge.budget.reserved,"cache_hits":judge.cache_hits,
        "strict_historical_isolation":False,"mcp_published":False,
        "limitations":["Shared batches physically expose later headlines; context cutoff is not historical completion time.",
            "Recorded classification_available_at is today's processing time, not historical availability.",
            "Provisional links use exact repeats/validated earlier references within compatible families. Ambiguous links remain separate; singleton IDs do not imply independent evidence.",
            "Materiality alone does not establish direction, actionability or predictive value."]}
    atomic_json(root/"summary.json",summary)
    from . import major_profiles
    atomic_json(root/'export_manifest.json',{'recipe_hash':digest(recipe),
        'validation_version':VALIDATION_VERSION,'source_hash':snapshot['messages_hash'],
        'workflow_file_hash':digest(Path(__file__).read_bytes().hex()),
        'profile_file_hash':digest(Path(major_profiles.__file__).read_bytes().hex()),
        'output_hashes':{name:digest((root/name).read_bytes().hex()) for name in (
            'decisions.jsonl','major.jsonl','pending.jsonl','novelty_pending.jsonl','summary.json')}})
    print(json.dumps(summary,indent=2))
    return summary


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--instrument",default="NQ1!")
    parser.add_argument("--start",default="2026-10-12T00:00:00Z")
    parser.add_argument("--end",default="2026-10-19T00:00:00Z",help="Exclusive end")
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--live",action="store_true",help="Allow paid DeepSeek calls; otherwise prepare only")
    parser.add_argument("--cache-only",action="store_true",help="Revalidate/export saved responses with zero new calls; missing responses stay pending")
    parser.add_argument("--key-file",type=Path)
    parser.add_argument("--source-snapshot",type=Path,help="Replay an identical frozen instrument/period corpus; never refresh Telegram")
    parser.add_argument("--repair-errors",action='store_true',help="Allow one additional bounded failed-row repair with exact validation feedback")
    parser.add_argument("--backfill",action='store_true',help="Explicit finite cached backfill, at most 366 days; never refresh Telegram")
    parser.add_argument("--concurrency",type=int,default=2,choices=range(1,9))
    parser.add_argument("--max-cost",type=float,default=1.0)
    parser.add_argument("--max-calls",type=int,default=150)
    asyncio.run(run(parser.parse_args()))


if __name__=="__main__":
    main()
