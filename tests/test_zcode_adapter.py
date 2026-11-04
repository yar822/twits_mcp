"""Adapter + existing dispatcher, using only synthetic responses and local Node."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import json
from pathlib import Path

import pytest

from twits_mcp import worldview_harness as h
from twits_mcp import zcode_adapter as a
from llm_backend import rate_limit

NODE=Path(a.ZCodeCLI().node)


@pytest.mark.parametrize('interval',[True,0,999,10001,'1000'])
def test_invalid_normal_interval_refused_without_requests(interval):
    with pytest.raises(ValueError,match='Normal interval'):
        a.ZCodeCLI(normal_interval_ms=interval)


@pytest.mark.parametrize('enabled,status,stop,timed_out,expected', [
    (True, 200, 'end_turn', False, True),
    (False, 200, 'end_turn', False, False),
    (True, 401, 'end_turn', False, False),
    (True, 200, 'max_tokens', False, False),
    (True, 200, 'end_turn', True, False),
])
def test_json_commentary_recovery_only_on_complete_success(monkeypatch,tmp_path,enabled,status,stop,timed_out,expected):
    import subprocess
    text = 'The result follows.\n{"results":[]}'

    def run(command, **kwargs):
        spec = json.loads(Path(kwargs['env']['TWITS_ZCODE_SPEC']).read_text(encoding='utf8'))
        events = [
            {'type': 'content_block_delta', 'delta': {'type': 'text_delta', 'text': text}},
            {'type': 'message_delta', 'delta': {'stop_reason': stop}}]
        Path(spec['responseFile']).write_text(''.join('data: ' + json.dumps(e) + '\n\n' for e in events), encoding='utf8')
        Path(spec['audit']).write_text(json.dumps({'event': 'model_request'}) + '\n' +
                                      json.dumps({'event': 'model_response', 'status': status}) + '\n', encoding='utf8')
        if timed_out:
            raise subprocess.TimeoutExpired(command, 1)
        return subprocess.CompletedProcess(command, 0, stdout=b'', stderr=b'')

    monkeypatch.setattr(a.subprocess, 'run', run)
    key = tmp_path / 'key.txt'
    key.write_text('synthetic-key-long-enough-0123456789')
    output = tmp_path / 'attempt.json'
    body = {'model': 'GLM-5.3', 'messages': [{'role': 'user', 'content': 'synthetic'}]}
    result = a.ZCodeCLI(allow_json_commentary=enabled)((body,h.zcode_policy().providers[0],key,output,10,0,{}))
    assert (result['raw'] == {'results': []}) == expected
    assert ('response_recovery' in result) == expected
    assert (output.with_suffix('') / 'response_text.txt').read_text(encoding='utf8') == text


@pytest.mark.parametrize('enabled,status,stop,timed_out,expected', [
    (True, 200, 'end_turn', False, True),
    (False, 200, 'end_turn', False, False),
    (True, 401, 'end_turn', False, False),
    (True, 200, 'max_tokens', False, False),
    (True, 200, 'end_turn', True, False),
])
def test_id_repair_requires_opt_in_and_complete_success(monkeypatch,tmp_path,enabled,status,stop,timed_out,expected):
    import subprocess
    text = '{"results":[{"source_id":"m":"m:1","decision":"exclude","evidence_quote":null}]}'

    def run(command, **kwargs):
        spec = json.loads(Path(kwargs['env']['TWITS_ZCODE_SPEC']).read_text(encoding='utf8'))
        events = [{'type': 'content_block_delta', 'delta': {'type': 'text_delta', 'text': text}},
                  {'type': 'message_delta', 'delta': {'stop_reason': stop}}]
        Path(spec['responseFile']).write_text(''.join('data: '+json.dumps(e)+'\n\n' for e in events),encoding='utf8')
        Path(spec['audit']).write_text(json.dumps({'event':'model_request'})+'\n'+json.dumps({'event':'model_response','status':status})+'\n',encoding='utf8')
        if timed_out:
            raise subprocess.TimeoutExpired(command, 1)
        return subprocess.CompletedProcess(command, 0, stdout=b'', stderr=b'')

    monkeypatch.setattr(a.subprocess, 'run', run)
    key = tmp_path/'key.txt'; key.write_text('synthetic-key-long-enough-0123456789')
    output = tmp_path/'attempt.json'
    body = {'model':'GLM-5.3','messages':[{'role':'system','content':'synthetic'},
            {'role':'user','content':json.dumps({'sources':[{'source_id':'m:1','text':'synthetic'}]})}]}
    result = a.ZCodeCLI(allow_source_id_repair=enabled)((body,h.zcode_policy().providers[0],key,output,10,0,{}))
    assert (result['raw'] is not None) == expected
    if expected:
        assert result['raw']['results'][0]['source_id']=='m:1'
        assert result['response_recovery']['kind']=='redundant_source_id_prefix_removed'
    assert (output.with_suffix('')/'response_text.txt').read_text(encoding='utf8')==text


@pytest.mark.parametrize('enabled,status,stop,timed_out,expected', [
    (True,200,'end_turn',False,True), (False,200,'end_turn',False,False),
    (True,401,'end_turn',False,False), (True,200,'max_tokens',False,False),
    (True,200,'end_turn',True,False),
])
def test_numeric_repair_only_for_completed_success(monkeypatch,tmp_path,enabled,status,stop,timed_out,expected):
    import subprocess
    text='{"results":[{"id":1","reason":"No price catalyst","decision":"exclude"}]}'
    def run(command,**kwargs):
        spec=json.loads(Path(kwargs['env']['TWITS_ZCODE_SPEC']).read_text(encoding='utf8'))
        events=[{'type':'content_block_delta','delta':{'type':'text_delta','text':text}},
                {'type':'message_delta','delta':{'stop_reason':stop}}]
        Path(spec['responseFile']).write_text(''.join('data: '+json.dumps(e)+'\n\n' for e in events),encoding='utf8')
        Path(spec['audit']).write_text(json.dumps({'event':'model_request'})+'\n'+json.dumps({'event':'model_response','status':status})+'\n',encoding='utf8')
        if timed_out:raise subprocess.TimeoutExpired(command,1)
        return subprocess.CompletedProcess(command,0,stdout=b'',stderr=b'')
    monkeypatch.setattr(a.subprocess,'run',run)
    key=tmp_path/'key.txt';key.write_text('synthetic-key-long-enough-0123456789')
    output=tmp_path/'attempt.json'
    body={'model':'GLM-5.3','messages':[{'role':'system','content':'synthetic'},
        {'role':'user','content':json.dumps({'sources':[{'source_id':1,'text':'synthetic'}]})}]}
    result=a.ZCodeCLI(allow_numeric_id_repair=enabled)((body,h.zcode_policy().providers[0],key,output,10,0,{}))
    assert (result['raw'] is not None)==expected
    if expected:assert result['response_recovery']['kind']=='stray_numeric_id_quote_removed'
    assert (output.with_suffix('')/'response_text.txt').read_text(encoding='utf8')==text


@pytest.fixture(autouse=True)
def forbid_openrouter(monkeypatch,tmp_path):
    monkeypatch.setattr(h.urllib.request,'urlopen',lambda *a,**kw:pytest.fail('No live provider requests'))
    monkeypatch.setattr(rate_limit,'RUNTIME_DIRECTORY',tmp_path/'runtime')


def source():
    return {'instrument':'TEST!','channel':'synthetic',
            'worldview':{'state_as_of_utc':'2026-01-01T00:00:00Z',
                         'topics':[{'id':'driver','hypothesis':'Synthetic hypothesis'}]},
            'criteria':{s:'Synthetic fixture only' for s in h.protocol.STAGES},
            'weeks':[{'id':'w1','start_utc':'2026-01-01T00:00:00Z','end_exclusive_utc':'2026-01-08T00:00:00Z',
                      'history':[],'messages':[{'id':f'test:{i}','text':f'Synthetic fact{i}',
                                                'publication_time':f'2026-01-01T00:0{i+1}:00Z'} for i in range(2)]}]}


class FakeTransport:
    def __init__(self,mode='normal',code='1302'):self.calls=[];self.mode=mode;self.code=code
    def __call__(self,job):
        body,provider,key,output,timeout,reserve,context=job
        self.calls.append(job)
        payload=json.loads(body['messages'][1]['content']);stage=context['stage'];phase=context['phase']
        result={**context,'body':body,'actual_provider':provider.response_name,'requested_provider':provider.slug,
                'advertised_quantization':'unknown','available_at_utc':h.now(),
                'usage':{'cost':0,'cost_basis':'subscription_quota_unreported'}}
        if self.mode=='connection' and stage=='judge' and phase=='main':
            result.update(raw=None,http_status=None,error='Connection timeout',
                          transport_error_code='UND_ERR_CONNECT_TIMEOUT',retryable=True,fatal_backend=False)
        elif self.mode=='rate' and stage=='judge' and phase=='main':
            result.update(raw=None,http_status=429,code=self.code,error='HTTP429',
                          retryable=self.code=='1302',fatal_backend=self.code!='1302')
        else:
            values=[]
            for t in payload['targets']:
                if stage=='selection':r={'i':t['i'],'a':'K','t':[0]}
                elif stage=='dedup':r={'i':t['i'],'n':'N','p':None}
                else:r={'i':t['i'],'s':'H','t':0,'d':'U','r':'U','k':'F','n':'N','c':'R','p':[],
                        'why':'Synthetic consequence','e':t['text']}
                if self.mode=='schema' and stage=='judge' and phase=='main' and t['i']==1:continue
                values.append(r)
            result.update(raw={'r':values},http_status=200)
        h.save(Path(output),result)
        return result


def test_dispatcher_selects_adapter_and_policy_forbids_fallback(tmp_path):
    p=h.zcode_policy()
    dispatcher=h.Dispatcher(tmp_path,source(),p,'key')
    assert isinstance(dispatcher.transport,a.ZCodeCLI)
    assert p.workers==8 and p.max_transport_attempts==1 and p.timeout_seconds==1200
    assert a.RATE_POLICY['normalMs']==10000 and a.RATE_POLICY['slowMs']==30000
    assert a.RATE_POLICY['recoveryMs']==300000 and a.RATE_POLICY['recoverySuccesses']==10
    for change in ({'workers':9},{'providers':h.Policy().providers},{'max_transport_attempts':2}):
        with pytest.raises(ValueError):replace(p,**change)
    assert 'backend' not in h.policy_json(h.Policy()) # legacy recipe compatibility


@pytest.mark.parametrize('backend',['zcode_cli','claude_cli'])
def test_plan_uses_current_harness_without_executor_or_key(tmp_path,backend):
    def forbidden(**kw):pytest.fail('Plan must not start workers')
    policy=h.zcode_policy() if backend=='zcode_cli' else h.claude_policy('claude-sonnet-5-5')
    plan=h.run(source(),tmp_path/'run',None,policy,executor_factory=forbidden)
    assert plan['global_workers']==8 and plan['LLM_calls']==0 and plan['backend']==backend
    transport=h.load(tmp_path/'run/recipe.json')['transport']
    assert transport['authentication']==('api_key' if backend=='zcode_cli' else 'subscription_login')
    assert transport['rate_policy']==a.RATE_POLICY


@pytest.mark.parametrize('mode',['schema','rate','connection'])
@pytest.mark.parametrize('backend',['zcode_cli','claude_cli'])
def test_existing_main_failed_review_and_resume_are_reused(tmp_path,mode,backend):
    fake=FakeTransport(mode);root=tmp_path/'run'
    policy=h.zcode_policy() if backend=='zcode_cli' else h.claude_policy('claude-sonnet-5-5')
    result=h.run(source(),root,'unused',policy,execute=True,
                 executor_factory=ThreadPoolExecutor,transport=fake)
    judge=[job for job in fake.calls if job[-1]['stage']=='judge']
    assert [j[-1]['phase'] for j in judge]==['main','review']
    expected=[1] if mode=='schema' else [0,1]
    assert [t['i'] for t in json.loads(judge[-1][0]['messages'][1]['content'])['targets']]==expected
    assert all(j[1].slug==policy.providers[0].slug and j[4]==policy.timeout_seconds for j in fake.calls)
    if backend=='claude_cli':
        assert all(j[-1]['rate_controller_directory']==str(rate_limit.scoped_rate_directory('claude_cli',root)) for j in fake.calls)
    assert result['classification_counts']=={'high':2}
    assert result['global_peak_requests_this_invocation']<=8
    before={str(p):h.digest(h.load(p)) for p in (root/'batches').glob('*/*.json')}
    count=len(fake.calls)
    h.run(source(),root,'unused',policy,execute=True,
          executor_factory=ThreadPoolExecutor,transport=fake)
    assert len(fake.calls)==count and all(h.digest(h.load(Path(p)))==sha for p,sha in before.items())


def test_quota_error_is_not_a_rate_retry(tmp_path):
    fake=FakeTransport('rate','1308')
    with pytest.raises(RuntimeError,match='no fallback'):
        h.run(source(),tmp_path/'run','unused',h.zcode_policy(),execute=True,
              executor_factory=ThreadPoolExecutor,transport=fake)
    assert len([j for j in fake.calls if j[-1]['stage']=='judge'])==1


def test_request_adapter_preserves_exact_prompt_messages():
    data=source();task=h.Task('w1','selection','main',{'targets':[{'i':0}]},{0:'x'},{0:{}})
    old=h.request_body(task,data,h.Policy().providers[0],h.Policy())
    new=h.request_body(task,data,h.zcode_policy().providers[0],h.zcode_policy())
    assert new['messages']==old['messages']
    assert new['max_tokens']==32768 and new['reasoning_effort']=='low' and 'provider' not in new


def test_explicit_high_roundtrip_and_default_low_recipe_compatibility():
    policy=h.zcode_policy('high')
    assert h.policy_from_json(h.policy_json(policy))==policy
    task=h.Task('w1','selection','main',{'targets':[{'i':0}]},{0:'x'},{0:{}})
    body=h.request_body(task,source(),policy.providers[0],policy)
    assert body['reasoning_effort']=='high' and body['max_tokens']==32768
    assert 'reasoning_effort' not in h.policy_json(h.zcode_policy())
    assert 'reasoning_effort' not in h.policy_json(h.Policy())
    with pytest.raises(ValueError):h.zcode_policy('invalid')


def test_stream_discards_thinking_but_preserves_final_json_and_usage():
    events=[{'type':'content_block_delta','delta':{'type':'thinking_delta','thinking':'hidden'}},
            {'type':'content_block_delta','delta':{'type':'text_delta','text':'{"r":[]}'}},
            {'type':'message_delta','delta':{'stop_reason':'end_turn'},'usage':{'output_tokens':5}}]
    text,raw,meta=a.parse_stream('\n'.join('data: '+json.dumps(e) for e in events))
    assert text=='{"r":[]}' and raw=={'r':[]} and meta['usage']['output_tokens']==5


@pytest.mark.skipif(not NODE.exists(),reason='Compatible Node unavailable')
@pytest.mark.parametrize('status,code',[(200,None),(429,'1302'),(429,'1308'),(400,'bad_schema'),(None,'UND_ERR_CONNECT_TIMEOUT'),(None,'UNKNOWN')])
@pytest.mark.parametrize('effort',['low','high'])
@pytest.mark.parametrize('layout',['legacy','fixed_system_v1'])
def test_cli_adapter_real_guard_synthetic_provider_only(tmp_path,monkeypatch,status,code,effort,layout):
    key='fixture-key-only-01234567890123456789';key_file=tmp_path/'key.txt';key_file.write_text(key)
    guard=Path(a.__file__).with_name('zcode_key_guard.cjs');cli=tmp_path/'mock.cjs'
    cli.write_text("""
const fs=require('node:fs');
globalThis.fetch=async(input,init)=>{
 if(__STATUS__===null)throw Object.assign(new Error('synthetic transport failure'),{cause:{code:__CODE__}});
 const b=JSON.parse(init.body);
 if(__FIXED__){
  if(b.system[0].text!=='Frozen worldview and instructions'||b.system[0].cache_control.type!=='ephemeral')throw Error('fixed system missing');
  if(b.messages[0].content[0].text!=='A synthetic transport fixture without headline data')throw Error('batch changed');
 }
 if(b.tools||b.max_tokens!==32768||b.output_config.effort!==__EFFORT__)throw Error('guard missing');
 const c=JSON.parse(fs.readFileSync(process.env.ZCODE_PERSONAL_PROVIDER_CONFIG_FILE,'utf8'));
 if(c.config.defaultModelSelection.providerId!=='twits-zai-key')throw Error('wrong provider');
 if(c.config.defaultModelSelection.options.reasoningLevel!==__EFFORT__)throw Error('wrong effort config');
 if(__STATUS__!==200)return Response.json({error:{code:__CODE__}},{status:__STATUS__,headers:{'retry-after':'35'}});
 const events=[{type:'content_block_delta',delta:{type:'text_delta',text:'{"r":[]}'}},
  {type:'message_delta',delta:{stop_reason:'end_turn'},usage:{input_tokens:10,output_tokens:5}}];
 return new Response(events.map(e=>'data: '+JSON.stringify(e)+'\\n\\n').join(''),{status:200});
};
require(__GUARD__);
(async()=>{
 const p=process.argv[process.argv.indexOf('--prompt')+1];
 const b={model:'GLM-5.3',stream:true,tools:[{name:'forbidden'}],messages:[{role:'user',content:p}]};
 try {const r=await fetch('https://api.z.ai/api/anthropic/v1/messages',{method:'POST',body:JSON.stringify(b)});await r.text();}
 catch(e){if(__STATUS__!==null)throw e;}
 try{await fetch('https://api.z.ai/api/auth/z/login',{method:'POST'});throw Error('OAuth allowed');}
 catch(e){if(!e.message.includes('selected API-key'))throw e;}
 try{await fetch('https://api.z.ai/api/anthropic/v1/messages',{method:'POST',body:JSON.stringify(b)});throw Error('second request');}
 catch(e){if(!e.message.includes('One inference'))throw e;}
})().catch(e=>{console.error(e);process.exitCode=1;});
""".replace('__STATUS__',json.dumps(status)).replace('__CODE__',json.dumps(code)).replace('__GUARD__',json.dumps(str(guard))).replace('__EFFORT__',json.dumps(effort)).replace('__FIXED__',json.dumps(layout!='legacy')))
    original=a.subprocess.run
    monkeypatch.setattr(a.subprocess,'run',lambda command,**kw:original([command[0],*command[3:]],**kw))
    adapter=a.ZCodeCLI(node=str(NODE),cli=str(cli),builtin=str(tmp_path/'unused.json'),max_connect_attempts=1)
    body={'model':'GLM-5.3','reasoning_effort':effort,'messages':[{'role':'user','content':'A synthetic transport fixture without headline data'}]}
    if layout!='legacy':body['messages'].insert(0,{'role':'system','content':'Frozen worldview and instructions'})
    output=tmp_path/'run/requests/hash/1.json'
    result=adapter((body,h.zcode_policy().providers[0],str(key_file),str(output),60,.02,{'stage':'judge','prompt_layout':layout}))
    assert result['inference_requests']==1 and result['http_status']==status
    assert result['retryable']==(code in ('1302','UND_ERR_CONNECT_TIMEOUT'))
    assert result['fatal_backend']==(code in ('1308','UNKNOWN','bad_schema'))
    assert result['raw']==({'r':[]} if status==200 else None)
    if layout!='legacy' and status is not None:
        assert (output.with_suffix('')/'outbound_prompt.json').is_file()
    state=json.loads((rate_limit.api_key_rate_directory('zcode_cli',key)/'state.json').read_text())
    if code=='1302':assert state['degraded'] and state['blockedUntilMs']-state['lastRateLimitMs']>=35000
    if code=='1308':assert state['fatal']['code']=='1308'
    if code=='bad_schema':assert state['fatal'] is None
    if code=='UND_ERR_CONNECT_TIMEOUT':
        assert state['fatal'] is None and state['transportFailures']==1 and state['degraded']
    assert all(key not in p.read_text(encoding='utf-8',errors='ignore') for p in (tmp_path/'run').rglob('*') if p.is_file())


@pytest.mark.parametrize('limit',[True,0,9,'3'])
def test_invalid_connect_attempt_limit_refused(limit):
    with pytest.raises(ValueError,match='Connect attempt limit'):
        a.ZCodeCLI(max_connect_attempts=limit)


@pytest.mark.skipif(not NODE.exists(),reason='Compatible Node unavailable')
@pytest.mark.parametrize('mode,attempts,retries,success',[
    ('pre_tls_then_ok',2,1,True),
    ('connect_timeout_then_ok',2,1,True),
    ('dns_then_ok',2,1,True),
    ('pre_tls_three_then_ok',4,3,True),
    ('exhausted',3,2,False),
    ('unknown_reset',1,0,False),
    ('headers_timeout',1,0,False),
    ('bad_json',1,0,False),
    ('auth',1,0,False),
    ('partial_stream',1,0,False),
])
def test_bounded_pre_send_recovery_preserves_evidence_and_shared_stop(tmp_path,monkeypatch,mode,attempts,retries,success):
    # Millisecond local timing; every fetch is synthetic, never provider/network.
    monkeypatch.setattr(a,'RATE_POLICY',{**a.RATE_POLICY,'normalMs':5,'slowMs':20,
        'firstPauseMs':10,'repeatedPauseMs':20,'transportPauseMs':20,'maxWaitMs':3000})
    key='synthetic-test-recovery-key-0123456789'
    key_file=tmp_path/'key.txt';key_file.write_text(key)
    guard=Path(a.__file__).with_name('zcode_key_guard.cjs')
    cli=tmp_path/'mock_recovery.cjs'
    cli.write_text("""
const fs=require('node:fs');
let count=0;
const mode=__MODE__;
globalThis.fetch=async(input,init)=>{
 count++;
 const b=JSON.parse(init.body);
 if(mode==='exhausted'||(mode==='pre_tls_three_then_ok'&&count<=3)||((mode==='pre_tls_then_ok'||mode==='connect_timeout_then_ok'||mode==='dns_then_ok')&&count===1))
  throw Object.assign(new Error('fetch failed'),{cause:Object.assign(new Error(mode==='dns_then_ok'?'getaddrinfo ENOTFOUND api.z.ai':'Client network socket disconnected before secure TLS connection was established'),{code:mode==='dns_then_ok'?'ENOTFOUND':mode==='connect_timeout_then_ok'?'UND_ERR_CONNECT_TIMEOUT':'ECONNRESET'})});
 if(mode==='unknown_reset'||mode==='headers_timeout')
  throw Object.assign(new Error('fetch failed'),{cause:{code:mode==='unknown_reset'?'ECONNRESET':'UND_ERR_HEADERS_TIMEOUT',message:'Delivery cannot be established'}});
 if(mode==='auth')return Response.json({error:{code:'1001'}},{status:401});
 const events=[{type:'content_block_delta',delta:{type:'text_delta',text:mode==='bad_json'?'not JSON':'{"ok":true}'}},
  {type:'message_delta',delta:{stop_reason:'end_turn'},usage:{input_tokens:12,output_tokens:5}}];
 if(mode==='partial_stream')return new Response(new ReadableStream({start(c){c.enqueue(new TextEncoder().encode('data: '+JSON.stringify(events[0])+'\\n\\n'));c.error(new Error('synthetic partial stream'));}}),{status:200});
 return new Response(events.map(e=>'data: '+JSON.stringify(e)+'\\n\\n').join(''),{status:200});
};
require(__GUARD__);
(async()=>{
 const p=process.argv[process.argv.indexOf('--prompt')+1];
 const body={model:'GLM-5.3',stream:true,messages:[{role:'user',content:p}]};
 try{const r=await fetch('https://api.z.ai/api/anthropic/v1/messages',{method:'POST',body:JSON.stringify(body)});await r.text();}catch{}
 try{await fetch('https://api.z.ai/api/anthropic/v1/messages',{method:'POST',body:JSON.stringify(body)});throw Error('CLI continuation allowed');}
 catch(e){if(!e.message.includes('One inference'))throw e;}
})().catch(e=>{console.error(e);process.exitCode=1;});
""".replace('__MODE__',json.dumps(mode)).replace('__GUARD__',json.dumps(str(guard))))
    original=a.subprocess.run
    monkeypatch.setattr(a.subprocess,'run',lambda command,**kw:original([command[0],*command[3:]],**kw))
    output=tmp_path/'run/attempt.json'
    body={'model':'GLM-5.3','reasoning_effort':'low','messages':[{'role':'user','content':'Synthetic recovery check'}]}
    extra={'max_connect_attempts':6,'max_transport_failures':12} if mode=='pre_tls_three_then_ok' else {}
    result=a.ZCodeCLI(node=str(NODE),cli=str(cli),builtin=str(tmp_path/'unused.json'),**extra)(
        (body,h.zcode_policy().providers[0],str(key_file),output,30,.02,{}))
    assert result['connection_attempts']==attempts and result['safe_connect_retries']==retries
    assert result['raw']==({'ok':True} if success else None)
    events=[json.loads(s) for s in (output.with_suffix('')/'audit.jsonl').read_text().splitlines()]
    starts=[e['startedMs'] for e in events if e['event']=='rate_slot']
    assert len(starts)==attempts
    if retries:assert all(b-a>=20 for a,b in zip(starts,starts[1:]))
    state=json.loads((rate_limit.api_key_rate_directory('zcode_cli',key)/'state.json').read_text())
    if mode=='exhausted':
        assert state['fatal']['code']=='transport_exhausted' and result['delivery_status']=='not_sent'
        assert not events[-1].get('willRetry',False)
    if success:
        assert result['delivery_status']=='http_response_received' and not result['retryable']
        assert result['transport_error_code'] is None and len(result['transport_failures'])==retries
        assert state['transportFailures']==0
    if mode in ('unknown_reset','headers_timeout'):assert result['delivery_status']=='unknown'
    if mode in ('auth','bad_json','partial_stream'):assert result['http_status'] in (200,401)
    assert all(key not in p.read_text(encoding='utf8',errors='ignore') for p in (tmp_path/'run').rglob('*') if p.is_file())
