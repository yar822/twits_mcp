'use strict';
// One explicit request to the same Z.ai endpoint; no CLI session or continuation.
const fs=require('node:fs');
const {createController,retryAfter}=require('./cli_rate_limit.cjs');
const URL='https://api.z.ai/api/anthropic/v1/messages';
async function run(spec) {
  const audit=e=>fs.appendFileSync(spec.audit,JSON.stringify({atUtc:new Date().toISOString(),...e})+'\n');
  const ctl=createController(spec.controller,spec.policy,audit);
  const key=fs.readFileSync(spec.keyFile,'utf8').replace(/^\uFEFF/,'').trim();
  if(key.length<20||key.length>300||/\s/.test(key))throw Error('Invalid credential file');
  const body=JSON.parse(fs.readFileSync(spec.bodyFile,'utf8'));
  if(!['GLM-5.3','GLM-5.3-Flash'].includes(body.model)||body.stream!==true||body.tools||body.tool_choice||
     !['low','high','max'].includes(body.output_config?.effort)||body.max_tokens!==32768)throw Error('Invalid explicit request');
  const slot=await ctl.acquire();const began=Date.now();
  const result={http_status:null,inference_requests:1,transport:'zcode-native-sse/v1',stream_complete:false};
  audit({event:'model_request',number:1,model:body.model,maxOutputTokens:body.max_tokens,effort:body.output_config.effort,thinking:body.thinking.type});
  const timer=AbortSignal.timeout(spec.timeoutMs);let reader;let dispatcher;
  try {
    dispatcher=spec.undiciModule?new(require(spec.undiciModule).Agent)({connect:{timeout:120000},headersTimeout:spec.timeoutMs,bodyTimeout:spec.timeoutMs}):undefined;
    const response=await fetch(URL,{method:'POST',redirect:'manual',headers:{'Authorization':'Bearer '+key,'Content-Type':'application/json','anthropic-version':'2023-06-01'},
      body:JSON.stringify(body),signal:timer,...(dispatcher?{dispatcher}:{})});
    result.http_status=response.status;
    audit({event:'model_response',status:response.status});
    if(response.status!==200) {
      result.error='HTTP_'+response.status;
      if([401,402,403].includes(response.status))await ctl.fatal(response.status,'credential_or_quota');
      else if(response.status===429)await ctl.limited(retryAfter(response.headers.get('retry-after'),Date.now()));
      return result;
    }
    if(!response.body)throw Error('Missing response body');
    reader=response.body.getReader();const decoder=new TextDecoder();let pending='';let stop=false;let stopReason=null;let protocolError=false;
    function consume(text) {
      pending=(pending+text).replace(/\r\n/g,'\n');let end;
      while((end=pending.indexOf('\n\n'))>=0) {
        const block=pending.slice(0,end);pending=pending.slice(end+2);
        const data=block.split('\n').filter(l=>l.startsWith('data:')).map(l=>l.slice(5).trimStart()).join('\n');
        if(!data)continue;
        let event;try{event=JSON.parse(data);}catch{protocolError=true;continue;}
        if(event.type==='message_delta')stopReason=event.delta?.stop_reason||stopReason;
        if(event.type==='message_stop')stop=true;
        if(event.type==='error')protocolError=true;
      }
    }
    while(true) {
      const {done,value}=await reader.read();if(done)break;
      fs.appendFileSync(spec.responseFile,value);consume(decoder.decode(value,{stream:true}).replace(/\r\n/g,'\n'));
    }
    consume(decoder.decode());result.stop_reason=stopReason;
    result.stream_complete=stop&&stopReason==='end_turn'&&!protocolError&&!pending.trim();
    result.pending_characters=pending.length;
    if(result.stream_complete){await ctl.success(slot);audit({event:'response_finished',protocolComplete:true,elapsedMs:Date.now()-began});}
    else {
      result.error=stopReason==='max_tokens'?'Output token limit reached':'Incomplete GLM stream';
      result.failure_kind=stopReason==='max_tokens'?'token_limit':'stream_incomplete';
      await ctl.transport('STREAM_INCOMPLETE');audit({event:'stream_incomplete',stopReason,sawMessageStop:stop,pendingCharacters:pending.length,protocolError});
    }
  } catch(error) {
    result.error='GLM stream interrupted';result.failure_kind='transport';
    result.transport_error_code=error?.cause?.code||error?.code||error?.name||'UNKNOWN';
    // Do not persist exception messages: they can contain request/credential data.
    await ctl.transport(String(result.transport_error_code));
    audit({event:'stream_error',code:String(result.transport_error_code),elapsedMs:Date.now()-began});
  } finally {if(reader)reader.releaseLock();if(dispatcher)await dispatcher.destroy();}
  return result;
}
if(require.main===module) {
  const spec=JSON.parse(fs.readFileSync(0,'utf8'));
  run(spec).then(result=>fs.writeFileSync(spec.resultFile,JSON.stringify(result))).catch(error=>{
    fs.writeFileSync(spec.resultFile,JSON.stringify({error:'Stream driver failed',failure_kind:error?.name||'UnknownError',inference_requests:0}));process.exitCode=1;
  });
}
module.exports={run};
