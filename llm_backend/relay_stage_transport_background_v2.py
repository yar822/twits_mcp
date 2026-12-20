"""Background ZCode stage task waiting on shared admission, never holding an API slot."""
from dataclasses import dataclass
import json
import os
from pathlib import Path
import shutil
import time
from llm_backend.relay_transport import make_executor as shared_make_executor
from llm_backend.sse_terminal_response_v1 import TerminalConnection

def make_executor(**options):
    if options.get("transport") == "python_api": options["connection_factory"] = TerminalConnection
    return shared_make_executor(**options)

from .relay_transport import resolve_transport
from .relay.client import Scheduler
from . import rate_limit
from .files import digest,save,now

@dataclass
class ZCodeCLI:
    binding: dict
    runtime: str
    scheduler_policy: dict
    job_id: str
    normal_interval_ms: int=1000
    max_connect_attempts: int=3
    allow_json_commentary: bool=True
    local_transport_delay_ms: int=5000
    transport: str | None=None

    def __post_init__(self):
        if self.binding['backend']not in('claude_cli','openrouter'):self.transport=resolve_transport(self.transport)

    def __call__(self,args):
        body,provider,key_file,output,timeout,reserve,context=args
        from llm_backend.relay_backend_v5 import scheduler as backend_scheduler
        scheduler=backend_scheduler(self.binding,self.runtime,key_file=key_file)
        root=Path(output).with_suffix('');root.mkdir(parents=True,exist_ok=False)
        eligible=0;all_events=[];attempts=[];result=None
        for number in range(1,self.max_connect_attempts+1):
            task_id=digest(dict(request=context['task_hash'],connection=number))
            scheduler.call('register',self.job_id,os.getpid(),1)
            scheduler.call('enqueue',dict(id=task_id,jobId=self.job_id,eligibleAt=eligible*1000))
            began=time.time()
            while True:
                scheduler.call('register',self.job_id,os.getpid(),1)
                admission=scheduler.call('admit',self.job_id)
                if admission['status']=='admitted':break
                if admission['status']=='protected_stop':
                    scheduler.call('cancel',task_id)
                    return dict(raw=None,error='Shared authentication/quota stop',http_status=admission['fatal'].get('status'),fatal_backend=True,delivery_status='not_sent',available_at_utc=now(),inference_requests=0,connection_attempts=0)
                if time.time()-began>timeout:
                    scheduler.call('cancel',task_id)
                    return dict(raw=None,error='Scheduler admission deadline',fatal_backend=False,delivery_status='not_sent',available_at_utc=now(),inference_requests=0,connection_attempts=0)
                time.sleep(.2)
            child=root/f'connection_{number:02}.json'
            executor=make_executor(binding=self.binding,scheduler=scheduler,transport=self.transport,max_connect_attempts=1,normal_interval_ms=self.normal_interval_ms,allow_json_commentary=self.allow_json_commentary,
                scheduler_policy=self.scheduler_policy,scheduler_lease=admission['lease']['id'],connect_timeout_ms=self.scheduler_policy['connectTimeoutMs'])
            result=executor((body,provider,key_file,child,timeout,reserve,context));attempts.append(result)
            folder=child.with_suffix('')
            events=[json.loads(l)for l in(folder/'audit.jsonl').read_text().splitlines()if l.strip()]
            all_events.extend(events)
            for name in ['response_text.txt','response_metadata.json','response.sse','stderr.redacted.txt']:
                if(folder/name).exists():shutil.copyfile(folder/name,root/name)
            (root/'audit.jsonl').write_text(''.join(json.dumps(e)+'\n'for e in all_events),encoding='utf8')
            meta=json.loads((folder/'response_metadata.json').read_bytes())if(folder/'response_metadata.json').exists()else{}
            if result.get('http_status')==200 and meta.get('stop_reason')=='end_turn':scheduler.call('healthy',admission['lease']['id'])
            safe=result.get('delivery_status')=='not_sent'and events and not any(e.get('event')=='model_response'for e in events)and (
                any(e.get('event')=='admission_denied'for e in events)or all(e.get('safePreSend')is True for e in events if e.get('event')=='transport_error')and any(e.get('event')=='transport_error'for e in events))
            if not safe:break
            eligible=time.time()+self.scheduler_policy['networkRetryDelaysMs'][min(number-1,1)]/1000
        result.update(connection_attempts=sum(a.get('connection_attempts',0)for a in attempts),inference_requests=sum(a.get('inference_requests',0)for a in attempts),scheduler_connections=len(attempts))
        save(output,result)
        return result
