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
   Array.isArray(reply.content)&&reply.content.some(part=>part.type==='text'&&part.text.trim());
  return {success:!!success,status,code:/^\d{3,6}$/.test(code)?code:null,retryAfterMs};
 }catch{return {success:false,status,delivery:'unknown'};}
}

async function recover(scheduler,jobId,key){
 const claim=await scheduler.recoveryStart(jobId);
 if(claim.status!=='started')return;
 const result=await probe(key);
 await scheduler.recoveryFinish(claim.id,result);
}

module.exports={configuredKey,probe,recover};
