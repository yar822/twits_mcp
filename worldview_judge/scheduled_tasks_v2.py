"""Workflow state only: plans, eligibility, validation and post-plan corrections."""
import json
import uuid
from llm_backend.files import digest,now

VERSION='light-scheduled-workflow-tasks-v1.1-bounded-prefetch'

class Tasks:
    def __init__(self,state,source_map,config,batch_ids):
        self.state,self.sources,self.config,self.batch_ids=state,source_map,config,batch_ids
        state.db.execute('''CREATE TABLE IF NOT EXISTS workflow_tasks(
          id TEXT PRIMARY KEY,phase TEXT NOT NULL,round INTEGER NOT NULL,ids TEXT NOT NULL,
          status TEXT NOT NULL,eligible_at REAL NOT NULL DEFAULT 0,attempts INTEGER NOT NULL DEFAULT 0,
          first_done INTEGER NOT NULL DEFAULT 0,scheduler_id TEXT,request_token TEXT)''')
        if not state.get('workflow_tasks_initialized',False):
            with state.db:
                self.add([r['id']for r in state.all_sources()if r['status']=='untouched'],'initial',0)
                state.set('workflow_tasks_initialized',True)
    def all(self):return [dict(x)for x in self.state.db.execute('SELECT *FROM workflow_tasks ORDER BY rowid')]
    def add(self,ids,phase,number):
        for batch in self.batch_ids(ids,self.sources,self.config['batch_size'],self.config['batch_max_bytes']):
            key=digest(dict(version=VERSION,phase=phase,round=number,ids=batch))
            self.state.db.execute("INSERT OR IGNORE INTO workflow_tasks(id,phase,round,ids,status)VALUES(?,?,?,?,'ready')",(key,phase,number,json.dumps(batch)))
    def update(self,task,**fields):
        allowed={'status','eligible_at','attempts','first_done','scheduler_id','request_token'}
        if not set(fields)<=allowed:raise ValueError('Unknown workflow task field')
        with self.state.db:self.state.db.execute('UPDATE workflow_tasks SET '+','.join(k+'=?'for k in fields)+' WHERE id=?',(*fields.values(),task['id']))
    def queue(self,scheduler,job_id,clock):
        queued=sum(t['status']=='queued'for t in self.all())
        maximum=2*self.config['concurrency_cap']
        for task in self.all():
            if queued>=maximum:break
            if task['status']!='ready'or task['eligible_at']>clock():continue
            token=task['scheduler_id']or uuid.uuid4().hex
            if not task['scheduler_id']:self.update(task,scheduler_id=token)
            scheduler.call('enqueue',dict(id=token,jobId=job_id,eligibleAt=task['eligible_at']*1000))
            self.update(task,status='queued',scheduler_id=token);queued+=1
    def by_scheduler_id(self,token):return dict(self.state.db.execute('SELECT *FROM workflow_tasks WHERE scheduler_id=?',(token,)).fetchone())
    def claim(self,task):
        token=uuid.uuid4().hex;ids=json.loads(task['ids']);state=self.state
        with state.db:
            state.db.execute('INSERT INTO requests(token,phase,pass,sources,created)VALUES(?,?,?,?,?)',(token,task['phase'],task['round'],task['ids'],now()))
            for sid in ids:
                row=state.db.execute('SELECT *FROM sources WHERE id=?',(sid,)).fetchone()
                if row['status']!=('untouched'if task['phase']=='initial'else'technical'):raise ValueError('Workflow would replay a noneligible source')
                if task['phase']=='correction':
                    if row['corrections']>=state.maximum or row['last_pass']>=task['round']:raise ValueError('Correction budget/pass consumed')
                    state.db.execute("UPDATE sources SET status='running',corrections=corrections+1,last_pass=?WHERE id=?",(task['round'],sid))
                else:state.db.execute("UPDATE sources SET status='running'WHERE id=?",(sid,))
            state.db.execute("UPDATE workflow_tasks SET status='executing',request_token=?WHERE id=?",(token,task['id']))
        return token
    def after_validation(self,task,outcome,clock):
        self.update(task,first_done=1)
        if outcome.get('local_transport_failure'):
            attempts=task['attempts']+1
            delay=self.config['transport_cycle_wait_seconds']if attempts>=self.config['max_connect_attempts']else self.config['network_retry_delays_seconds'][min(attempts-1,len(self.config['network_retry_delays_seconds'])-1)]
            self.update(task,status='ready',eligible_at=clock()+delay,attempts=0 if attempts>=self.config['max_connect_attempts']else attempts,scheduler_id=None,request_token=None)
        elif outcome.get('rate_limited')and not outcome.get('held'):
            self.update(task,status='ready',eligible_at=clock()+max(1,float(outcome.get('retry_after_seconds')or 0)),scheduler_id=None,request_token=None)
        else:self.update(task,status='held'if outcome.get('held')else'done')
    def corrections(self):
        rows=self.all()
        if any(t['phase']=='initial'and not t['first_done']for t in rows):return
        if any(t['phase']=='correction'and t['status']not in('done','held')for t in rows):return
        busy={sid for t in rows if t['status']not in('done','held')for sid in json.loads(t['ids'])}
        number=self.state.get('correction_pass',1)
        old=[t for t in rows if t['phase']=='correction'and t['round']==number]
        if old:number+=1
        if number>self.config['max_correction_rounds']:return
        ids=[r['id']for r in self.state.all_sources()if r['status']=='technical'and r['id']not in busy and r['corrections']<self.config['max_correction_rounds']and r['last_pass']<number]
        with self.state.db:
            if ids:self.add(ids,'correction',number);self.state.set('correction_pass',number)
    def pending(self):return any(t['status']not in('done','held')for t in self.all())
    def release_rate_limited(self,request,outcome):
        ids=json.loads(request['sources']);state=self.state
        counts={sid:state.get('rate_rejections:'+str(sid),0)+1 for sid in ids}
        exhausted=max(counts.values())>=self.config['max_rate_limit_attempts']
        if exhausted:outcome['held']={sid:dict(scope='backend_stop',reason='Rate-limit retry budget exhausted for this task')for sid in ids}
        with state.db:
            for sid,count in counts.items():
                state.set('rate_rejections:'+str(sid),count)
                state.db.execute('UPDATE sources SET status=?,initial_done=?,scope=?,error=?,corrections=corrections-?,last_pass=?WHERE id=?',
                    ('held'if exhausted else'untouched'if request['phase']=='initial'else'technical',int(exhausted or request['phase']=='correction'),
                     'backend_stop'if exhausted else None,'Rate-limit retry budget exhausted'if exhausted else None,int(request['phase']=='correction'),max(0,request['pass']-1),sid))
            state.db.execute("UPDATE requests SET status='done',request_id=?,outcome=?WHERE token=?",(outcome.get('request_id'),json.dumps(outcome),request['token']))
