"""One Python HTTPS attempt with frozen, provider-ordered OpenRouter fallback."""
from dataclasses import dataclass
import http.client
import json
import copy
import math
import os
from pathlib import Path
import socket
import ssl
import threading
import time
from llm_backend.files import save,now
from llm_backend.prompt_layout import cache_metrics
from llm_backend.adapters.python_api_relay_v1 import retry_after

@dataclass
class OpenRouter:
    binding: dict
    scheduler: object
    scheduler_lease: str
    connect_timeout_ms: int=30000
    connection_factory: object=None

    def __call__(self,job):
        body,provider,key_file,output,timeout,_,context=job
        p=self.binding['profile'];routing=body.get('provider',{})
        if (set(routing)!={'only','allow_fallbacks','require_parameters','max_price'} or body.get('model')!=p['model'] or provider.slug!=p['provider_slug'] or
            routing.get('only')!=[p['provider_slug']] or routing.get('allow_fallbacks')is not False or
            routing.get('max_price')!={'prompt':p['input_price_cap_per_million'],'completion':p['output_price_cap_per_million']} or
            routing.get('quantizations')is not None or routing.get('require_parameters')is not True or
            body.get('reasoning')!={'enabled':False} or not 1<=body.get('max_tokens',0)<=p['max_output_tokens']):
            raise ValueError('OpenRouter request differs from frozen routing/price policy')
        from llm_backend.relay_backend_v3 import verify
        verify(self.binding)
        body=copy.deepcopy(body)
        body['provider'].update(order=p['provider_order'],only=p['provider_order'],allow_fallbacks=True)
        output=Path(output);folder=output.with_suffix('');folder.mkdir(parents=True,exist_ok=False)
        start=time.monotonic();deadline=start+timeout;stop=threading.Event();beat=None;connection=None
        phase='prepare';begun=False;text='';metadata={};outcome={'kind':'cancelled_before_send'}
        result=dict(context,body=body,raw=None,backend='openrouter',actual_transport='python-openrouter-relay/v2',
            python_executable=__import__('sys').executable,worker_pid=os.getpid(),started_at_utc=now(),
            requested_provider=provider.slug,requested_provider_order=p['provider_order'],http_status=None,code=None,delivery_status='not_sent',
            inference_requests=0,connection_attempts=0,transport_failures=[],retryable=False,fatal_backend=False,
            retry_after_seconds=0,usage={'cost':None,'cost_basis':'not_reported'})
        def audit(event,**data):
            with(folder/'audit.jsonl').open('a',encoding='utf8')as stream:stream.write(json.dumps(dict(atUtc=now(),event=event,**data))+'\n')
        def heartbeat():
            while not stop.wait(10):
                try:self.scheduler.call('heartbeat',self.scheduler_lease,phase)
                except Exception:audit('heartbeat_failed')
        def remaining():
            seconds=deadline-time.monotonic()
            if seconds<=0:raise TimeoutError('OpenRouter response deadline')
            return seconds
        try:
            key=Path(key_file).read_text(encoding='utf-8-sig').strip()
            if not 20<=len(key)<=300 or any(c.isspace()for c in key):raise ValueError('Invalid key file')
            audit('guard_installed',transport='openrouter_python',relayContract='relay-rpc-v1')
            admission=self.scheduler.call('begin',self.scheduler_lease,os.getpid())
            if admission['status']!='started':
                result['admission_denied']=True;audit('admission_denied',status=admission['status'])
            else:
                begun=True;result['relay']=admission.get('relay')
                beat=threading.Thread(target=heartbeat,daemon=True);beat.start()
                phase='connect';result.update(inference_requests=1,connection_attempts=1)
                audit('model_request',model=body['model'],provider=provider.slug,relay=admission.get('relay'),schedulerLease=self.scheduler_lease)
                factory=self.connection_factory or http.client.HTTPSConnection
                connection=factory('openrouter.ai',timeout=min(self.connect_timeout_ms/1000,remaining()),context=ssl.create_default_context())
                connection.connect();transport_socket=connection.sock;transport_socket.settimeout(remaining())
                phase='send';result['delivery_status']='unknown';outcome={'kind':'uncertain_delivery'}
                connection.request('POST','/api/v1/chat/completions',
                    body=json.dumps(body,ensure_ascii=False,separators=(',',':')).encode('utf8'),
                    headers={'Authorization':'Bearer '+key,'Content-Type':'application/json'})
                phase='headers';transport_socket.settimeout(remaining());response=connection.getresponse()
                result['http_status']=response.status
                result['retry_after_seconds']=retry_after(response.getheader('Retry-After'))
                if not math.isfinite(result['retry_after_seconds']):result['retry_after_seconds']=0
                phase='read';parts=[]
                # Preserve partial bytes if a read fails; never replay unknown delivery.
                with(folder/'response_body.bin').open('wb')as stream:
                    while True:
                        transport_socket.settimeout(remaining());chunk=response.read1(65536)
                        if not chunk:break
                        stream.write(chunk);parts.append(chunk)
                phase='parse';reply=json.loads(b''.join(parts))
                save(folder/'response.json',reply)
                result['delivery_status']='http_response_received'
                error=reply.get('error',{})
                result['code']=str(error.get('code',''))if isinstance(error,dict)else''
                status=response.status
                if status==200 and not error:
                    choice=reply['choices'][0];text=choice['message'].get('content')
                    if not isinstance(text,str):text=''
                    metadata=dict(stop_reason='end_turn'if choice.get('finish_reason')=='stop'else choice.get('finish_reason'),
                        native_finish_reason=choice.get('finish_reason'),actual_provider=reply.get('provider'),model=reply.get('model'))
                    result['actual_provider']=reply.get('provider')
                    if (str(reply.get('provider','')).casefold()not in {name.casefold()for name in p['provider_response_names']} or reply.get('model')!=p['model']):
                        result.update(routing_error=True,error='Unexpected provider/model; refused')
                        metadata['stop_reason']='routing_mismatch'
                    elif metadata['stop_reason']=='end_turn':
                        result['completion_confirmed']=True
                        try:
                            raw=json.loads(text)
                            if isinstance(raw,dict):result['raw']=raw
                        except ValueError:result['local_parse_warning']=True
                    usage=reply.get('usage')or{}
                    result['cache_metrics']=cache_metrics(usage,shape='openrouter')
                    result['usage']={**usage,'cost':usage.get('cost'),'cost_basis':'reported'if usage.get('cost')is not None else'not_reported'}
                    outcome={'kind':'http_complete'}
                elif status==429:
                    result.update(code='1302',retryable=True)
                    outcome=dict(kind='rate_limited',retryAfterMs=1000*result['retry_after_seconds'])
                elif status in (401,402) or status==403 and not('moderation'in str(error).lower() or 'input'in str(error).lower() and 'flagged'in str(error).lower()):
                    result['fatal_backend']=True;outcome=dict(kind='protected_stop',httpStatus=status,code=result['code'])
                elif status>=500:
                    outcome=dict(kind='server_cooldown',retryAfterMs=1000*result['retry_after_seconds'])
                else:
                    if status==403:result['request_rejected']=True
                    if status==404:result['routing_error']=True
                    outcome=dict(kind='http_complete',httpStatus=status)
                audit('model_response',status=status,code=result['code']);audit('response_finished')
        except Exception as exc:
            safe=phase=='connect';code=('ENOTFOUND'if isinstance(exc,socket.gaierror)else'ECONNREFUSED'if isinstance(exc,ConnectionRefusedError)
                else'ETIMEDOUT'if isinstance(exc,(TimeoutError,socket.timeout))else'ECONNRESET'if isinstance(exc,ConnectionResetError)else type(exc).__name__)
            result.update(error=type(exc).__name__,transport_error_code=code,
                delivery_status='not_sent'if safe or not begun else'unknown')
            if safe:
                outcome=dict(kind='not_sent',code=code)
                result['retryable']=code in ('ENOTFOUND','ECONNREFUSED','ETIMEDOUT','ECONNRESET')
            elif begun:
                status=result.get('http_status')
                if status in(401,402):
                    result['fatal_backend']=True;outcome=dict(kind='protected_stop',httpStatus=status,code=code)
                elif status==429:outcome=dict(kind='rate_limited',retryAfterMs=1000*result['retry_after_seconds'])
                elif isinstance(status,int)and status>=500:outcome=dict(kind='server_cooldown',retryAfterMs=1000*result['retry_after_seconds'])
                else:outcome=dict(kind='uncertain_delivery',code=code)
            else:result.update(http_status=403,fatal_backend=True,preflight_failed=True)
            if begun:
                failure=dict(event='transport_error',code=code,safePreSend=safe,phase=phase)
                result['transport_failures'].append(failure);audit('transport_error',code=code,safePreSend=safe,phase=phase)
        finally:
            stop.set()
            if beat:beat.join(timeout=36)
            if connection:connection.close()
            try:self.scheduler.call('release',self.scheduler_lease,outcome)
            except Exception:result['relay_release_pending']=True;audit('release_unconfirmed')
            (folder/'response_text.txt').write_text(text,encoding='utf8')
            save(folder/'response_metadata.json',metadata)
            (folder/'stderr.redacted.txt').write_text('Direct Python HTTPS; no CLI HTTP transport.\n',encoding='utf8')
        result.update(relay_outcome=outcome,available_at_utc=now(),elapsed_seconds=time.monotonic()-start)
        save(output,result);return result
