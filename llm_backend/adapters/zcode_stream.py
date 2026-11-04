"""Opt-in durable SSE receiver, same selected ZCode/Z.ai API endpoint and key.

No automatic retry/fallback. Full stream + terminal markers are required. The
legacy CLI adapter is unchanged; this callable is explicitly injected by research.
"""
from dataclasses import dataclass
import json
from pathlib import Path
import subprocess
import time
from .zcode import redact
from ..files import now,save
from ..parsing import parse_stream
from ..prompt_layout import cache_metrics
from ..rate_limit import api_key_rate_directory,RATE_POLICY


@dataclass(frozen=True)
class ZCodeStreamAPI:
    node:str='C:/Users/Test/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node.exe'

    def __call__(self,job):
        body,provider,key_file,output,timeout,_reserve,context=job
        if provider.slug!='zcode-cli' or body['model'] not in ('GLM-5.3','GLM-5.3-Flash'):
            raise ValueError('Explicit selected ZCode model/provider required')
        if [m['role'] for m in body['messages']]!=['system','user']:raise ValueError('Fixed system/user messages required')
        output=Path(output);folder=output.with_suffix('');folder.mkdir(parents=True,exist_ok=False)
        started=time.monotonic();key=Path(key_file).read_text(encoding='utf-8-sig').strip()
        if not 20<=len(key)<=300 or any(c.isspace() for c in key):raise ValueError('Expected API key')
        messages=body['messages'];native=dict(model=body['model'],stream=True,max_tokens=body['max_tokens'],thinking=dict(type='enabled'),
            output_config=dict(effort=body['reasoning_effort']),
            system=[dict(type='text',text=messages[0]['content'],cache_control=dict(type='ephemeral'))],
            messages=[dict(role='user',content=[dict(type='text',text=messages[1]['content'])])])
        save(folder/'outbound_body.json',native)
        directory=api_key_rate_directory('zcode_cli',key)
        spec=dict(keyFile=str(Path(key_file).resolve()),bodyFile=str((folder/'outbound_body.json').resolve()),
            responseFile=str((folder/'response.sse').resolve()),resultFile=str((folder/'stream_result.json').resolve()),
            audit=str((folder/'audit.jsonl').resolve()),controller=str(directory),policy=RATE_POLICY,timeoutMs=timeout*1000)
        undici=Path(self.node).resolve().parents[1]/'node_modules/pnpm/dist/node_modules/undici'
        if undici.is_dir():spec['undiciModule']=str(undici)
        result=dict(**context,body=body,raw=None,backend='zcode_cli',transport='zcode-native-sse/v1',
            requested_provider=provider.slug,started_at_utc=now(),rate_controller_directory=str(directory),
            usage=dict(cost=0,cost_basis='subscription_quota_unreported'),inference_requests=0)
        try:
            proc=subprocess.run([self.node,str(Path(__file__).with_suffix('.cjs'))],input=json.dumps(spec),capture_output=True,text=True,
                encoding='utf-8',timeout=timeout+RATE_POLICY['maxWaitMs']/1000+45)
            result.update(exit_code=proc.returncode,timed_out=False)
            for name,text in [('stdout',proc.stdout),('stderr',proc.stderr)]:
                (folder/(name+'.redacted.txt')).write_text(redact(text,key),encoding='utf-8')
            native_result=json.loads((folder/'stream_result.json').read_text(encoding='utf-8'))
            result.update(native_result)
        except subprocess.TimeoutExpired:
            result.update(error='Receiver process timeout',timed_out=True,delivery_status='unknown')
        except (OSError,ValueError,KeyError) as exc:
            result.update(error=type(exc).__name__,delivery_status='unknown')
        stream_path=folder/'response.sse';stream=redact(stream_path.read_text(encoding='utf-8',errors='replace'),key) if stream_path.exists() else ''
        if stream_path.exists():stream_path.write_text(stream,encoding='utf-8')
        answer,raw,metadata=parse_stream(stream)
        (folder/'response_text.txt').write_text(answer,encoding='utf-8');save(folder/'response_metadata.json',metadata)
        if result.get('stream_complete') and metadata.get('stop_reason')=='end_turn' and isinstance(raw,dict) and not result.get('error'):
            result['raw']=raw;result['actual_provider']=provider.response_name
        elif not result.get('error'):result['error']='Invalid final JSON'
        usage={**metadata.get('initial_usage',{}),**metadata.get('usage',{})}
        result['cache_metrics']=cache_metrics(usage,shape='anthropic')
        result['usage'].update(prompt_tokens=usage.get('input_tokens'),completion_tokens=usage.get('output_tokens'),
            cached_input_tokens=usage.get('cache_read_input_tokens'),final_usage_available='usage' in metadata)
        # Count actual sends even if the receiver itself was interrupted.
        log=folder/'audit.jsonl'
        if log.exists():result['inference_requests']=sum(json.loads(l).get('event')=='model_request' for l in log.read_text().splitlines())
        result.update(available_at_utc=now(),elapsed_seconds=time.monotonic()-started)
        save(output,result);return result
