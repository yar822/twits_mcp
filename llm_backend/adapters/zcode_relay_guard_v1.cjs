'use strict';
const fs=require('node:fs'),http=require('node:http'),https=require('node:https');
const {create}=require('../relay/client.cjs');
const {retryAfter,transportCode}=require('./cli_rate_limit_fast_v1.cjs');
function safePreSendFailure(error) {
  // Generic ECONNRESET/ETIMEDOUT can follow delivery; only explicit connect evidence qualifies.
  for(let cause=error,depth=0;cause&&depth<8;cause=cause.cause,depth++) {
    if(['EAI_AGAIN','ENOTFOUND','ECONNREFUSED','UND_ERR_CONNECT_TIMEOUT'].includes(cause.code))return true;
    if(cause.code==='ECONNRESET'&&/before secure TLS connection was established/i.test(cause.message||''))return true;
  }
  return false;
}

function install(){
 const spec=JSON.parse(fs.readFileSync(process.env.TWITS_ZCODE_SPEC,'utf8'));
 const audit=e=>fs.appendFileSync(spec.audit,JSON.stringify({atUtc:new Date().toISOString(),...e})+'\n');
 const scheduler=create(spec.controller,spec.schedulerPolicy),lease=spec.schedulerLease;
 const prompt=fs.readFileSync(spec.promptFile,'utf8'),index=process.argv.indexOf('--prompt');
 if(index<0||process.argv[index+1]!=='__TWITS_INLINE__')throw Error('Missing inline prompt');process.argv[index+1]=prompt;
 const native=globalThis.fetch.bind(globalThis);let used=false,heartbeat,dispatcher;
 const stopHeartbeat=()=>{if(heartbeat)clearInterval(heartbeat);};
 globalThis.fetch=async(input,init)=>{
  const url=new URL(typeof input==='string'?input:input.url||String(input));
  if(url.href!=='https://api.z.ai/api/anthropic/v1/messages'){audit({event:'blocked_network',origin:url.origin,path:url.pathname});throw Error('Only selected key endpoint allowed');}
  if(used)throw Error('Executor permits exactly one connection attempt');used=true;
  let text=init?.body;if(text instanceof Uint8Array)text=Buffer.from(text).toString('utf8');
  if(text===undefined&&input instanceof Request)text=await input.clone().text();
  const body=JSON.parse(text);
  if((init?.method||input.method||'GET').toUpperCase()!=='POST'||body.model!==spec.model||body.stream!==true)throw Error('Unexpected model/request');
  delete body.tools;delete body.tool_choice;
  const messages=JSON.parse(fs.readFileSync(spec.wireMessagesFile,'utf8'));
  if(messages.length!==2||messages[0].role!=='system'||messages[1].role!=='user'||messages.some(m=>typeof m.content!=='string'))throw Error('Invalid frozen source layout');
  body.system=[{type:'text',text:messages[0].content,cache_control:{type:'ephemeral'}}];body.messages=[{role:'user',content:[{type:'text',text:messages[1].content}]}];
  body.thinking={type:'enabled'};body.output_config={...body.output_config,effort:spec.effort};body.max_tokens=spec.maxOutputTokens;
  fs.writeFileSync(spec.outboundFile,JSON.stringify({system:body.system,messages:body.messages}));
  const admission=await scheduler.begin(lease,process.pid);
  if(admission.status!=='started'){audit({event:'admission_denied',...admission,lease});throw Error('Scheduler cancelled before send');}
  heartbeat=setInterval(()=>scheduler.heartbeat(lease).catch(()=>{}),10000);heartbeat.unref();
  dispatcher=spec.undiciModule?new(require(spec.undiciModule).Agent)({connect:{timeout:spec.connectTimeoutMs},headersTimeout:spec.responseTimeoutMs,bodyTimeout:spec.responseTimeoutMs}):undefined;
  audit({event:'model_request',number:1,model:body.model,effort:spec.effort,maxOutputTokens:body.max_tokens,thinking:'enabled',schedulerLease:lease,relay:admission.relay});
  let response;
  try{response=await native(input,{...init,body:JSON.stringify(body),redirect:'manual',...(dispatcher?{dispatcher}:{})});}
  catch(e){
   const safe=safePreSendFailure(e);audit({event:'transport_error',code:transportCode(e),safePreSend:safe,connectionAttempt:1,willRetry:false});
   stopHeartbeat();await scheduler.release(lease,{kind:safe?'not_sent':'uncertain_delivery',code:transportCode(e)});if(dispatcher)await dispatcher.destroy();throw e;
  }
  let code=null;if(response.status>=400){try{const x=await response.clone().json();code=String(x.error?.code||x.error?.type||x.code||'unknown');}catch{code='unknown';}}
  const after=retryAfter(response.headers.get('retry-after'),Date.now());
  audit({event:'model_response',status:response.status,code,retryAfterMs:after});await scheduler.heartbeat(lease,'streaming');
  const outcome=response.status===429&&code==='1302'?{kind:'rate_limited',retryAfterMs:after}:
   [401,402,403,429].includes(response.status)?{kind:'protected_stop',httpStatus:response.status,code}:
   response.status>=500?{kind:'server_cooldown',retryAfterMs:after}:{kind:'http_complete',httpStatus:response.status};
  let finished=false;
  async function close(value){if(finished)return;finished=true;stopHeartbeat();await scheduler.release(lease,value);if(dispatcher)await dispatcher.destroy();}
  if(!response.body){await close(outcome);return response;}
  const reader=response.body.getReader();
  const stream=new ReadableStream({
   async pull(controller){try{const x=await reader.read();if(x.done){await close(outcome);audit({event:'response_finished'});controller.close();}else{fs.appendFileSync(spec.responseFile,x.value);controller.enqueue(x.value);}}catch(e){await close({kind:'uncertain_delivery'});audit({event:'stream_incomplete'});controller.error(e);}},
   async cancel(reason){await close({kind:'uncertain_delivery'});await reader.cancel(reason);}
  });
  return new Response(stream,{status:response.status,statusText:response.statusText,headers:response.headers});
 };
 for(const module of [http,https])module.request=module.get=()=>{throw Error('Unguarded network blocked');};
 audit({event:'guard_installed',auth:'api_key',oauth:false,connectTimeoutMs:spec.connectTimeoutMs,maxConnectAttempts:1,schedulerLease:lease,relayContract:'relay-rpc-v1'});
}
module.exports={install};if(process.env.TWITS_ZCODE_SPEC)install();
