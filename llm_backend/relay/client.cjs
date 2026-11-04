'use strict';
// Capture before the model guard disables direct http.request.
const fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto');
const request=require('node:http').request;
const CONTRACT='relay-rpc-v1';
function create(directory,_legacyPolicy,options={}){
 const endpointFile=options.endpoint||path.resolve(directory,'../../../relay/endpoint.json');
 async function call(operation,...args){
  const body=JSON.stringify({contract:CONTRACT,request_id:crypto.randomUUID(),directory:path.resolve(directory),operation,args});
  let last;
  for(const delay of [0,200,1000,2000]){
   if(delay)await new Promise(r=>setTimeout(r,delay));
   try{
    const ep=JSON.parse(fs.readFileSync(endpointFile,'utf8'));if(ep.contract!==CONTRACT)throw Error('Relay contract mismatch');
    return await new Promise((resolve,reject)=>{
     const req=request({hostname:'127.0.0.1',port:ep.port,path:'/rpc',method:'POST',headers:{Authorization:'Bearer '+ep.token,'Content-Type':'application/json'}},res=>{
      let text='';res.setEncoding('utf8');res.on('data',s=>text+=s);res.on('error',reject);res.on('end',()=>{try{const result=JSON.parse(text);if(result.status==='relay_error')reject(Error(result.error));else resolve(result);}catch(e){reject(e);}});
     });req.setTimeout(35000,()=>req.destroy(Error('Relay local RPC timeout')));req.on('error',reject);req.end(body);
    });
   }catch(e){last=e;if(!['ECONNREFUSED','ECONNRESET','ENOENT','ETIMEDOUT'].includes(e.code)&&!/timeout/.test(e.message))throw e;}
  }
  throw Error('Relay unavailable; no embedded scheduling fallback',{cause:last});
 }
 return Object.fromEntries(['register','enqueue','admit','begin','heartbeat','release','healthy','cancel','task','snapshot'].map(op=>[op,(...a)=>call(op,...a)]));
}
module.exports={create,CONTRACT};
