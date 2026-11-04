"""Checkpoint-owned capacity learning for finite light judging jobs."""
from datetime import datetime
import math
import time

from llm_backend.capacity_learning_v1 import Capacity, initial
from llm_backend.files import save, now

VERSION='light-adaptive-capacity-v1.0'


class Controller:
    def __init__(self,state,run,config,clock=time.time):
        self.state,self.run,self.config,self.clock=state,run,config,clock
        saved=state.get('capacity_learning')
        self.capacity=Capacity(saved or initial(clock(),start=config['concurrency'],maximum=config['concurrency_cap']))
        if self.capacity.state['maximum']!=config['concurrency_cap']:
            raise ValueError('Frozen capacity maximum differs from checkpoint')
        if saved:self.capacity.pause()
        self.retry_until=state.get('capacity_retry_until',0.)
        self.episode=state.get('capacity_episode_started')
        self.events=state.get('capacity_event_count',0)
        self.persist()

    def persist(self):
        with self.state.db:
            self.state.set('capacity_learning',self.capacity.state)
            self.state.set('capacity_retry_until',self.retry_until)
            self.state.set('capacity_episode_started',self.episode)
            self.state.set('capacity_event_count',self.events)
        save(self.run/'capacity_state.json',dict(version=VERSION,at_utc=now(),capacity=self.capacity.state,
             retry_not_before=self.retry_until,episode_started=self.episode,event_count=self.events))

    def tick(self,work_waiting):
        if self.clock()<self.retry_until:return 0
        change=self.capacity.tick(self.clock(),work_waiting)
        if change:
            self.events+=1
            save(self.run/'capacity_events'/f'{self.events:05}.json',dict(at_utc=now(),event='healthy_capacity',**change))
            self.persist()
        return self.capacity.state['current']

    def dispatched(self,token,active):
        journal=dict(learning_generation=self.capacity.state['generation'],capacity_limit=self.capacity.state['current'],submitted_at=self.clock())
        with self.state.db:self.state.set('capacity_request:'+token,journal)
        self.capacity.dispatch(self.clock(),active)
        self.persist()

    def success(self,request,outcome):
        journal=self.state.get('capacity_request:'+request['token'])
        # Only newly dispatched, completed native HTTP streams count; local resume receipts do not.
        if journal and outcome.get('native_completion'):
            at=datetime.fromisoformat(outcome['available_at_utc'].replace('Z','+00:00')).timestamp()
            if at>=journal['submitted_at']:self.capacity.success(journal)
        self.persist()

    def rejected(self,request,outcome):
        import json
        ids=json.loads(request['sources'])
        journal=self.state.get('capacity_request:'+request['token'],{})
        submitted=journal.get('submitted_at',self.clock())
        new_incident=self.episode is None or submitted>self.episode
        before=dict(self.capacity.state)
        self.capacity.incident(self.clock(),new_incident)
        if new_incident:self.episode=self.clock()
        attempts={sid:self.state.get('rate_rejections:'+str(sid),0)+1 for sid in ids}
        exhausted=max(attempts.values())>=self.config['max_rate_limit_attempts']
        try:
            retry_after=float(outcome.get('retry_after_seconds')or 0)
        except (ValueError,TypeError):
            retry_after=0.
        if not math.isfinite(retry_after)or retry_after<0:retry_after=0.
        backoff=min(60.,2.**min(max(attempts.values()),6))
        self.retry_until=max(self.retry_until,self.clock()+max(retry_after,backoff))
        self.capacity.pause()
        outcome.update(rate_limited=True,backend_stop=exhausted,valid=[],errors={},held={})
        if exhausted:
            outcome['held']={sid:dict(scope='backend_stop',reason='Ordinary rate-limit retry budget exhausted; explicit resume/reconciliation required')for sid in ids}
        # Source release, retry counters, request completion and learned state commit together.
        with self.state.db:
            for sid,count in attempts.items():
                self.state.set('rate_rejections:'+str(sid),count)
                if exhausted:
                    self.state.db.execute("UPDATE sources SET status='held',initial_done=1,error=?,scope='backend_stop',corrections=corrections-? WHERE id=?",
                        (outcome['held'][sid]['reason'],int(request['phase']=='correction'),sid))
                elif request['phase']=='initial':
                    self.state.db.execute("UPDATE sources SET status='untouched' WHERE id=?",(sid,))
                else:
                    self.state.db.execute("UPDATE sources SET status='technical',corrections=corrections-1,last_pass=? WHERE id=?",(request['pass']-1,sid))
            self.state.db.execute("UPDATE requests SET status='done',request_id=?,outcome=? WHERE token=?",
                (outcome.get('request_id'),json.dumps(outcome),request['token']))
            self.state.set('capacity_learning',self.capacity.state)
            self.state.set('capacity_retry_until',self.retry_until)
            self.state.set('capacity_episode_started',self.episode)
            self.events+=1;self.state.set('capacity_event_count',self.events)
        save(self.run/'capacity_events'/f'{self.events:05}.json',dict(at_utc=now(),event='ordinary_429',new_incident=new_incident,
            before=before,after=self.capacity.state,retry_after_seconds=retry_after,retry_not_before=self.retry_until,exhausted=exhausted))
        self.persist()
        return not exhausted
