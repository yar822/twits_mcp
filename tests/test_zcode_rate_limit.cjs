'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {spawn}=require('node:child_process');
const modulePath=path.resolve(__dirname,'../src/twits_mcp/zcode_rate_limit.cjs');
const {initial,onRateLimit,onSuccess,maybeRecover,retryAfter,createController,
  onTransportFailure,isTransientTransport}=require(modulePath);
async function main(){
  let state=onRateLimit(initial(),1000,0);
  assert.equal(state.blockedUntilMs,11000);assert.equal(state.degraded,true);
  state=onRateLimit(state,2000,45000);
  assert.equal(state.blockedUntilMs,47000);assert.equal(state.cleanSuccesses,0);
  assert.equal(onSuccess(state,1000,50000).cleanSuccesses,0);
  for(let i=0;i<10;i++)state=onSuccess(state,3000,60000+i);
  assert.equal(state.degraded,true); // successes alone cannot clear cooldown
  state=maybeRecover(state,302000);
  assert.equal(state.degraded,false);
  assert.equal(retryAfter('12',1000),12000);
  assert.equal(retryAfter('invalid',1000),0);
  assert.equal(retryAfter('Thu, 01 Jan 1970 00:00:03 GMT',1000),2000);
  assert(isTransientTransport({cause:{code:'UND_ERR_CONNECT_TIMEOUT'}}));
  assert(!isTransientTransport({cause:{code:'UNKNOWN'}}));
  let broken=initial();
  for(let i=0;i<3;i++)broken=onTransportFailure(broken,1000+i,'UND_ERR_CONNECT_TIMEOUT');
  assert.equal(broken.fatal.code,'transport_exhausted');
  const root=fs.mkdtempSync(path.join(os.tmpdir(),'twits_rate_test_'));
  try{
    const policy={normalMs:10,slowMs:80,firstPauseMs:10,repeatedPauseMs:30,
      recoveryMs:10000,recoverySuccesses:10,maxWaitMs:10000};
    const controller=createController(path.join(root,'dynamic'),policy);
    const first=await controller.acquire();
    const waiting=controller.acquire();
    await controller.limited(80);
    const second=await waiting;
    assert(second.startedMs-first.startedMs>=75,'existing waiters must observe new backoff');
    const recovery=createController(path.join(root,'connection'),{...policy,transportPauseMs:40});
    const before=await recovery.acquire();
    assert.equal(await recovery.transport('UND_ERR_CONNECT_TIMEOUT'),false);
    const after=await recovery.acquire();
    assert(after.startedMs-before.startedMs>=75);
    await recovery.success(after);
    assert.equal(JSON.parse(fs.readFileSync(path.join(root,'connection/state.json'))).transportFailures,0);
    await controller.fatal(401,'auth');
    await assert.rejects(controller.acquire(),/backend stopped/);
    // Eight real OS processes share actual-start spacing, not per-worker timers.
    const directory=path.join(root,'eight');
    const code=`const {createController}=require(${JSON.stringify(modulePath)});(async()=>{
      const c=createController(${JSON.stringify(directory)},${JSON.stringify({...policy,normalMs:15})});
      const s=await c.acquire();process.stdout.write(JSON.stringify(s));})().catch(()=>process.exit(1));`;
    const slots=await Promise.all(Array.from({length:8},()=>new Promise((resolve,reject)=>{
      const child=spawn(process.execPath,['-e',code],{windowsHide:true});let text='';
      child.stdout.on('data',s=>text+=s);child.on('error',reject);
      child.on('close',status=>status===0?resolve(JSON.parse(text)):reject(new Error('worker failed')));
    })));
    const starts=slots.map(s=>s.startedMs).sort((a,b)=>a-b);
    for(let i=1;i<starts.length;i++)assert(starts[i]-starts[i-1]>=15);
  }finally{fs.rmSync(root,{recursive:true,force:true});}
  process.stdout.write('Rate policy, dynamic backoff, Retry-After, fatal stop and8-process spacing passed\n');
}
main().catch(error=>{console.error(error);process.exitCode=1;});
