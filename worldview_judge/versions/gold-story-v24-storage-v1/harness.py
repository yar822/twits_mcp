"""Asset-neutral, finite two-phase file-only worldview classification harness.

No live-data collection, worldview construction, service lifecycle or publication.
All weeks share ONE process pool; main finishes before failed-only review begins.
Use --execute explicitly to enable inference. --plan and tests need no API key.
"""
from __future__ import annotations

from collections import Counter, deque
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import argparse
import copy
import hashlib
import json
import multiprocessing
import os
from pathlib import Path
import re
import time
import urllib.error
import urllib.request

from . import worldview_protocol as protocol
from .prompt_layout import FIXED, LEGACY, fixed_messages, openrouter_messages, prefix_hash, request_prefix_key, cache_metrics

VERSION = 'worldview-harness-v2'
DEFAULT_MODEL = 'deepseek/deepseek-v4.1-flash-1017'
TRANSIENT = {429,502,503,504}


def protocol_for(data):
    mode = data.get('wire_protocol', 'compact-v1')
    if mode == 'compact-v1':
        return protocol
    if mode == 'story-v2':
        from . import worldview_story_protocol
        return worldview_story_protocol
    if mode == 'story-v2-simple':
        from . import worldview_story_simple
        return worldview_story_simple
    if mode == 'story-v2-roles':
        from . import worldview_story_roles
        return worldview_story_roles
    if mode == 'story-v2-roles-context':
        from . import worldview_story_roles_context
        return worldview_story_roles_context
    if mode == 'story-v2-grouped':
        from . import worldview_story_grouped
        return worldview_story_grouped
    raise ValueError('Unsupported wire protocol')


def now():
    return datetime.now(timezone.utc).isoformat().replace('+00:00','Z')


def digest(value):
    def canonical(v):
        if isinstance(v,dict):return {str(k):canonical(x) for k,x in v.items()}
        if isinstance(v,(list,tuple)):return [canonical(x) for x in v]
        return v
    return hashlib.sha256(json.dumps(canonical(value),sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()


def save(path, value):
    path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_name(path.name+f'.{os.getpid()}.tmp')
    temp.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    temp.replace(path)


def load(path):
    return json.loads(path.read_text(encoding='utf8'))


def rows(path, values):
    path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_name(path.name+'.tmp')
    temp.write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in values),encoding='utf8')
    temp.replace(path)


@dataclass(frozen=True)
class Provider:
    slug: str
    response_name: str
    concurrency: int
    quantization: str | None = None


@dataclass(frozen=True)
class Policy:
    model: str = DEFAULT_MODEL
    workers: int = 20
    batch_size: int = 20
    judge_wave_size: int = 80
    max_transport_attempts: int = 2
    timeout_seconds: int = 60
    max_cost_usd: float = 10.0
    input_price_cap_per_million: float = .20
    output_price_cap_per_million: float = .60
    unknown_charge_reserve_usd: float = .02
    providers: tuple[Provider,...] = (
        Provider('inference-net/fp8','InferenceNet',8,'fp8'),
        Provider('relace','Relace',6,None),
        Provider('wafer/mxfp4','Wafer',6,'mxfp4'),
    )
    backend: str = 'openrouter'
    reasoning_effort: str = 'low'
    prompt_layout: str = LEGACY

    def __post_init__(self):
        if (not isinstance(self.model,str) or not self.model
                or any(type(v) is not int for v in (self.workers,self.batch_size,self.judge_wave_size,self.max_transport_attempts,self.timeout_seconds))
                or not 1<=self.workers<=20 or self.batch_size!=20
                or not 1<=self.max_transport_attempts<=2 or self.judge_wave_size<self.batch_size
                or self.backend not in ('openrouter','zcode_cli','claude_cli')
                or self.reasoning_effort not in ('low','high','max')
                or self.prompt_layout not in (LEGACY,FIXED)
                or self.judge_wave_size%self.batch_size or not 1<=self.timeout_seconds<=(1200 if self.backend in ('zcode_cli','claude_cli') else 60)
                or not self.providers or len({p.slug for p in self.providers})!=len(self.providers)
                or any(not isinstance(p.slug,str) or not p.slug or not isinstance(p.response_name,str) or not p.response_name
                       or type(p.concurrency) is not int or not 1<=p.concurrency<=20 for p in self.providers)
                or not 0<self.max_cost_usd<=100 or not 0<self.unknown_charge_reserve_usd<=1
                or not 0<self.input_price_cap_per_million<=10 or not 0<self.output_price_cap_per_million<=10):
            raise ValueError('Invalid finite harness execution policy')
        if self.backend=='zcode_cli' and (self.workers>8 or self.max_transport_attempts!=1
                or self.model not in ('GLM-5.3','GLM-5.3-Flash')
                or self.providers!=(Provider('zcode-cli','Z.ai via ZCode CLI',8),)):
            raise ValueError('ZCode requires its single provider, at most8 workers and one transport attempt per main/review phase')

        if self.backend=='claude_cli' and (self.workers>8 or self.max_transport_attempts!=1
                or self.model not in ('claude-sonnet-4-6','claude-haiku-5-5','claude-sonnet-5-5') or self.reasoning_effort!='low'
                or self.providers!=(Provider('claude-cli','Anthropic Claude subscription',8),)):
            raise ValueError('Claude subscription pilot requires a supported pinned model, Low effort, up to eight workers and no inline transport retry')


def claude_policy(model='claude-sonnet-4-6'):
    return Policy(backend='claude_cli',model=model,workers=8,timeout_seconds=600,
                  max_transport_attempts=1,providers=(Provider('claude-cli','Anthropic Claude subscription',8),))


def zcode_policy(reasoning_effort='low'):
    return Policy(backend='zcode_cli',model='GLM-5.3',workers=8,timeout_seconds=1200,
                  max_transport_attempts=1,providers=(Provider('zcode-cli','Z.ai via ZCode CLI',8),),
                  reasoning_effort=reasoning_effort)


def policy_json(policy):
    value=asdict(policy)
    # Preserve recipe hashes/resume compatibility for existing OpenRouter files.
    if policy.backend=='openrouter':value.pop('backend')
    # Keep existing OpenRouter and default-Low ZCode recipe identities stable.
    if policy.backend=='openrouter' or policy.reasoning_effort=='low':value.pop('reasoning_effort')
    if policy.prompt_layout==LEGACY:value.pop('prompt_layout')
    return json.loads(json.dumps(value))


def policy_from_json(value):
    value=dict(value)
    if 'providers' in value:value['providers']=tuple(Provider(**p) for p in value['providers'])
    return Policy(**value)


def utc(value):
    at=datetime.fromisoformat(value.replace('Z','+00:00'))
    if at.tzinfo is None:raise ValueError('Timezone required; use UTC Z')
    return at.astimezone(timezone.utc).isoformat(timespec='microseconds').replace('+00:00','Z')


def order(row):
    ident=row['id'].rsplit(':',1)[-1]
    return datetime.fromisoformat(row['publication_time']), (0,int(ident)) if ident.isdigit() else (1,ident)


def normalized(text):
    return re.sub(r'\s+',' ',text).strip().casefold()


def freeze(source, root, policy):
    """Validate/copy supplied cached files. Never discovers or fetches news."""
    data=copy.deepcopy(source)
    wire = protocol_for(data)
    if not isinstance(data.get('instrument'),str) or not data['instrument'] or not isinstance(data.get('channel'),str):
        raise ValueError('Instrument and channel required')
    worldview=data.get('worldview',{})
    if (not isinstance(worldview,dict) or not worldview.get('topics') or not worldview.get('state_as_of_utc')
            or any(not isinstance(t.get('id'),str) or not t['id'] or not isinstance(t.get('hypothesis'),str) or not t['hypothesis'] for t in worldview['topics'])
            or len({t['id'] for t in worldview['topics']})!=len(worldview['topics'])
            or worldview.get('instrument',data['instrument'])!=data['instrument']):
        raise ValueError('Supply an already constructed worldview with unique topic IDs')
    worldview['state_as_of_utc']=utc(worldview['state_as_of_utc'])
    selection_worldview=data.get('selection_worldview')
    if selection_worldview is not None:
        # A cheaper routing projection must describe the same frozen hypotheses.
        if (not isinstance(selection_worldview,dict)
                or selection_worldview.get('instrument',data['instrument'])!=data['instrument']
                or utc(selection_worldview.get('state_as_of_utc',''))!=worldview['state_as_of_utc']
                or [(t.get('id'),t.get('hypothesis')) for t in selection_worldview.get('topics',[])]!=
                   [(t['id'],t['hypothesis']) for t in worldview['topics']]):
            raise ValueError('Selection worldview must preserve the full worldview topic order, hypotheses and cutoff')
        selection_worldview['state_as_of_utc']=worldview['state_as_of_utc']
    if set(data.get('criteria',{}))!=set(protocol.STAGES) or any(not isinstance(v,str) or not v.strip() for v in data['criteria'].values()):
        raise ValueError('Supply selection, dedup and judge asset criteria; this harness does not design them')
    if not isinstance(data.get('weeks'),list) or not data['weeks']:
        raise ValueError('At least one cached week required')
    identities=set(); global_records={}; windows=[]
    for week in data['weeks']:
        ident=week.get('id')
        if not isinstance(ident,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}',ident) or ident in identities:
            raise ValueError('Week IDs must be unique safe labels')
        identities.add(ident)
        week['start_utc'],week['end_exclusive_utc']=utc(week['start_utc']),utc(week['end_exclusive_utc'])
        if not 0< (datetime.fromisoformat(week['end_exclusive_utc'])-datetime.fromisoformat(week['start_utc'])).total_seconds() <= 7*86400:
            raise ValueError('Each week must cover at most seven days')
        windows.append((week['start_utc'],week['end_exclusive_utc']))
        for name in ('messages','history'):
            week.setdefault(name,[])
            seen=set()
            for record in week[name]:
                if not isinstance(record.get('id'),str) or not record['id'] or record['id'] in seen or not isinstance(record.get('text'),str):
                    raise ValueError('Invalid/duplicate cached record')
                seen.add(record['id']);record['publication_time']=utc(record['publication_time'])
                if name=='messages' and not week['start_utc']<=record['publication_time']<week['end_exclusive_utc']:
                    raise ValueError('Message outside week coverage')
                if record['publication_time']>=week['end_exclusive_utc']:
                    raise ValueError('History must not extend beyond the week')
                if record['id'] in global_records and any(global_records[record['id']][k]!=record[k] for k in ('id','text','publication_time')):
                    raise ValueError('Conflicting cached copies of a headline')
                global_records[record['id']]=record
        week['messages'].sort(key=order);week['history'].sort(key=order)
        available={r['id']:r for r in [*week['history'],*week['messages']]}
        for record in available.values():
            if 'earlier_ids' in record:
                refs=record['earlier_ids']
                if (not isinstance(refs,list) or len(refs)>3 or any(not isinstance(i,str) for i in refs)
                        or len(set(refs))!=len(refs) or any(i not in available or order(available[i])>=order(record) for i in refs)):
                    raise ValueError('Invalid supplied earlier candidates')
    windows.sort()
    if any(a[1]>b[0] for a,b in zip(windows,windows[1:])):
        raise ValueError('Week coverage overlaps')
    from .worldview_timing import check_cutoff
    provenance = data.setdefault('provenance', {})
    recorded_timing = provenance.get('worldview_timing', {})
    # Never trust a stale "passed" field from a prepared input: recompute it.
    # Explicit historical retrospective_fixed inputs remain executable as tests,
    # while their overlap is recorded as failed rather than silently accepted.
    override = (recorded_timing.get('test_override') is True or
                provenance.get('worldview_application') == 'retrospective_fixed')
    provenance['worldview_timing'] = check_cutoff(worldview['state_as_of_utc'], windows[0][0],
        available_at=worldview.get('constructed_at_utc') or provenance.get('artifact_available_at_utc'),
        mode=recorded_timing.get('mode', 'retrospective'), test_override=override)
    data['weeks'].sort(key=lambda w:w['start_utc'])
    recipe={'version':VERSION,'protocol_version':wire.VERSION,'input_hash':digest(data),
        'policy':policy_json(policy),'passes':['main','review'],
        'review_scope':'Failed requests/schema/citations only. Successful decisions, including semantic uncertainty, are immutable.',
        'review_of_review':False,'automatic_financing_review':False,'automatic_materiality_review':False,
        'prompt_hashes':{s:digest(wire.prompt(s,data['instrument'],data['criteria'][s])) for s in protocol.STAGES}}
    if policy.prompt_layout==FIXED:
        recipe['cache_layout']={'version':FIXED,'static_fields':['instructions','worldview'],
                               'warmup':'First actual batch completes before parallel batches sharing its prefix'}
    if policy.backend=='zcode_cli':
        from .zcode_adapter import RATE_POLICY
        recipe['transport']={'backend':'zcode_cli','authentication':'api_key',
                             'effort':policy.reasoning_effort,'max_output_tokens':32768,'rate_policy':RATE_POLICY}
    if policy.backend=='claude_cli':
        from .cli_rate_limit import RATE_POLICY
        recipe['transport']={'backend':'claude_cli','authentication':'subscription_login',
                             'effort':'low','max_output_tokens':32768,'paid_fallback':False,'rate_policy':RATE_POLICY}
    root=Path(root)
    if root.exists() and any(root.iterdir()) and not (root/'recipe.json').exists():
        managed = load(root/'manifest.json') if (root/'manifest.json').exists() else {}
        if (managed.get('kind') != 'judge' or managed.get('status') != 'prepared_or_processing'
                or not (root/'inputs.json').exists() or digest(load(root/'inputs.json')) != digest(source)):
            raise ValueError('Refusing non-harness output directory; preserve existing analyses/exports')
    if (root/'recipe.json').exists():
        if load(root/'recipe.json')!=recipe or digest(load(root/'inputs.json'))!=recipe['input_hash']:
            raise ValueError('Frozen run differs; choose a new output directory')
    else:
        save(root/'recipe.json',recipe);save(root/'inputs.json',data)
    return data,recipe


@dataclass
class Task:
    week: str
    stage: str
    phase: str
    payload: dict
    source_ids: dict[int,str]
    prior_ids: dict[int,dict]
    original_id: str | None = None

    def __post_init__(self):
        if self.phase not in ('main','review') or self.stage not in protocol.STAGES:
            raise ValueError('Only main/review tasks in the three pipeline stages are allowed')
        ids=[r['i'] for r in self.payload['targets']]
        if not 1<=len(ids)<=20 or any(type(i) is not int for i in ids) or len(set(ids))!=len(ids):
            raise ValueError('A batch requires 1–20 unique integer target aliases')
        if set(ids)!=set(self.source_ids) or set(ids)!=set(self.prior_ids):
            raise ValueError('Target and provenance aliases differ')

    @property
    def identity(self):
        return digest(asdict(self))


def request_body(task, data, provider, policy):
    messages=[{'role':'system','content':protocol_for(data).prompt(task.stage,data['instrument'],data['criteria'][task.stage])},
              {'role':'user','content':json.dumps(task.payload,ensure_ascii=False,separators=(',',':'))}]
    cache_session=None
    if policy.prompt_layout==FIXED:
        messages=fixed_messages(messages[0]['content'],task.payload)
        cache_session='worldview-'+digest({'prefix':prefix_hash(messages),'model':policy.model,'provider':provider.slug})
        if policy.backend=='openrouter':messages=openrouter_messages(messages,policy.model,provider.slug)
    if policy.backend in ('zcode_cli','claude_cli'):
        return {'model':policy.model,'messages':messages,'max_tokens':32768,
                'thinking':{'type':'enabled'},'reasoning_effort':policy.reasoning_effort}
    rate={'selection':48,'dedup':144,'judge':160}[task.stage]
    if data.get('wire_protocol') == 'story-v2' and task.stage == 'judge':
        rate = 384  # Bounded allowance for several compact channel/pattern records.
    if data.get('wire_protocol') == 'story-v2-simple' and task.stage == 'judge':
        rate = 192  # Fixed fields, integer pattern/span aliases, locally expanded metadata.
    if data.get('wire_protocol') in ('story-v2-roles', 'story-v2-roles-context', 'story-v2-grouped') and task.stage == 'judge':
        rate = 224  # Two bounded role/scope fields; no model state/trading decisions.
    return {'model':policy.model,'provider':{'only':[provider.slug],'allow_fallbacks':False,
        'require_parameters':True,**({'quantizations':[provider.quantization]} if provider.quantization else {}),
        'max_price':{'prompt':policy.input_price_cap_per_million,'completion':policy.output_price_cap_per_million}},
        'temperature':0,'reasoning':{'enabled':False},'response_format':{'type':'json_object'},
        'max_tokens':128+rate*len(task.payload['targets']),
        'messages':messages,**({'session_id':cache_session} if cache_session else {})}


def http_once(job):
    """One HTTP attempt in one worker. No recursive retry or hidden fallback."""
    body,provider,key_file,output,timeout,reserve,context=job
    started=time.monotonic()
    result={**context,'started_at_utc':now(),'worker_pid':os.getpid(),'requested_provider':provider.slug,
        'advertised_quantization':provider.quantization or 'unknown','body':body,'raw':None,
        'usage':{'cost':reserve,'cost_basis':'unknown_charge_reserve'}}
    try:
        secret=Path(key_file).read_text(encoding='utf-8-sig').strip()
        if not secret or '\n' in secret or '\r' in secret:raise ValueError('Invalid key file')
        req=urllib.request.Request('https://openrouter.ai/api/v1/chat/completions',
            data=json.dumps(body).encode(),headers={'Authorization':'Bearer '+secret,'Content-Type':'application/json'})
        with urllib.request.urlopen(req,timeout=timeout) as response:reply=json.load(response)
        result['response']=reply;result['actual_provider']=reply.get('provider')
        usage=reply.get('usage') or {}
        result['cache_metrics']=cache_metrics(usage,shape='openrouter')
        if usage.get('cost') is not None:result['usage']={**usage,'cost_basis':'reported'}
        if reply.get('provider','').casefold()!=provider.response_name.casefold():
            result['error']='Unexpected provider; result refused'
        else:
            choice=reply['choices'][0]
            if choice.get('finish_reason')!='stop':result['error']='Incomplete output'
            else:result['raw']=json.loads(choice['message']['content'])
    except urllib.error.HTTPError as exc:
        result.update(http_status=exc.code,error=f'HTTP_{exc.code}')
        try:result['retry_after_seconds']=max(0,float(exc.headers.get('Retry-After','1')))
        except (ValueError,TypeError):result['retry_after_seconds']=1
    except (OSError,TimeoutError,KeyError,IndexError,ValueError,TypeError) as exc:
        result['error']=type(exc).__name__
        result['transient']=isinstance(exc,(OSError,TimeoutError))
    result.update(available_at_utc=now(),elapsed_seconds=time.monotonic()-started)
    save(Path(output),result)
    return result


class Dispatcher:
    """Global request cap + provider caps/cooldowns, shared across all weeks."""
    def __init__(self,root,data,policy,key_file,*,transport=http_once):
        self.root,self.data,self.policy,self.key_file=Path(root),data,policy,key_file
        if policy.backend=='zcode_cli' and transport is http_once:
            from .zcode_adapter import ZCodeCLI
            transport=ZCodeCLI()
        if policy.backend=='claude_cli' and transport is http_once:
            from .claude_adapter import ClaudeCLI
            transport=ClaudeCLI()
        self.transport=transport
        self.active=Counter();self.limits={p.slug:p.concurrency for p in policy.providers}
        self.cooldown={p.slug:0. for p in policy.providers};self.successes=Counter();self.affinity={}
        self.spent=0.;self.peak=0;self.provider_peak=Counter();self.requests=0
        self.warmed_prefixes=set()
        for path in (self.root/'requests').glob('*/*.json'):
            if path.name.endswith('.journal.json'):continue
            record=load(path);self.spent+=record['usage']['cost'];self.requests+=1
            if policy.prompt_layout==FIXED and (record.get('http_status')==200 or record.get('raw') is not None):
                self.warmed_prefixes.add(request_prefix_key(record['body'],record['requested_provider']))

    def choose(self,task,attempted):
        candidates=[p for p in self.policy.providers if self.active[p.slug]<self.limits[p.slug]
                    and time.monotonic()>=self.cooldown[p.slug]]
        avoid=set(attempted)
        if task.original_id:
            original=self.root/'batches'/task.original_id/'main.json'
            if original.exists():avoid.add(load(original).get('requested_provider'))
        alternatives=[p for p in candidates if p.slug not in avoid]
        if alternatives:candidates=alternatives
        if not candidates:return None
        preferred=self.affinity.get(task.week)
        return min(candidates,key=lambda p:(self.active[p.slug]/self.limits[p.slug],p.slug!=preferred,p.slug))

    def result_path(self,task):
        return self.root/'batches'/task.identity/f'{task.phase}.json'

    def transient(self,response):
        if self.policy.backend in ('zcode_cli','claude_cli'):return response.get('retryable',False)
        return response.get('http_status') in TRANSIENT or response.get('transient',False)

    def run(self,tasks,pool):
        warming=set();future_prefixes={}
        """Dispatch ready tasks only; main/review phase barrier lives in run()."""
        ready=deque();output={};active={}
        queues={}
        for task in tasks:
            path=self.result_path(task)
            if path.exists():
                outcome=load(path)
                if (outcome['task_hash']!=task.identity
                        or outcome.get('outcome_hash')!=digest({k:v for k,v in outcome.items() if k!='outcome_hash'})):
                    raise ValueError('Corrupt task checkpoint')
                output[task.identity]=outcome;continue
            queues.setdefault(task.week,deque()).append(task)
        while any(queues.values()):
            for queue in queues.values():
                if queue:ready.append((queue.popleft(),[]))
        while ready or active:
            n=len(ready)
            for _ in range(n):
                if len(active)>=self.policy.workers:break
                task,attempted=ready.popleft()
                provider=self.choose(task,attempted)
                if provider is None:ready.append((task,attempted));continue
                attempt=len(attempted)+1
                directory=self.root/'requests'/task.identity
                response_path=directory/f'{attempt}.json';journal=directory/f'{attempt}.journal.json'
                body=request_body(task,self.data,provider,self.policy)
                prefix=request_prefix_key(body,provider.slug) if self.policy.prompt_layout==FIXED else None
                if prefix and prefix not in self.warmed_prefixes and prefix in warming:
                    ready.append((task,attempted));continue
                if journal.exists():
                    previous=load(journal)
                    if previous['task_hash']!=task.identity:raise ValueError('Corrupt request journal')
                    provider=Provider(**previous['provider']);body=previous['body']
                    if response_path.exists():
                        response=load(response_path)
                        if response.get('http_status') in (401,402,403) or response.get('fatal_backend'):
                            raise RuntimeError('Cached provider authorization/budget failure; resolve before a new run')
                        transient=self.transient(response)
                        if transient and attempt<self.policy.max_transport_attempts:
                            ready.append((task,[*attempted,provider.slug]));continue
                    else:
                        response={'raw':None,'error':'Interrupted request; delivery/charge unknown',
                            'task_hash':task.identity,'week':task.week,'stage':task.stage,'phase':task.phase,
                            'source_ids':task.source_ids,'requested_provider':provider.slug,
                            'advertised_quantization':provider.quantization or 'unknown',
                            'available_at_utc':now(),'usage':{'cost':self.policy.unknown_charge_reserve_usd,'cost_basis':'unknown_charge_reserve'}}
                        save(response_path,response);self.spent+=response['usage']['cost']
                    # An interrupted attempt is not blindly resent. Review may
                    # try the failed IDs once; review interruptions stay pending.
                    outcome=self.finish(task,response)
                    output[task.identity]=outcome;continue
                estimate=max(self.policy.unknown_charge_reserve_usd,
                    ((len(json.dumps(body,ensure_ascii=False).encode())+256)*self.policy.input_price_cap_per_million
                     +body['max_tokens']*self.policy.output_price_cap_per_million)/1e6)
                inflight=sum(entry[3] for entry in active.values())
                if self.spent+inflight+estimate>self.policy.max_cost_usd:
                    raise RuntimeError('Finite run budget reached; checkpoints preserved')
                save(journal,{'provider':asdict(provider),'body':body,'task_hash':task.identity,'phase':task.phase})
                future=pool.submit(self.transport,(body,provider,str(self.key_file),str(response_path),
                    self.policy.timeout_seconds,self.policy.unknown_charge_reserve_usd,
                    {'task_hash':task.identity,'week':task.week,'stage':task.stage,'phase':task.phase,'source_ids':task.source_ids,
                     **({'rate_controller_directory':str((self.root/'rate_controller'/'claude_cli').resolve())} if self.policy.backend=='claude_cli' else {}),
                     **({'prompt_layout':self.policy.prompt_layout} if self.policy.prompt_layout!=LEGACY else {})}))
                active[future]=(task,provider,attempted,estimate)
                if prefix:
                    warming.add(prefix);future_prefixes[future]=prefix
                self.active[provider.slug]+=1;self.affinity.setdefault(task.week,provider.slug)
                self.peak=max(self.peak,len(active));self.provider_peak[provider.slug]=max(self.provider_peak[provider.slug],self.active[provider.slug])
            if not active:
                if ready:time.sleep(min(.1,max(0,min(self.cooldown.values())-time.monotonic())))
                continue
            done,_=wait(active,return_when=FIRST_COMPLETED)
            for future in done:
                task,provider,attempted,_=active.pop(future);self.active[provider.slug]-=1
                response=future.result();self.requests+=1;self.spent+=response['usage']['cost']
                prefix=future_prefixes.pop(future,None)
                if prefix:
                    warming.discard(prefix)
                    if response.get('http_status')==200 or response.get('raw') is not None:
                        self.warmed_prefixes.add(prefix)
                status=response.get('http_status')
                if status in (401,402,403) or response.get('fatal_backend'):
                    raise RuntimeError(f'Selected backend failed HTTP_{status}; saved requests retained; no fallback')
                transient=self.transient(response)
                if transient:
                    if self.policy.backend not in ('zcode_cli','claude_cli'):
                        self.limits[provider.slug]=max(1,self.limits[provider.slug]//2)
                        self.cooldown[provider.slug]=time.monotonic()+min(60,max(1,response.get('retry_after_seconds',2)))
                    attempted=[*attempted,provider.slug]
                    if len(attempted)<self.policy.max_transport_attempts:
                        ready.append((task,attempted));continue
                elif response.get('raw') is not None:
                    self.successes[provider.slug]+=1
                    if self.successes[provider.slug]%10==0:
                        self.limits[provider.slug]=min(provider.concurrency,self.limits[provider.slug]+1)
                outcome=self.finish(task,response);output[task.identity]=outcome
        return [output[t.identity] for t in tasks]

    def finish(self,task,response):
        valid,errors=protocol_for(self.data).decode(task.stage,response.get('raw'),task.payload)
        if self.data.get('gold_source_guards'):
            if self.data['instrument']!='GC1!':raise ValueError('Gold source guards require GC1!')
            from .gold_worldview_rules import validate as validate_gold
            for alias,error in validate_gold(task.stage,valid,task.payload).items():
                valid.pop(alias,None);errors[alias]=error
        outcome={'task_hash':task.identity,'task':asdict(task),'valid':{str(k):v for k,v in valid.items()},
            'errors':{str(k):(response.get('error') or v) for k,v in errors.items()},
            'available_at_utc':response['available_at_utc'],'requested_provider':response.get('requested_provider'),
            'actual_provider':response.get('actual_provider'),'advertised_quantization':response.get('advertised_quantization','unknown'),
            'model':self.policy.model,'validation_available_at_utc':now()}
        if response.get('prompt_layout'):
            outcome['prompt_layout']=response['prompt_layout']
        if response.get('system_prompt_hash'):
            outcome['system_prompt_hash']=response['system_prompt_hash']
        outcome['outcome_hash']=digest(outcome)
        save(self.result_path(task),outcome)
        return outcome


class Week:
    def __init__(self,spec):
        self.spec=spec;self.records={r['id']:r for r in [*spec['history'],*spec['messages']]}
        self.history=sorted(self.records.values(),key=order)
        self.features={r['id']:set(re.findall(r'[A-Za-z0-9]+',r['text'].casefold())) for r in self.history}
        self.candidate_cache={}
        self.unique=[];self.first={};self.exact={};seen={}
        raw_ids={r['id'] for r in spec['messages']}
        for r in self.history:
            key=normalized(r['text'])
            if r['id'] in raw_ids:
                if key not in self.first:self.first[key]=r['id'];self.unique.append(r)
                if key in seen:self.exact[r['id']]=seen[key]
            seen.setdefault(key,r['id'])
        self.results={s:{} for s in protocol.STAGES};self.failed={s:{} for s in protocol.STAGES}

    def earlier(self,row):
        # Asset-neutral lexical candidates; profiles can supply their own frozen
        # candidates. Every supplied candidate must exist and be strictly earlier.
        if row['id'] in self.candidate_cache:return self.candidate_cache[row['id']]
        if 'earlier_ids' in row:
            candidates=[self.records[i] for i in row['earlier_ids']]
            if len(candidates)>3 or len({p['id'] for p in candidates})!=len(candidates) or any(order(p)>=order(row) for p in candidates):
                raise ValueError('Invalid supplied earlier candidates')
            self.candidate_cache[row['id']]=candidates;return candidates
        words=self.features[row['id']]
        eligible=[r for r in self.history if order(r)<order(row) and words & self.features[r['id']]]
        eligible.sort(key=lambda r:(len(words & self.features[r['id']])/max(1,len(self.features[r['id']]))**.5,order(r)),reverse=True)
        self.candidate_cache[row['id']]=eligible[:3]
        return self.candidate_cache[row['id']]

    def selected(self):
        return [r for r in self.unique if self.results['selection'].get(r['id'],{}).get('action')=='K']

    def retained(self):
        selected=self.selected();byid=self.results['dedup'];kept={r['id']:r for r in selected}
        for row in selected:
            result=byid.get(row['id'],{})
            if result.get('novelty')!='repeat':continue
            kept.pop(row['id'],None);prior=result['prior_id'];seen={row['id']}
            while byid.get(prior,{}).get('novelty')=='repeat':
                if prior in seen:raise ValueError('Repeat cycle')
                seen.add(prior);prior=byid[prior]['prior_id']
            if self.spec['start_utc']<=self.records[prior]['publication_time']<self.spec['end_exclusive_utc']:
                kept[prior]=self.records[prior]
        return sorted(kept.values(),key=order)


def make_tasks(week,stage,phase,sources,data,policy):
    supplied=data.get('selection_worldview',data['worldview']) if stage=='selection' else data['worldview']
    tasks=[];worldview=protocol_for(data).wire_worldview(supplied)
    before=min((r['publication_time'] for r in sources),default=week.spec['start_utc'])
    evidence=[];rolling={}
    if stage=='judge':
        for topic in [t['id'] for t in data['worldview']['topics']]+['new_driver']:
            candidates=[(week.records[i],v) for i,v in week.results['judge'].items()
                if week.records[i]['publication_time']<before and v['topic']==topic
                and v['strength'] in ('high','medium') and v['novelty'] in ('new','update')
                and v['impact_kind'] in ('fundamental','market_reaction')]
            for row,value in sorted(candidates,key=lambda p:order(p[0]))[-2:]:
                alias=f'w{len(rolling)}';rolling[alias]=row['id']
                evidence.append({'i':alias,'at':row['publication_time'],**{k:value[k] for k in ('topic','direction','relation','impact_kind','reason')}})
    for offset in range(0,len(sources),policy.batch_size):
        payload={'worldview':worldview,'targets':[]}
        if stage=='judge':payload['earlier_evidence_updates']=evidence
        identities={};aliases={}
        for i,row in enumerate(sources[offset:offset+policy.batch_size]):
            identities[i]=row['id'];target={'i':i,'at':row['publication_time'],'text':row['text']}
            if data.get('wire_protocol') in ('story-v2', 'story-v2-simple', 'story-v2-roles', 'story-v2-roles-context', 'story-v2-grouped') and row.get('story_route_hints'):
                target['routing_hints'] = copy.deepcopy(row['story_route_hints'])
            if data.get('gold_source_guards') and row.get('source_hints'):
                hint=copy.deepcopy(row['source_hints'])
                # Hints must refer to this target's own aliases, not source IDs.
                hints_priors=week.earlier(row)
                hint['earlier_release_facts']={str(j):hint.get('earlier_release_facts',{}).get(p['id'],{})
                                              for j,p in enumerate(hints_priors)
                                              if p['id'] in hint.get('earlier_release_facts',{})}
                target['source_hints']=hint
            aliases[i]=dict(rolling)
            if stage!='selection':
                priors=week.earlier(row);aliases[i].update({j:p['id'] for j,p in enumerate(priors)})
                target['earlier']=[{'i':j,'at':p['publication_time'],'text':p['text']} for j,p in enumerate(priors)]
                if stage=='judge' and data.get('judge_uses_dedup_context'):
                    novelty=week.results['dedup'].get(row['id'],{})
                    target['dedup_assessment']={
                        'novelty':novelty.get('novelty','uncertain'),
                        'prior_alias':next((j for j,p in enumerate(priors) if p['id']==novelty.get('prior_id')),None)}
            if stage == 'judge' and data.get('wire_protocol') in ('story-v2-simple','story-v2-roles','story-v2-roles-context','story-v2-grouped'):
                protocol_for(data).enrich_target(target)
            payload['targets'].append(target)
        tasks.append(Task(week.spec['id'],stage,phase,payload,identities,aliases))
    return tasks


def review_task(task,errors):
    failed={int(i) for i in errors}
    payload=copy.deepcopy(task.payload)
    payload['targets']=[r for r in payload['targets'] if r['i'] in failed]
    payload['validation_feedback']={str(i):errors[str(i)] for i in sorted(failed)}
    return Task(task.week,task.stage,'review',payload,
        {i:v for i,v in task.source_ids.items() if i in failed},
        {i:v for i,v in task.prior_ids.items() if i in failed},task.identity)


def apply_outcomes(tasks,outcomes,weeks,data):
    for task,out in zip(tasks,outcomes):
        week=weeks[task.week]
        for key,value in out['valid'].items():
            i=int(key);ident=task.source_ids[i]
            if ident in week.results[task.stage]:raise ValueError('Attempted to re-judge a completed decision')
            value=copy.deepcopy(value)
            if task.stage=='dedup':
                alias=value.pop('prior_alias');value['prior_id']=task.prior_ids[i].get(alias)
            if task.stage=='judge':value['prior_ids']=[task.prior_ids[i][p] for p in value.pop('prior_aliases')]
            cutoff=max(data['worldview']['state_as_of_utc'],*(r['at'] for r in task.payload['targets']))
            value.update(classification_available_at_utc=out['validation_available_at_utc'],
                model_response_available_at_utc=out['available_at_utc'],
                classification_context_cutoff_utc=cutoff,worldview_as_of_utc=data['worldview']['state_as_of_utc'],
                worldview_context_hash=digest(data['worldview']),
                processing_phase=task.phase,processing_status='completed',
                model=out['model'],requested_provider=out['requested_provider'],actual_provider=out['actual_provider'],
                advertised_quantization=out['advertised_quantization'],prompt_version=protocol_for(data).VERSION,
                prompt_hash=digest(protocol_for(data).prompt(task.stage,data['instrument'],data['criteria'][task.stage])),
                source_task_id=task.identity,review_of_task_id=task.original_id)
            week.results[task.stage][ident]=value
            week.failed[task.stage].pop(ident,None)
        for key,error in out['errors'].items():
            week.failed[task.stage][task.source_ids[int(key)]]={'error':error,'phase':task.phase,'task_hash':task.identity}


def export(root,data,weeks,dispatcher,policy):
    counts=Counter();topic_pending=0;dedup_pending=0;all_judged=[];raw_count=0
    for week in weeks.values():
        raw_count+=len(week.spec['messages'])
        selected={r['id'] for r in week.selected()};retained={r['id'] for r in week.retained()}
        raw=[]
        for row in week.spec['messages']:
            first=week.first[normalized(row['text'])];value=week.results['selection'].get(first)
            raw.append({**row,'selection_input_id':first,'selection':value,
                'pending':value is None or value['action']=='Q',
                'processing_error':week.failed['selection'].get(first),
                'exact_text_relevance_inherited':first!=row['id']})
        topic_pending+=sum(r['pending'] for r in raw if not r['exact_text_relevance_inherited'])
        rows(root/'weeks'/week.spec['id']/'routes.jsonl',raw)
        for stage in protocol.STAGES:
            output=[]
            ids=set(week.results[stage]) | set(week.failed[stage])
            for ident in sorted(ids,key=lambda i:order(week.records[i])):
                value=week.results[stage].get(ident)
                record={**week.records[ident],**(value or {}),'stage':stage,
                    'processing_status':'completed' if value else 'processing_failed',
                    'processing_error':week.failed[stage].get(ident)}
                if stage=='judge':
                    record.update(strength=(value or {}).get('strength','pending'),
                        classification=(value or {}).get('strength') if (value or {}).get('strength')!='pending' else None,
                        pending=value is None or value['strength']=='pending',
                        actionable=None,
                        suppressed_after_dedup_review=ident not in retained,
                        dedup_review_required=ident in selected and (ident not in week.results['dedup'] or week.results['dedup'][ident]['novelty']=='uncertain'))
                    if ident in retained:counts[record['strength']]+=1;all_judged.append(record)
                output.append(record)
            rows(root/'weeks'/week.spec['id']/f'{stage}.jsonl',output)
        dedup_pending+=sum(i not in week.results['dedup'] or week.results['dedup'][i]['novelty']=='uncertain' for i in selected)
    rows(root/'judgments.jsonl',sorted(all_judged,key=order))
    rows(root/'high.jsonl',[r for r in sorted(all_judged,key=order) if r['strength']=='high'])
    rows(root/'pending.jsonl',[r for r in sorted(all_judged,key=order) if r['pending']])
    ledger=[load(p) for p in (root/'requests').glob('*/*.json') if not p.name.endswith('.journal.json')]
    summary={'version':VERSION,'instrument':data['instrument'],'model':policy.model,
        'phases':['main','review'],'raw_messages':raw_count,'classification_counts':dict(counts),
        'topic_pending':topic_pending,'dedup_pending_retained':dedup_pending,
        'requests':len(ledger),'reported_cost_usd':sum(r['usage']['cost'] for r in ledger if r['usage']['cost_basis']=='reported'),
        'unknown_charge_reserve_usd':sum(r['usage']['cost'] for r in ledger if r['usage']['cost_basis']!='reported'),
        'providers':dict(Counter(r.get('actual_provider','no_response') for r in ledger)),
        'global_peak_requests_this_invocation':dispatcher.peak,'provider_peak_this_invocation':dict(dispatcher.provider_peak),
        'Telegram_requests':0,'database_writes':0,'services_started_or_restarted':False,
        'published_results_modified':False,'automatic_financing_review':False,'review_of_review':False,
        'completed_at_utc':now(),
        'limitations':['Week rolling evidence resets; worldview is supplied frozen, not constructed or recalibrated.',
            'Main/review outputs and provider/quantization provenance survive. Valid uncertainty is not re-judged.',
            'Earlier representatives can be inferred relevant from a validated repeat. Cross-day exact-wording suppression is unchanged.',
            'Recovered upstream decisions first enter downstream processing during review; their failures remain pending.']}
    if policy.backend=='zcode_cli':
        summary.update(backend='zcode_cli',actual_inference_requests=sum(r.get('inference_requests',0) for r in ledger),
                       subscription_quota_delta=None,
                       billing_note='Subscription credits are unreported; zero cash placeholders are not measured charges')
    if policy.backend=='claude_cli':
        summary.update(backend='claude_cli',subscription_quota_delta=None,
                       billing_note='Subscription usage; nominal API values are not actual charges')
    save(root/'summary.json',summary)
    return summary


def run(source,root,key_file,policy=Policy(),*,execute=False,executor_factory=ProcessPoolExecutor,transport=http_once):
    root=Path(root);data,recipe=freeze(source,root,policy)
    if not execute:
        plan={'version':VERSION,'mode':'plan_only','weeks':len(data['weeks']),
            'raw_messages':sum(len(w['messages']) for w in data['weeks']),'global_workers':policy.workers,
            'batch_size':policy.batch_size,'passes':['main','review'],'provider_profiles':[asdict(p) for p in policy.providers],
            'LLM_calls':0,'worldview_constructed':False,'published_results_modified':False}
        if policy.backend in ('zcode_cli','claude_cli'):plan['backend']=policy.backend
        save(root/'plan.json',plan);return plan
    if (root/'complete.json').exists():
        marker=load(root/'complete.json')
        if marker['recipe_hash']!=digest(recipe) or marker['summary_hash']!=digest(load(root/'summary.json')):
            raise ValueError('Corrupt completed run')
        return load(root/'summary.json')
    if transport is http_once and policy.backend!='claude_cli' and (key_file is None or not Path(key_file).is_file()):
        raise ValueError('Execution requires an existing private key file')
    weeks={w['id']:Week(w) for w in data['weeks']}
    dispatch=Dispatcher(root,data,policy,key_file,transport=transport)
    failed_tasks={stage:[] for stage in protocol.STAGES}
    factory_kwargs={'max_workers':policy.workers}
    if executor_factory is ProcessPoolExecutor:factory_kwargs['mp_context']=multiprocessing.get_context('spawn')
    with executor_factory(**factory_kwargs) as pool:
        for phase in ('main','review'):
            save(root/'phase.json',{'phase':phase,'started_at_utc':now()})
            print(json.dumps({'phase':phase,'weeks':len(weeks),'workers':policy.workers}),flush=True)
            for stage in protocol.STAGES:
                pending=[]
                if phase=='review':
                    for task,errors in failed_tasks[stage]:
                        if stage=='judge':
                            retained={r['id'] for r in weeks[task.week].retained()}
                            errors={i:e for i,e in errors.items() if task.source_ids[int(i)] in retained}
                        if errors:pending.append(review_task(task,errors))
                already={ident for t in pending for ident in t.source_ids.values()}
                sources={}
                for ident,week in weeks.items():
                    if stage=='selection':eligible=week.unique if phase=='main' else []
                    elif stage=='dedup':
                        for row in week.selected():
                            if row['id'] in week.exact and row['id'] not in week.results['dedup']:
                                week.results['dedup'][row['id']]={'novelty':'repeat','prior_id':week.exact[row['id']],
                                    'processing_status':'completed','processing_phase':'local_exact','repeat_proof':None}
                        eligible=week.selected()
                    else:eligible=week.retained()
                    sources[ident]=[r for r in eligible if r['id'] not in week.results[stage] and r['id'] not in already]
                # Judge waves preserve earlier-only rolling evidence; waves from
                # different weeks share the same global pool concurrently.
                while pending or any(sources.values()):
                    tasks=pending;pending=[]
                    for ident,available in sources.items():
                        take=policy.judge_wave_size if stage=='judge' else len(available)
                        tasks.extend(make_tasks(weeks[ident],stage,phase,available[:take],data,policy))
                        sources[ident]=available[take:]
                    if not tasks:break
                    outcomes=dispatch.run(tasks,pool)
                    apply_outcomes(tasks,outcomes,weeks,data)
                    if phase=='main':
                        failed_tasks[stage].extend((t,o['errors']) for t,o in zip(tasks,outcomes) if o['errors'])
                    save(root/'progress.json',{'phase':phase,'stage':stage,
                        'completed_batches':sum(1 for _ in (root/'batches').glob('*/*.json')),
                        'failed_targets':sum(len(w.failed[s]) for w in weeks.values() for s in protocol.STAGES),
                        'updated_at_utc':now()})
            export(root,data,weeks,dispatch,policy)
    summary=export(root,data,weeks,dispatch,policy)
    save(root/'complete.json',{'recipe_hash':digest(recipe),'summary_hash':digest(summary),'completed_at_utc':now()})
    return summary


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input',type=Path,required=True,help='Frozen cached weeks + worldview + asset criteria JSON')
    parser.add_argument('--output',type=Path,required=True,help='New analysis directory; never an existing publication')
    parser.add_argument('--policy',type=Path,help='Execution/provider policy JSON')
    parser.add_argument('--backend',choices=['openrouter','zcode_cli','claude_cli'],help='Explicit backend required for inference; no fallback')
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--plan',action='store_true',help='Validate/freeze files only; zero LLM calls')
    mode.add_argument('--execute',action='store_true',help='Explicitly enable future paid inference')
    parser.add_argument('--key-file',type=Path)
    args=parser.parse_args()
    if args.execute and args.backend!='claude_cli' and args.key_file is None:parser.error('--execute requires --key-file')
    if args.execute and args.backend is None:parser.error('--execute requires explicit --backend')
    policy=policy_from_json(load(args.policy)) if args.policy else zcode_policy() if args.backend=='zcode_cli' else claude_policy() if args.backend=='claude_cli' else Policy()
    if args.backend is not None and policy.backend!=args.backend:parser.error('--backend differs from policy; no fallback')
    print(json.dumps(run(load(args.input),args.output,args.key_file,policy,execute=args.execute),indent=2))


if __name__=='__main__':main()
