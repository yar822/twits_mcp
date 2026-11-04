"""Opt-in versioned CLI dispatcher: bounded 429 recovery, no provider fallback.

The v1 dispatcher, routes, requests, body builders, worker pool and transports
remain unchanged. Importing this module never starts inference.
"""
from collections import deque
from concurrent.futures import FIRST_COMPLETED, wait
from dataclasses import asdict, dataclass
import math
from pathlib import Path
import time

from .pool_capacity_v2 import RequestDispatcher, ProviderRoute, Request, digest, load
from .capacity_learning_v1 import Capacity,initial
from .files import save, now
from .prompt_layout import FIXED, request_prefix_key

VERSION = 'shared-rate-recovery-pool/v6-explicit-service-error'


@dataclass(frozen=True)
class RetryPolicy:
    max_attempts: int = 4
    max_requests: int = 592
    base_delay_seconds: float = 2.
    max_backoff_seconds: float = 60.
    successes_to_restore_one: int = 10

    def __post_init__(self):
        for value, low, high in ((self.max_attempts, 1, 10), (self.max_requests, 1, 1000000),
                                 (self.successes_to_restore_one, 1, 1000000)):
            if type(value) is not int or not low <= value <= high:
                raise ValueError('Invalid finite retry policy')
        for value in (self.base_delay_seconds, self.max_backoff_seconds):
            if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
                raise ValueError('Invalid retry delay')
        if self.max_backoff_seconds < self.base_delay_seconds:
            raise ValueError('Backoff cap precedes initial delay')


def completed(response):
    return (response.get('http_status') == 200 and not response.get('timed_out')
            and (response.get('completion_confirmed') is True
                 or response.get('wind_failure_scope') == 'completed_output'))


def rate_limited(response):
    return (response.get('http_status') == 429 and response.get('raw') is None
            and not response.get('timed_out')
            and response.get('delivery_status') == 'http_response_received')


def retryable_presend(response):
    failures=response.get('transport_failures') or []
    return (response.get('http_status') is None and not response.get('timed_out')
            and response.get('delivery_status')=='not_sent'
            and response.get('transport_error_code') in ('ECONNRESET','ETIMEDOUT','EAI_AGAIN','ECONNREFUSED','UND_ERR_CONNECT_TIMEOUT')
            and bool(failures) and all(f.get('safePreSend') is True for f in failures))



def retryable_service(response,path,attempt):
    # This is an explicit provider error, NOT proof that inference was unbilled.
    if not (attempt==1 and response.get('http_status')==500
            and str(response.get('code'))=='1234' and response.get('raw') is None
            and not response.get('timed_out') and response.get('completion_confirmed') is False
            and response.get('delivery_status')=='http_response_received'):
        return False
    folder=Path(path).with_suffix('')
    try:
        text=(folder/'response_text.txt').read_text(encoding='utf-8')
        event=__import__('json').loads((folder/'response.sse').read_text(encoding='utf-8'))
        return (not text.strip() and event.get('type')=='error'
            and event.get('error',{}).get('type')=='api_error'
            and str(event['error'].get('code'))=='1234'
            and 'Internal network failure' in event['error'].get('message',''))
    except (OSError,ValueError,TypeError):
        return False

class RateRecoveryDispatcher(RequestDispatcher):
    """Same shared scheduler contract, with durable CLI rate-limit recovery.

One exact-prefix owner keeps its warming slot across retry/cooldown. Completed
outputs (including malformed JSON) are never retried as transport failures.
Uncertain delivery is held. Auth/budget/persistent failures drain then stop.
"""
    def __init__(self, *args, retry_policy=RetryPolicy(), wall_time=time.time,
                 sleep=time.sleep, **kwargs):
        super().__init__(*args, **kwargs)
        if self.policy.backend != 'zcode_cli' or len(self.policy.providers) != 1:
            raise ValueError('Rate recovery v2 requires one explicit ZCode route')
        self.retry_policy = retry_policy
        self.wall_time, self.sleep = wall_time, sleep
        self.state_path = self.root/'rate_recovery_state.json'
        self.boundary = digest(dict(version=VERSION, policy=asdict(self.policy), retry=asdict(retry_policy)))
        self.retry_until = {p.slug: 0. for p in self.policy.providers}
        self.capacity={p.slug:Capacity(initial(self.wall_time(),start=min(8,p.concurrency),maximum=p.concurrency)) for p in self.policy.providers}
        for slug,c in self.capacity.items():self.limits[slug]=c.state['current']
        self.episode_started = {p.slug: None for p in self.policy.providers}
        self.applied_events = 0
        self.halt = None
        self.launched = len(list((self.root/'requests').glob('*/*.journal.json')))
        # A successful, completed stream warms a prefix even if its JSON needs
        # local parsing; partial/uncertain HTTP200 does not warm followers.
        self.warmed_prefixes = set()
        for path in (self.root/'requests').glob('*/*.json'):
            if path.name.endswith('.journal.json'):
                continue
            response = load(path)
            if completed(response) and self.policy.prompt_layout == FIXED:
                self.warmed_prefixes.add(request_prefix_key(response['body'], response['requested_provider']))
        if self.state_path.exists():
            state = load(self.state_path)
            if state['boundary'] != self.boundary:
                raise ValueError('Recovery policy changed; use a new frozen run')
            self.limits.update(state['limits'])
            self.retry_until.update(state['retry_until'])
            self.successes.update(state['successes'])
            self.halt = state['halt']
            self.capacity={slug:Capacity(value) for slug,value in state['capacity'].items()}
            for capacity in self.capacity.values():capacity.pause()
            self.episode_started.update(state['episode_started'])
            self.applied_events = state['applied_events']
            for provider in self.policy.providers:
                slug=provider.slug
                if self.limits[slug]!=self.capacity[slug].state['current'] or self.capacity[slug].state['maximum']!=provider.concurrency:
                    raise ValueError('Persisted capacity policy differs')

    def checkpoint_state(self):
        save(self.state_path,dict(boundary=self.boundary,limits=dict(self.limits),retry_until=self.retry_until,
            successes=dict(self.successes),halt=self.halt,capacity={slug:c.state for slug,c in self.capacity.items()},
            episode_started=self.episode_started,applied_events=self.applied_events))

    def capacity_tick(self,work_waiting):
        for slug,c in self.capacity.items():
            change=c.tick(self.wall_time(),work_waiting)
            if change:
                self.limits[slug]=c.state['current']
                directory=self.root/'capacity_events';directory.mkdir(parents=True,exist_ok=True)
                save(directory/(str(time.time_ns())+'.json'),dict(at_utc=now(),provider=slug,**change))
                self.checkpoint_state()

    def choose(self, task, attempted):
        if any(self.wall_time() < until for until in self.retry_until.values()):
            return None
        return super().choose(task, attempted)

    def retry_event(self, task, provider, attempt, response):
        path = self.root/'rate_retries'/task.identity/(str(attempt)+'.json')
        if path.exists():
            event = load(path)
            if event['response_sha256'] != digest(response):
                raise ValueError('Rate-rejection evidence changed')
        else:
            retry_after = response.get('retry_after_seconds', 0)
            try:
                retry_after = float(retry_after)
                if not math.isfinite(retry_after) or retry_after < 0:
                    retry_after = 0.
            except (ValueError, TypeError):
                retry_after = 0.
            backoff = min(self.retry_policy.max_backoff_seconds,
                self.retry_policy.base_delay_seconds * 2**(attempt-1))
            slug = provider.slug
            journal = load(self.root/'requests'/task.identity/(str(attempt)+'.journal.json'))
            submitted = journal['submitted_at']
            previous = self.episode_started[slug]
            new_incident = previous is None or submitted > previous
            before=self.capacity[slug].state.copy()
            after=self.capacity[slug].incident(self.wall_time(),new_incident)
            event=dict(request_id=task.identity,attempt=attempt,reason='HTTP429',sequence=self.applied_events+1,
                response_sha256=digest(response),response_completed_at=response['available_at_utc'],
                retry_after_seconds=retry_after,backoff_seconds=backoff,not_before=self.wall_time()+max(retry_after,backoff),
                concurrency_before=before['current'],concurrency_after=after['current'],
                new_incident=new_incident,capacity_before=before,capacity_after=after,
                episode_started_after=self.wall_time() if new_incident else previous,max_attempts=self.retry_policy.max_attempts)
            save(path,event)
        if event['sequence']>self.applied_events:
            if event['sequence']!=self.applied_events+1:raise ValueError('Rate event sequence gap')
            slug=provider.slug
            self.capacity[slug]=Capacity(event['capacity_after']);self.limits[slug]=self.capacity[slug].state['current']
            self.retry_until[slug]=max(self.retry_until[slug],event['not_before'])
            self.successes[slug]=0;self.episode_started[slug]=event['episode_started_after'];self.applied_events=event['sequence']
            self.checkpoint_state()
        return attempt < self.retry_policy.max_attempts

    def presend_retry(self,task,provider,attempt,response):
        prior=getattr(self,'prior_attempts',{}).get(task.identity,0)
        if attempt+prior>=self.retry_policy.max_attempts:
            self.halt='Safe-pre-send retry budget exhausted'
            self.checkpoint_state()
            return False
        service=retryable_service(response,self.root/'requests'/task.identity/(str(attempt)+'.json'),attempt)
        path=self.root/('service_retries' if service else 'transport_retries')/task.identity/(str(attempt)+'.json')
        if path.exists():
            event=load(path)
            if event['response_sha256']!=digest(response):raise ValueError('Transport evidence changed')
        else:
            delay=min(self.retry_policy.max_backoff_seconds,self.retry_policy.base_delay_seconds*2**(attempt-1))
            event=dict(request_id=task.identity,attempt=attempt,next_attempt=attempt+1,prior_context_attempts=prior,
                       reason=('Explicit HTTP500/1234 internal network error; possible duplicate inference/charge' if service else 'Proven safe-pre-send '+response['transport_error_code']),response_sha256=digest(response),
                       not_before=self.wall_time()+delay,max_attempts=self.retry_policy.max_attempts)
            save(path,event)
        self.retry_until[provider.slug]=max(self.retry_until[provider.slug],event['not_before'])
        self.capacity[provider.slug].pause()
        self.checkpoint_state()
        return True

    def finish_response(self, task, response, path, attempt):
        outcome = super().finish(task, response)
        if completed(response):
            outcome['status'] = 'completed'
        outcome.update(response_path=path.relative_to(self.root).as_posix(), attempt=attempt,
                       response_sha256=digest(response))
        outcome['outcome_hash'] = digest({k: v for k, v in outcome.items() if k != 'outcome_hash'})
        save(self.result_path(task), outcome)
        return outcome

    def cached(self, task):
        path = self.result_path(task)
        if not path.exists():
            return None
        outcome = load(path)
        if outcome.get('task_hash') != task.identity or outcome.get('outcome_hash') != digest({k:v for k,v in outcome.items() if k!='outcome_hash'}):
            raise ValueError('Corrupt request checkpoint')
        response_path = (self.root/outcome['response_path']).resolve()
        expected = (self.root/'requests'/task.identity/(str(outcome['attempt'])+'.json')).resolve()
        if response_path != expected:
            raise ValueError('Checkpoint response path differs')
        response = load(response_path)
        journal = load(response_path.with_name(str(outcome['attempt'])+'.journal.json'))
        provider = ProviderRoute(**journal['provider'])
        if (outcome['response_sha256'] != digest(response) or journal['body'] != self.body_factory(task,provider)
                or response.get('body') != journal['body'] or journal['task_hash'] != task.identity):
            raise ValueError('Cached body or response changed')
        return outcome

    def run(self, tasks, pool):
        tasks = list(tasks)
        if any(not isinstance(t,Request) for t in tasks) or len({t.identity for t in tasks}) != len(tasks):
            raise ValueError('Unique Request identities required before dispatch')
        if self.halt:
            raise RuntimeError(self.halt+'; checkpoints retained')
        output, queues = {}, {}
        for task in tasks:
            saved = self.cached(task)
            if saved is not None:
                response_path=self.root/saved['response_path']
                response=load(response_path)
                if saved.get('status')!='completed' and (retryable_presend(response) or retryable_service(response,response_path,saved['attempt'])):
                    journal=load(response_path.with_name(str(saved['attempt'])+'.journal.json'))
                    provider=ProviderRoute(**journal['provider'])
                    if self.presend_retry(task,provider,saved['attempt'],response):
                        queues.setdefault(task.group,deque()).append((task,saved['attempt']+1))
                        continue
                output[task.identity] = saved
            else:
                queues.setdefault(task.group,deque()).append((task,1))
        ready = deque()
        while any(queues.values()):
            for queue in queues.values():
                if queue:
                    ready.append(queue.popleft())
        active, warming = {}, {}

        def consume(task, provider, attempt, response, response_path, prefix, journal):
            if str(response.get('code'))=='1308' or response.get('error_type')=='quota':
                self.halt='Subscription quota exhausted; checkpoints retained'
            elif retryable_presend(response) or retryable_service(response,response_path,attempt):
                if self.presend_retry(task,provider,attempt,response):
                    ready.appendleft((task,attempt+1))
                    return
            elif rate_limited(response):
                if self.retry_event(task,provider,attempt,response):
                    ready.appendleft((task,attempt+1))
                    return
                self.halt = 'HTTP429 retry attempts exhausted'
            elif response.get('http_status') in (401,402,403) or response.get('fatal_backend'):
                self.halt = 'Selected backend failed HTTP_'+str(response.get('http_status'))
            if completed(response):
                if prefix:
                    self.warmed_prefixes.add(prefix)
                self.capacity[provider.slug].success(journal)
            if prefix and warming.get(prefix) == task.identity:
                warming.pop(prefix)
            output[task.identity] = self.finish_response(task,response,response_path,attempt)
            self.checkpoint_state()

        paused = False
        while ready or active:
            paused = paused or (self.root/'pause_requested.json').exists()
            if not paused and not self.halt:self.capacity_tick(bool(ready))
            for _ in range(len(ready)):
                if paused or self.halt or len(active) >= self.policy.workers:
                    break
                task, attempt = ready.popleft()
                provider = self.choose(task,[])
                if provider is None:
                    ready.append((task,attempt))
                    continue
                body = self.body_factory(task,provider)
                if body.get('model') != self.policy.model:
                    raise ValueError('Request body differs from selected model')
                prefix = request_prefix_key(body,provider.slug) if self.policy.prompt_layout==FIXED else None
                if prefix and prefix not in self.warmed_prefixes and warming.get(prefix,task.identity) != task.identity:
                    ready.append((task,attempt))
                    continue
                directory = self.root/'requests'/task.identity
                response_path = directory/(str(attempt)+'.json')
                journal_path = directory/(str(attempt)+'.journal.json')
                if journal_path.exists():
                    journal = load(journal_path)
                    if journal['task_hash'] != task.identity or journal['body'] != body or journal['phase'] != task.phase or journal['provider'] != asdict(provider):
                        raise ValueError('Request journal differs from frozen request')
                    if response_path.exists():
                        response = load(response_path)
                        if response.get('body') != body or response.get('task_hash') != task.identity:
                            raise ValueError('Transport response identity differs')
                    else:
                        response = dict(task_hash=task.identity,body=body,raw=None,
                            error='Interrupted request; delivery/charge unknown',
                            delivery_status='unknown',wind_failure_scope='uncertain_delivery',
                            requested_provider=provider.slug,available_at_utc=now(),
                            usage=dict(cost=self.policy.unknown_charge_reserve_usd,cost_basis='unknown_charge_reserve'))
                        save(response_path,response)
                        self.spent += self.policy.unknown_charge_reserve_usd
                    if prefix and prefix not in self.warmed_prefixes:
                        warming[prefix] = task.identity
                    consume(task,provider,attempt,response,response_path,prefix,journal)
                    continue
                if response_path.exists():
                    raise ValueError('Response exists without request journal')
                if self.launched >= self.retry_policy.max_requests:
                    self.halt = 'Finite request budget reached'
                    self.checkpoint_state()
                    break
                # Reuse v1's conservative cost reservation for active CLI slots.
                estimate = max(self.policy.unknown_charge_reserve_usd,
                    ((len(__import__('json').dumps(body,ensure_ascii=False).encode())+256)*self.policy.input_price_cap_per_million
                     +body['max_tokens']*self.policy.output_price_cap_per_million)/1e6)
                if self.spent+sum(item[-1] for item in active.values())+estimate > self.policy.max_cost_usd:
                    self.halt = 'Finite run budget reached'
                    self.checkpoint_state()
                    break
                journal = dict(provider=asdict(provider),body=body,task_hash=task.identity,
                               phase=task.phase,submitted_at=self.wall_time(),
                               learning_generation=self.capacity[provider.slug].state['generation'],
                               capacity_limit=self.limits[provider.slug])
                save(journal_path,journal)
                self.launched += 1
                future = pool.submit(self.transport,(body,provider,str(self.key_file),str(response_path),
                    self.policy.timeout_seconds,self.policy.unknown_charge_reserve_usd,self.request_context(task)))
                active[future] = (task,provider,attempt,response_path,prefix,journal,estimate)
                self.active[provider.slug] += 1
                self.capacity[provider.slug].dispatch(self.wall_time(),self.active[provider.slug])
                self.checkpoint_state()
                self.affinity.setdefault(task.group,provider.slug)
                if prefix and prefix not in self.warmed_prefixes:
                    warming[prefix] = task.identity
                self.peak = max(self.peak,len(active))
                self.provider_peak[provider.slug] = max(self.provider_peak[provider.slug],self.active[provider.slug])
            if not active:
                if paused or self.halt:
                    break
                if ready:
                    self.sleep(min(.1,max(.001,min(self.retry_until.values())-self.wall_time())))
                continue
            done,_ = wait(active,return_when=FIRST_COMPLETED)
            for future in done:
                task,provider,attempt,path,prefix,journal,_ = active.pop(future)
                self.active[provider.slug] -= 1
                response = future.result()
                self.requests += 1
                self.spent += response['usage']['cost']
                if response.get('body') != journal['body'] or response.get('task_hash') != task.identity:
                    raise ValueError('Transport response identity differs')
                consume(task,provider,attempt,response,path,prefix,journal)
        for capacity in self.capacity.values():capacity.pause()
        self.checkpoint_state()
        if paused:
            raise RuntimeError('Operator pause; in-flight requests drained and checkpoints retained')
        if self.halt:
            raise RuntimeError(self.halt+'; checkpoints retained; no fallback')
        return [output[t.identity] for t in tasks]
