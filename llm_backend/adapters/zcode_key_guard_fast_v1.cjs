'use strict';
const fs=require('node:fs');
const http=require('node:http'),https=require('node:https');
const {createController,retryAfter,transportCode,isTransientTransport}=require('./cli_rate_limit_fast_v1.cjs');
function safePreSendFailure(error) {
  // Generic ECONNRESET/ETIMEDOUT can follow delivery; only explicit connect evidence qualifies.
  for(let cause=error,depth=0;cause&&depth<8;cause=cause.cause,depth++) {
    if(['EAI_AGAIN','ENOTFOUND','ECONNREFUSED','UND_ERR_CONNECT_TIMEOUT'].includes(cause.code))return true;
    if(cause.code==='ECONNRESET'&&/before secure TLS connection was established/i.test(cause.message||''))return true;
  }
  return false;
}
function install() {
  const spec=JSON.parse(fs.readFileSync(process.env.TWITS_ZCODE_SPEC,'utf8'));
  const audit=event=>fs.appendFileSync(spec.audit,JSON.stringify({atUtc:new Date().toISOString(),...event})+'\n');
  const controller=createController(spec.controller,spec.policy,audit,{transportFailuresLocal:true,retryDelaysMs:spec.retryDelaysMs});
  const prompt=fs.readFileSync(spec.promptFile,'utf8');
  const index=process.argv.indexOf('--prompt');
  if(index<0||process.argv[index+1]!=='__TWITS_INLINE__')throw new Error('Missing inline prompt placeholder');
  process.argv[index+1]=prompt;
  let sent=0,used=false;
  const maxConnectAttempts=spec.maxConnectAttempts??1;
  if(!Number.isInteger(maxConnectAttempts)||maxConnectAttempts<1||maxConnectAttempts>8)
    throw new Error('Connect attempt limit must be1..8');
  const fetch=globalThis.fetch.bind(globalThis);
  // The CLI's overall timeout does not change fetch's short connection timeout.
  const makeDispatcher=()=>spec.undiciModule?new(require(spec.undiciModule).Agent)({
    connect:{timeout:spec.connectTimeoutMs},headersTimeout:600000,bodyTimeout:600000}):undefined;
  let dispatcher=makeDispatcher();
  function contains(value) {
    return typeof value==='string'?value.includes(prompt):Array.isArray(value)?value.some(contains):
      value&&typeof value==='object'?Object.values(value).some(contains):false;
  }
  globalThis.fetch=async(input,init)=>{
    const url=new URL(typeof input==='string'?input:input.url||String(input));
    if(url.href!=='https://api.z.ai/api/anthropic/v1/messages') {
      audit({event:'blocked_network',origin:url.origin,path:url.pathname});
      throw new Error('Only the selected API-key inference endpoint is allowed');
    }
    if(used)throw new Error('One inference request per CLI attempt; continuation/retry blocked');
    const method=init?.method||input.method||'GET';
    let text=init?.body;
    if(text instanceof Uint8Array)text=Buffer.from(text).toString('utf8');
    if(text===undefined&&input instanceof Request)text=await input.clone().text();
    const body=JSON.parse(text);
    if(method.toUpperCase()!=='POST'||body.model!==spec.model||body.stream!==true||!contains(body.messages))
      throw new Error('Unexpected model, prompt or request format');
    delete body.tools;delete body.tool_choice;
    if(spec.wireMessagesFile) {
      const messages=JSON.parse(fs.readFileSync(spec.wireMessagesFile,'utf8'));
      if(messages.length!==2||messages[0].role!=='system'||messages[1].role!=='user'||
        messages.some(m=>typeof m.content!=='string'))throw new Error('Invalid fixed-system messages');
      body.system=[{type:'text',text:messages[0].content,cache_control:{type:'ephemeral'}}];
      body.messages=[{role:'user',content:[{type:'text',text:messages[1].content}]}];
      // No headers, credentials or native CLI metadata in this audit artifact.
      fs.writeFileSync(spec.outboundFile,JSON.stringify({system:body.system,messages:body.messages}));
    }
    body.thinking={type:'enabled'};body.output_config={...body.output_config,effort:spec.effort};
    body.max_tokens=spec.maxOutputTokens;
    used=true;
    let response,slot;
    for(let attempt=1;attempt<=maxConnectAttempts;attempt++) {
      slot=await controller.acquire();
      sent++;
      audit({event:'model_request',number:sent,model:body.model,maxOutputTokens:body.max_tokens,
        effort:body.output_config.effort,thinking:body.thinking.type});
      try {
        response=await fetch(input,{...init,body:JSON.stringify(body),redirect:'manual',
          ...(dispatcher?{dispatcher}:{})});
        break;
      } catch(e) {
        const retryable=isTransientTransport(e),safePreSend=safePreSendFailure(e);
        const fatal=retryable?await controller.transport(transportCode(e)):true;
        if(!retryable)await controller.limited(spec.policy.transportPauseMs);
        const willRetry=retryable&&safePreSend&&!fatal&&attempt<maxConnectAttempts;
        audit({event:'transport_error',code:transportCode(e),retryable:retryable&&!fatal,
          safePreSend,connectionAttempt:attempt,willRetry});
        if(!willRetry)throw e;
        audit({event:'transport_retry_scheduled',nextConnectionAttempt:attempt+1,
          maxConnectAttempts,code:transportCode(e),sharedCooldown:true});
        if(dispatcher)await dispatcher.destroy();
        dispatcher=makeDispatcher();
      }
    }
    let code=null;
    if(response.status>=400) {
      try {const b=await response.clone().json();code=String(b.error?.code||b.error?.type||b.code||'unknown');}
      catch {code='unknown';}
    }
    const after=retryAfter(response.headers.get('retry-after'),Date.now());
    audit({event:'model_response',status:response.status,code,retryAfterMs:after});
    if(response.status===429&&code==='1302')await controller.limited(after);
    else if([401,402,403,429].includes(response.status))await controller.fatal(response.status,code);
    else if(response.status>=500)await controller.limited(Math.max(after,spec.policy.transportPauseMs));
    // A bad request/schema/model decision stops this attempt, not every run
    // using the credential. Authentication/quota and cooldowns are key-wide.
    if(response.body) {
      const stream=response.body.pipeThrough(new TransformStream({
        transform(chunk,next){fs.appendFileSync(spec.responseFile,chunk);next.enqueue(chunk);},
        async flush(){if(response.status===200)await controller.success(slot);audit({event:'response_finished'});}
      }));
      return new Response(stream,{status:response.status,statusText:response.statusText,headers:response.headers});
    }
    return response;
  };
  for(const module of [http,https])module.request=module.get=()=>{throw new Error('Unguarded HTTP transport blocked');};
  audit({event:'guard_installed',auth:'api_key',oauth:false,
    connectTimeoutMs:dispatcher?spec.connectTimeoutMs:null,maxConnectAttempts});
}
module.exports={safePreSendFailure};
if(process.env.TWITS_ZCODE_SPEC)install();
