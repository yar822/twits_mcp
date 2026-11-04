"""Domain-neutral one-attempt HTTP transport shared by headline and wind callers."""
import json
import math
import os
from pathlib import Path
import time
import urllib.error
import urllib.request
from ..files import now, save
from ..prompt_layout import cache_metrics
from ..rate_limit import CLIRateController, ControllerError, OPENROUTER_RATE_POLICY, api_key_rate_directory


def gated_urlopen(request,*,timeout):
    """Credential-wide admission for modern and legacy clients; one HTTP attempt."""
    if request.full_url!='https://openrouter.ai/api/v1/chat/completions':
        raise ValueError('Explicit OpenRouter inference endpoint required')
    auth=request.get_header('Authorization','')
    if not auth.startswith('Bearer '):raise ValueError('Explicit API key required')
    directory=api_key_rate_directory('openrouter',auth[7:])
    controller=CLIRateController(str(directory),policy=OPENROUTER_RATE_POLICY)
    slot=controller.acquire()
    try:
        response=urllib.request.urlopen(request,timeout=timeout)
    except urllib.error.HTTPError as exc:
        if exc.code==429:
            from email.utils import parsedate_to_datetime
            value=exc.headers.get('Retry-After','1') if exc.headers else '1'
            try:delay=max(0,float(value))
            except (TypeError,ValueError):
                try:delay=max(0,parsedate_to_datetime(value).timestamp()-time.time())
                except (TypeError,ValueError,OverflowError):delay=1
            controller.limited(delay if math.isfinite(delay) else 1)
        elif exc.code in (401,402,403):controller.fatal(exc.code,'credential_or_quota')
        raise
    controller.success(slot)
    return response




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
        directory=api_key_rate_directory('openrouter',secret)
        result['rate_controller_directory']=str(directory)
        req=urllib.request.Request('https://openrouter.ai/api/v1/chat/completions',
            data=json.dumps(body).encode(),headers={'Authorization':'Bearer '+secret,'Content-Type':'application/json'})
        with gated_urlopen(req,timeout=timeout) as response:reply=json.load(response)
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
        try:result['retry_after_seconds']=max(0,float((exc.headers or {}).get('Retry-After','1')))
        except (ValueError,TypeError):result['retry_after_seconds']=1
    except ControllerError:
        result.update(error='Shared credential controller stopped',fatal_backend=True)
    except (OSError,TimeoutError,KeyError,IndexError,ValueError,TypeError) as exc:
        result['error']=type(exc).__name__
        result['transient']=isinstance(exc,(OSError,TimeoutError))
    result.update(available_at_utc=now(),elapsed_seconds=time.monotonic()-started)
    save(Path(output),result)
    return result

