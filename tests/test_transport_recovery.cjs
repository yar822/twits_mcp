'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {recover}=require('../llm_backend/transport_recovery_v1.cjs');
const temp=()=>fs.mkdtempSync(path.join(os.tmpdir(),'transport-recovery-test-'));
const write=(dir,state)=>fs.writeFileSync(path.join(dir,'state.json'),JSON.stringify(state));
const read=dir=>JSON.parse(fs.readFileSync(path.join(dir,'state.json'),'utf8'));
const fatal=()=>({atMs:Date.now(),status:null,code:'transport_exhausted'});
const spec=directory=>({directory,maxAttempts:3,delayMs:1,probeTimeoutMs:30});
const healthy=async()=>({healthy:true,httpStatus:401,credentialsSent:false,inference:false});
async function main(){
  let checks=0;
  for(const stop of [{atMs:1,status:401,code:'auth'},{atMs:2,status:429,code:'1308'},{atMs:3,status:403,code:'forbidden'}]){
    const d=temp();write(d,{fatal:stop});let called=0;
    const r=await recover(spec(d),{probe:async()=>{called++;return healthy();}});
    assert.equal(r.status,'protected_stop');assert.equal(called,0);assert.deepEqual(read(d).fatal,stop);checks++;
  }
  {
    const d=temp(),state={fatal:fatal(),blockedUntilMs:Date.now()+5,degraded:true,lastRateLimitMs:123,lastStartMs:99,cleanSuccesses:4,transportFailures:3};write(d,state);
    const r=await recover(spec(d),{probe:healthy});const after=read(d);
    assert.equal(r.status,'recovered');assert.equal(after.fatal,null);assert.equal(after.transportFailures,0);
    for(const k of ['blockedUntilMs','degraded','lastRateLimitMs','lastStartMs','cleanSuccesses'])assert.equal(after[k],state[k]);checks++;
  }
  {
    const d=temp();write(d,{fatal:fatal()});let called=0;
    const r=await recover(spec(d),{probe:async()=>{called++;return {healthy:false,errorCode:'ECONNRESET'};}});
    assert.equal(r.status,'recovery_exhausted');assert.equal(called,3);assert.ok(read(d).fatal);
    const again=await recover(spec(d),{probe:async()=>{throw Error('Budget reset');}});assert.equal(again.status,'recovery_exhausted');checks++;
  }
  {
    const d=temp();write(d,{fatal:fatal()});let calls=0;
    const check=async()=>{calls++;await new Promise(r=>setTimeout(r,20));return healthy();};
    const both=await Promise.all([recover(spec(d),{probe:check}),recover(spec(d),{probe:check})]);
    assert.equal(calls,1);assert.ok(both.some(r=>r.status==='recovered'));checks++;
  }
  {
    const d=temp();write(d,{fatal:fatal()});
    const r=await recover(spec(d),{probe:async()=>{write(d,{...read(d),fatal:{atMs:99,status:429,code:'1308'}});return healthy();}});
    assert.equal(r.status,'protected_stop');assert.equal(read(d).fatal.code,'1308');checks++;
  }
  {
    const d=temp();write(d,{fatal:fatal(),lastRateLimitMs:1});
    const r=await recover(spec(d),{probe:async()=>{write(d,{...read(d),lastRateLimitMs:read(d).lastRateLimitMs+1});return healthy();}});
    assert.equal(r.status,'recovery_exhausted');assert.ok(read(d).fatal);checks++;
  }
  {
    const d=temp();write(d,{fatal:fatal(),blockedUntilMs:Date.now()+86400000});
    const r=await recover(spec(d),{probe:async()=>{throw Error('Cooldown bypassed');}});
    assert.equal(r.status,'cooldown_exceeds_recovery_budget');checks++;
  }
  {
    const d=temp(),flag=path.join(d,'stop');write(d,{fatal:fatal()});fs.writeFileSync(flag,'stop');
    const r=await recover({...spec(d),stopFile:flag},{probe:async()=>{throw Error('Stopped');}});
    assert.equal(r.status,'stopped');assert.ok(read(d).fatal);checks++;
  }
  {
    const d=temp();write(d,{fatal:null});let called=0;
    const r=await recover({...spec(d),requireProbe:true},{probe:async()=>{called++;return healthy();}});
    assert.equal(r.status,'connectivity_verified');assert.equal(called,1);assert.equal(read(d).fatal,null);checks++;
  }
  console.log(JSON.stringify({passed:checks,real_network_calls:0,model_calls:0}));
}
main().catch(e=>{console.error(e);process.exitCode=1;});
