"""Deterministic five-minute capacity learning; no network or inference."""
import copy

VERSION='capacity-learning/v1-five-minute-three-probes'


def initial(now, start=8, maximum=10, interval=300):
    if not 1<=start<=maximum<=10 or interval<=0:raise ValueError('Invalid capacity policy')
    return dict(current=start,maximum=maximum,interval=interval,freeze_until=now+interval,
        confirmed=None,failed_probe_level=None,failed_probe_count=0,learned_limit=None,
        probe_level=None,level_since=None,healthy_completions=0,generation=0)


class Capacity:
    def __init__(self,state):
        self.state=copy.deepcopy(state)
        s=self.state
        if not 1<=s['current']<=s['maximum']<=10:raise ValueError('Invalid persisted concurrency')
        if s['learned_limit'] is not None and not 1<=s['current']<=s['learned_limit']<=s['maximum']:
            raise ValueError('Invalid learned limit')

    def pause(self):
        self.state.update(level_since=None,healthy_completions=0)

    def dispatch(self,now,active):
        s=self.state
        if active>=s['current'] and s['level_since'] is None:
            s['level_since']=now

    def success(self,journal):
        s=self.state
        if (s['level_since'] is not None and journal.get('learning_generation')==s['generation']
                and journal.get('capacity_limit')==s['current']):
            s['healthy_completions']+=1

    def tick(self,now,work_waiting):
        s=self.state;before=copy.deepcopy(s)
        if s['level_since'] is None or not s['healthy_completions'] or now-s['level_since']<s['interval']:
            return None
        if s['confirmed'] is None or s['current']>s['confirmed']:
            s['confirmed']=s['current']
        if s['confirmed']==s['maximum']:
            s['learned_limit']=s['maximum']
        if s['failed_probe_level']==s['current']:
            s.update(failed_probe_level=None,failed_probe_count=0)
        s['probe_level']=None
        limit=s['learned_limit'] if s['learned_limit'] is not None else s['maximum']
        if work_waiting and now>=s['freeze_until'] and s['current']<limit:
            s['current']+=1;s['generation']+=1
            s['probe_level']=s['current'] if s['learned_limit'] is None and s['current']>s['confirmed'] else None
            s.update(level_since=None,healthy_completions=0,freeze_until=now+s['interval'])
        return dict(before=before,after=copy.deepcopy(s)) if s!=before else None

    def incident(self,now,new_incident=True):
        s=self.state
        if new_incident:
            target=s['probe_level']
            if target is not None and s['confirmed'] is not None and target>s['confirmed']:
                count=s['failed_probe_count']+1 if s['failed_probe_level']==target else 1
                s.update(failed_probe_level=target,failed_probe_count=count)
                if count>=3:s['learned_limit']=s['confirmed']
            s['current']=max(1,s['current']-1)
            if s['learned_limit'] is not None:s['current']=min(s['current'],s['learned_limit'])
            s['generation']+=1;s['probe_level']=None
            self.pause()
        s['freeze_until']=max(s['freeze_until'],now+s['interval'])
        return copy.deepcopy(s)
