"""Relay diagnostics/maintenance. Current release starts only as MCP's child."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import time
import urllib.request
from llm_backend.rate_limit import NODE

ROOT=Path(__file__).resolve().parents[2]
def control(action):
    config=json.loads((ROOT/'config/relay.json').read_bytes())
    runtime=ROOT/config['runtime'];ep=json.loads((runtime/'endpoint.json').read_bytes())
    request=urllib.request.Request(f"http://127.0.0.1:{ep['port']}/{action}",data=b'{}',headers={'Authorization':'Bearer '+ep['token']})
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request,timeout=10)as response:result=json.load(response)
    if result.get('status')=='relay_error':raise RuntimeError(result['error'])
    return result

def main():
    parser=argparse.ArgumentParser();parser.add_argument('action',choices=['start','status','drain','stop']);args=parser.parse_args()
    if args.action!='start':result=control(args.action)
    else:
        config=json.loads((ROOT/'config/relay.json').read_bytes())
        if config['active_release']in('relay-1.3.0','relay-1.4.0','relay-1.5.0','relay-1.6.0','relay-1.7.0','relay-1.7.1','relay-1.8.0','relay-1.9.0','relay-1.9.1','relay-1.10.0'):
            raise RuntimeError('Relay is owned by MCP. Start twits-mcp; Relay starts and stops with it.')
        try:
            result=control('status')
            config=json.loads((ROOT/'config/relay.json').read_bytes())
            expected=hashlib.sha256((ROOT/config['policy']).read_bytes()).hexdigest()
            provider_expected=hashlib.sha256((ROOT/config['provider_policies']).read_bytes()).hexdigest() if config.get('provider_policies') else None
            if (result['release']!=config['active_release']or result['policy_sha256']!=expected or
                provider_expected is not None and result.get('provider_policy_sha256')!=provider_expected):
                raise RuntimeError('Running Relay differs from selected release/policy; drain before replacement')
        except (OSError,ValueError):
            config=json.loads((ROOT/'config/relay.json').read_bytes());runtime=ROOT/config['runtime'];runtime.mkdir(parents=True,exist_ok=True)
            server=ROOT/Path(config['release_manifest']).parent/'server.cjs'
            with(runtime/'stdout.log').open('ab')as out,(runtime/'stderr.log').open('ab')as err:
                proc=subprocess.Popen([NODE,str(server),str(ROOT/'config/relay.json')],cwd=ROOT,stdout=out,stderr=err,
                    creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),close_fds=True)
            for _ in range(100):
                try:result=control('status');break
                except (OSError,ValueError):
                    if proc.poll()is not None:raise RuntimeError('Relay startup failed; inspect saved stderr')
                    time.sleep(.1)
            else:raise RuntimeError('Relay startup timed out')
    print(json.dumps(result,indent=2))

if __name__=='__main__':main()
