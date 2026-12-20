'use strict';
const fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto');

function configuredKey(root,directory){
 try{
  const key=fs.readFileSync(path.join(root,'_secrets/zcode_api.txt'),'utf8').trim();
  if(key.length<20||key.length>300||/\s/.test(key))return null;
  const id=crypto.createHash('sha256').update('llm-rate-key/v1\0zcode_cli\0'+key).digest('hex');
  return id===path.basename(directory)?key:null;
 }catch{return null;}
}

function quotaStatus(document,now=Date.now()){
 if(document?.success!==true||document.code!==200||!Array.isArray(document.data?.limits))
  return {available:false,reason:'invalid_quota_response'};
 const limits=document.data.limits;
 const windows=[];
 for(const [name,unit]of [['five_hour',3],['weekly',6]]){
  const found=limits.filter(value=>['CREDIT_LIMIT','TOKENS_LIMIT'].includes(value.type)&&
   value.unit===unit&&(unit!==3||value.number===5));
  if(found.length!==1||typeof found[0].remaining!=='number'||
     !Number.isFinite(found[0].remaining)||found[0].remaining<0)
   return {available:false,reason:'unknown_quota_window'};
  const value=found[0];
  const nextResetTime=Number.isSafeInteger(value.nextResetTime)&&value.nextResetTime>now?
   value.nextResetTime:null;
  windows.push({window:name,remaining:value.remaining,nextResetTime});
 }
 const empty=windows.filter(value=>value.remaining===0);
 const retryAfterMs=empty.reduce((delay,value)=>Math.max(delay,
  value.nextResetTime===null?300000:value.nextResetTime-now+10000),0);
 return {available:empty.length===0,reason:empty.length?'quota_exhausted':'quota_available',
  windows,retryAfterMs};
}

async function quota(key,send=fetch){
 try{
  const response=await send('https://api.z.ai/api/monitor/usage/quota/limit',{
   method:'GET',redirect:'error',signal:AbortSignal.timeout(10000),
   headers:{authorization:key}});
  if(response.status!==200)return {available:false,reason:'quota_http_error',status:response.status};
  return {...quotaStatus(await response.json()),status:response.status};
 }catch{return {available:false,reason:'quota_unavailable'};}
}

async function probe(key,send=fetch){
 let status=null;
 try{
  const response=await send('https://api.z.ai/api/anthropic/v1/messages',{
   method:'POST',redirect:'error',signal:AbortSignal.timeout(15000),
   headers:{Authorization:'Bearer '+key,'Content-Type':'application/json','anthropic-version':'2023-06-01'},
   body:JSON.stringify({model:'GLM-5.3',max_tokens:32,stream:false,thinking:{type:'disabled'},
    messages:[{role:'user',content:'Reply with OK.'}]}),
  });
  status=response.status;
  const retry=response.headers.get('Retry-After');
  const seconds=Number(retry);
  const retryAfterMs=retry===null?0:Number.isFinite(seconds)?Math.max(0,seconds*1000):
   Math.max(0,(Date.parse(retry)||0)-Date.now());
  const reply=await response.json().catch(()=>null);
  const code=String(reply?.error?.code??reply?.code??'');
  const success=status===200&&!reply?.error&&reply?.type==='message'&&reply?.stop_reason==='end_turn'&&
   Array.isArray(reply.content)&&reply.content.some(part=>part.type==='text'&&typeof part.text==='string'&&part.text.trim());
  return {success:!!success,status,code:/^\d{3,6}$/.test(code)?code:null,retryAfterMs};
 }catch{return {success:false,status,delivery:'unknown'};}
}

async function recover(scheduler,jobId,key,send=fetch){
 const claim=await scheduler.recoveryStart(jobId);
 if(claim.status!=='started')return;
 let result={success:false,reason:'recovery_interrupted'};
 try{
  const available=await quota(key,send);
  result={success:false,quota:available,retryAfterMs:available.retryAfterMs||0};
  if(available.available){
   const begun=await scheduler.recoveryProbeBegin(claim.id);
   if(begun.status==='started')result={...await probe(key,send),quota:available};
  }
 }finally{
  await scheduler.recoveryFinish(claim.id,result);
 }
}

module.exports={configuredKey,quotaStatus,quota,probe,recover};
