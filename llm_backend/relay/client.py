"""Stable Relay v1 client. Contains no scheduling algorithm or backend credentials."""
import json
from pathlib import Path
import time
import urllib.request
import uuid

CONTRACT='relay-rpc-v1'

class Scheduler:
    def __init__(self,directory,policy=None,*,endpoint=None):
        self.directory=str(Path(directory).resolve())
        self.endpoint=Path(endpoint or Path(directory).resolve().parents[2]/'relay/endpoint.json')

    def call(self,operation,*args):
        request_id=str(uuid.uuid4())
        payload=json.dumps(dict(contract=CONTRACT,request_id=request_id,directory=self.directory,operation=operation,args=args)).encode()
        # Retrying the same local RPC is safe: its decision and receipt commit atomically.
        # This never resends a model request.
        last=None
        for delay in (0,.2,1,2):
            if delay:time.sleep(delay)
            try:
                endpoint=json.loads(self.endpoint.read_bytes())
                if endpoint['contract']!=CONTRACT:raise ValueError('Relay contract mismatch')
                request=urllib.request.Request(f"http://127.0.0.1:{endpoint['port']}/rpc",data=payload,
                    headers={'Authorization':'Bearer '+endpoint['token'],'Content-Type':'application/json'})
                opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
                with opener.open(request,timeout=35)as response:result=json.load(response)
                if result.get('status')=='relay_error':raise ValueError(result['error'])
                return result
            except (OSError,TimeoutError)as exc:last=exc
        raise RuntimeError('Relay unavailable; no local scheduler fallback')from last
