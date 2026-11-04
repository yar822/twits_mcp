"""Synthetic native SSE receiver tests; all fetch calls are intercepted locally."""
import json
from pathlib import Path
import pytest
from llm_backend.adapters.zcode_stream import ZCodeStreamAPI
from llm_backend.execution import Provider
from llm_backend import rate_limit


@pytest.mark.parametrize('mode',['complete','crlf_chunks','truncated','socket_error','no_stop','token_limit','bad_json','http401'])
def test_receiver_requires_complete_stream_and_never_retries(tmp_path,monkeypatch,mode):
    key='fixture-credential-only-012345678901';key_file=tmp_path/'key';key_file.write_text(key)
    monkeypatch.setattr(rate_limit,'RUNTIME_DIRECTORY',tmp_path/'rate')
    events=[dict(type='message_start',message=dict(usage=dict(input_tokens=20))),
        dict(type='content_block_delta',index=0,delta=dict(type='thinking_delta',thinking='Synthetic reasoning')),
        dict(type='content_block_delta',index=1,delta=dict(type='text_delta',text='{"fixture":true}' if mode!='bad_json' else '{badjson')),
        dict(type='message_delta',delta=dict(stop_reason='max_tokens' if mode=='token_limit' else 'end_turn'),usage=dict(output_tokens=7)),
        dict(type='message_stop')]
    if mode in ('truncated','socket_error'):events=events[:2]
    if mode=='no_stop':events=events[:-1]
    stream=''.join('data: '+json.dumps(e)+'\n\n' for e in events)
    if mode=='truncated':stream+='event: content_block_delta\nda'
    if mode=='crlf_chunks':stream=stream.replace('\n','\r\n')
    preload=tmp_path/'mock_fetch.cjs'
    preload.write_text("""
let calls=0;globalThis.fetch=async(url,options)=>{
 if(++calls!==1||url!=='https://api.z.ai/api/anthropic/v1/messages')throw Error('Unexpected provider call');
 const body=JSON.parse(options.body);
 if(body.tools||body.max_tokens!==32768||body.output_config.effort!=='high'||!options.headers.Authorization)throw Error('Wrong request');
 if(__MODE__==='http401')return new Response('{}',{status:401});
 const data=new TextEncoder().encode(__STREAM__);let offset=0;
 return new Response(new ReadableStream({pull(c){
  if(offset>=data.length){if(__MODE__==='socket_error')c.error(Object.assign(Error('private error'),{code:'ECONNRESET'}));else c.close();return;}
  c.enqueue(data.slice(offset,offset+1));offset++;
 }}),{status:200});
};
""".replace('__MODE__',json.dumps(mode)).replace('__STREAM__',json.dumps(stream)),encoding='utf-8')
    import subprocess
    real=subprocess.run
    def run(command,**kw):
        if Path(command[-1]).name=='zcode_stream.cjs':command=[command[0],'--require',str(preload),*command[1:]]
        return real(command,**kw)
    monkeypatch.setattr('llm_backend.adapters.zcode_stream.subprocess.run',run)
    body=dict(model='GLM-5.3',max_tokens=32768,reasoning_effort='high',messages=[dict(role='system',content='Frozen fixture'),dict(role='user',content='Synthetic payload')])
    result=ZCodeStreamAPI()((body,Provider('zcode-cli','Z.ai'),key_file,tmp_path/'request.json',30,0,{}))
    assert result['inference_requests']==1
    if mode in ('complete','crlf_chunks'):
        assert result['raw']=={'fixture':True} and result['stream_complete'] and result['usage']['final_usage_available']
    else:assert result['raw'] is None and result['error']
    if mode=='socket_error':assert result['transport_error_code']=='ECONNRESET'
    if mode=='token_limit':assert result['failure_kind']=='token_limit'
    for p in (tmp_path/'request').rglob('*'):
        if p.is_file():assert key not in p.read_text(encoding='utf-8',errors='replace')
