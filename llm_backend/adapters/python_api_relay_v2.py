"""One direct Python HTTPS/SSE attempt under an existing Relay lease.

No scheduler, retries, credentials registry or domain judgment lives here.
"""
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
import http.client
import json
import os
from pathlib import Path
import socket
import ssl
import threading
import time

from llm_backend.files import now, save
from llm_backend.parsing import parse_stream, recover_json_object
from llm_backend.prompt_layout import cache_metrics, prefix_hash
from llm_backend.relay.client import Scheduler
from llm_backend.rate_limit import api_key_rate_directory

HOST = 'api.z.ai'
PATH = '/api/anthropic/v1/messages'


def wire_body(body):
    messages=body['messages']
    if ([m['role'] for m in messages] != ['system','user']
            or any(not isinstance(m['content'],str) for m in messages)
            or body['model'] not in ('GLM-5.3','GLM-5.3-Flash','GLM-5.4')
            or body['reasoning_effort'] not in ('low','high','max')
            or body.get('thinking') != {'type':'enabled'}):
        raise ValueError('Unsupported frozen request')
    return dict(model=body['model'],stream=True,max_tokens=body['max_tokens'],
        system=[dict(type='text',text=messages[0]['content'],cache_control={'type':'ephemeral'})],
        messages=[dict(role='user',content=[dict(type='text',text=messages[1]['content'])])],
        thinking={'type':'enabled'},output_config={'effort':body['reasoning_effort']})


def retry_after(value):
    try:return max(0,float(value))
    except (TypeError,ValueError):
        try:return max(0,parsedate_to_datetime(value).timestamp()-time.time())
        except (TypeError,ValueError,OverflowError):return 0


@dataclass
class PythonAPI:
    scheduler_lease: str
    scheduler_policy: dict
    connect_timeout_ms: int = 30000
    # Injection seams are only for isolated transport/Relay tests.
    scheduler: object = None
    connection_factory: object = None

    def __call__(self, job):
        body,provider,key_file,output,timeout,_reserve,context=job
        output=Path(output);folder=output.with_suffix('');folder.mkdir(parents=True,exist_ok=False)
        started=time.monotonic();deadline=started+timeout
        result=dict(context,body=body,raw=None,started_at_utc=now(),worker_pid=os.getpid(),
            requested_provider=provider.slug,actual_transport='python-api-relay/v2-glm54',backend='python_api',
            http_status=None,code=None,retry_after_seconds=0,delivery_status='not_sent',
            inference_requests=0,connection_attempts=0,safe_connect_retries=0,
            transport_failure_scope='request',transport_failures=[],timed_out=False,
            usage=dict(cost=0.,cost_basis='subscription_quota_unreported'),subscription_quota_delta=None)
        stop=threading.Event();beat=None;connection=None;scheduler=None;begun=False
        outcome=dict(kind='cancelled_before_send');phase='prepare';stream=''
        def audit(event,**details):
            with (folder/'audit.jsonl').open('a',encoding='utf8') as f:
                f.write(json.dumps(dict(atUtc=now(),event=event,**details))+'\n')
        def heartbeat():
            while not stop.wait(10):
                try:scheduler.call('heartbeat',self.scheduler_lease,phase)
                except Exception:
                    audit('heartbeat_failed')  # Never retry a model request here.
        def remaining():
            left=deadline-time.monotonic()
            if left<=0:raise TimeoutError('Total response deadline')
            return left
        try:
            audit('guard_installed',transport='python_api',auth='api_key',oauth=False,connectTimeoutMs=self.connect_timeout_ms,maxConnectAttempts=1,relayContract='relay-rpc-v1')
            outbound=wire_body(body)
            if provider.slug!='zcode-cli':raise ValueError('Unexpected credential/provider scope')
            key=Path(key_file).read_text(encoding='utf-8-sig').strip()
            if not 20<=len(key)<=300 or any(c.isspace() for c in key):raise ValueError('Invalid credential')
            directory=api_key_rate_directory('zcode_cli',key) # Same key budget as Node.
            scheduler=self.scheduler or Scheduler(directory)
            save(folder/'outbound_body.json',outbound)
            save(folder/'outbound_prompt.json',dict(system=outbound['system'],messages=outbound['messages']))
            result['system_prompt_hash']=prefix_hash(body['messages'])
            admission=scheduler.call('begin',self.scheduler_lease,os.getpid())
            if admission['status']!='started':
                result['admission_denied']=True
                audit('admission_denied',status=admission['status'])
            else:
                begun=True;result['relay']=admission.get('relay')
                audit('rate_slot',schedulerLease=self.scheduler_lease,relay=admission.get('relay'))
                beat=threading.Thread(target=heartbeat,daemon=True);beat.start()
                audit('model_request',number=1,model=body['model'],effort=body['reasoning_effort'],
                      maxOutputTokens=body['max_tokens'],thinking='enabled',relay=admission.get('relay'),schedulerLease=self.scheduler_lease)
                result.update(inference_requests=1,connection_attempts=1)
                phase='connect'
                factory=self.connection_factory or http.client.HTTPSConnection
                connection=factory(HOST,timeout=min(self.connect_timeout_ms/1000,remaining()),context=ssl.create_default_context())
                # Explicit connect includes verified TLS, before any HTTP bytes are sent.
                connection.connect()
                transport_socket=connection.sock
                transport_socket.settimeout(remaining())
                phase='send';result['delivery_status']='unknown'
                outcome=dict(kind='uncertain_delivery')
                connection.request('POST',PATH,body=json.dumps(outbound,ensure_ascii=False,separators=(',',':')).encode(),
                    headers={'Authorization':'Bearer '+key,'Content-Type':'application/json',
                             'anthropic-version':'2023-06-01','Accept':'text/event-stream'})
                phase='headers';transport_socket.settimeout(remaining());response=connection.getresponse()
                result.update(http_status=response.status,delivery_status='http_response_received',
                              retry_after_seconds=retry_after(response.getheader('Retry-After')))
                phase='streaming';scheduler.call('heartbeat',self.scheduler_lease,'streaming')
                with (folder/'response.sse').open('wb') as f:
                    while True:
                        transport_socket.settimeout(remaining())
                        chunk=response.read1(65536)
                        if not chunk:break
                        f.write(chunk);f.flush() # Durable partial stream on interruption.
                        if response.isclosed():break
                stream=(folder/'response.sse').read_text(encoding='utf8',errors='replace')
                if response.status!=200:
                    try:
                        error=json.loads(stream);detail=error.get('error',error)
                        result['code']=str(detail.get('code') or detail.get('type') or error.get('code') or 'unknown')
                    except (ValueError,TypeError,AttributeError):result['code']='unknown'
                http_status=result['http_status'];code=result['code']
                outcome=(dict(kind='rate_limited',retryAfterMs=1000*result['retry_after_seconds']) if http_status==429 and code=='1302'
                    else dict(kind='protected_stop',httpStatus=http_status,code=code) if http_status in (401,402,403,429)
                    else dict(kind='server_cooldown',retryAfterMs=1000*result['retry_after_seconds']) if http_status>=500
                    else dict(kind='http_complete',httpStatus=http_status))
                audit('model_response',status=http_status,code=code)
                audit('response_finished')
        except Exception as exc:
            # Do not persist exception text: it may contain authentication headers.
            safe=phase=='connect'
            code=('ENOTFOUND' if isinstance(exc,socket.gaierror) else 'ECONNREFUSED' if isinstance(exc,ConnectionRefusedError)
                  else 'ETIMEDOUT' if isinstance(exc,(TimeoutError,socket.timeout)) else 'PYTHON_'+type(exc).__name__)
            result.update(transport_error_code=code,error=type(exc).__name__,delivery_status='not_sent' if safe or not begun else 'unknown')
            if safe:
                outcome=dict(kind='not_sent',code=code)
            elif begun:outcome=dict(kind='uncertain_delivery',code=code)
            if begun:
                failure=dict(atUtc=now(),event='transport_error',code=code,safePreSend=safe,connectionAttempt=1,willRetry=False)
                result['transport_failures'].append(failure);audit('transport_error',code=code,safePreSend=safe,phase=phase)
        finally:
            stop.set()
            if beat:beat.join(timeout=36)
            if connection:connection.close()
            if begun:
                try:scheduler.call('release',self.scheduler_lease,outcome)
                except Exception:result['relay_release_pending']=True;audit('release_unconfirmed')
        # Use the existing domain-independent Anthropic stream and usage decoder.
        text_file=folder/'response.sse'
        if text_file.exists():stream=text_file.read_text(encoding='utf8',errors='replace')
        answer,raw,metadata=parse_stream(stream)
        (folder/'response_text.txt').write_text(answer,encoding='utf8')
        save(folder/'response_metadata.json',metadata)
        (folder/'stderr.redacted.txt').write_text('Python API transport; no CLI subprocess.\n',encoding='utf8')
        usage={**metadata.get('initial_usage',{}),**metadata.get('usage',{})}
        result['cache_metrics']=cache_metrics(usage,shape='anthropic')
        result['usage'].update(prompt_tokens=usage.get('input_tokens',0),completion_tokens=usage.get('output_tokens',0),
                               cached_input_tokens=usage.get('cache_read_input_tokens',0))
        complete=(result['http_status']==200 and metadata.get('stop_reason')=='end_turn' and outcome.get('kind')=='http_complete')
        if not complete and result['http_status']==200:
            result['timed_out']=True # Prevent treating a partial end_turn as complete.
        if complete and raw is None:
            try:raw,result['response_recovery']=recover_json_object(answer)
            except ValueError:pass
        if complete and isinstance(raw,dict):result['raw']=raw
        else:result.setdefault('error','HTTP_'+str(result['http_status']) if result['http_status']!=200 else 'Incomplete or invalid JSON output')
        result['retryable']=(result['http_status']==429 and result['code']=='1302') or (
            result['delivery_status']=='not_sent' and result.get('transport_error_code') in ('ETIMEDOUT','ENOTFOUND','ECONNREFUSED'))
        result['fatal_backend']=result['http_status']!=200 and not result['retryable']
        result.update(available_at_utc=now(),elapsed_seconds=time.monotonic()-started)
        save(output,result)
        return result
