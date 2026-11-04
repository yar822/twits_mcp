'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {recover}=require('../llm_backend/transport_recovery_v2.cjs');
const temp=()=>fs.mkdtempSync(path.join(os.tmpdir(),'transport-cycle-test-'));
const write=(d,s)=>fs.writeFileSync(path.join(d,'state.json'),JSON.stringify(s));
const read=d=>JSON.parse(fs.readFileSync(path.join(d,'state.json'),'utf8'));
const stop=()=>({atMs:1,status:null,code:'transport_exhausted'});
async function main(){
 let passed=0;
 for(const fatal of [{atMs:1,status:401,code:'auth'},{atMs:2,status:429,code:'1308'}]){
  const d=temp();write(d,{fatal});
  const s={directory:d,maxAttempts:3,delayMs:1,probeTimeoutMs:30,cycleWaitMs:600000,budgetKind:'transport',noProgressDeadlineMs:Date.now()+3600000};
  const r=await recover(s,{probe:async()=>{throw Error('Protected stop');}});
  assert.equal(r.status,'protected_stop');assert.deepEqual(read(d).fatal,fatal);passed++;
 }
 {
  const d=temp();write(d,{fatal:stop(),degraded:true,blockedUntilMs:0,transportRecovery:{attempts:[1,2,3]}});
  let at=1000,calls=0;const deps={clock:()=>at,sleep:async ms=>{at+=ms},probe:async()=>{calls++;return {healthy:false}}};
  const s={directory:d,maxAttempts:3,delayMs:1,probeTimeoutMs:30,cycleWaitMs:600000,budgetKind:'transport',noProgressDeadlineMs:4000000};
  assert.equal((await recover(s,deps)).status,'cycle_exhausted');assert.equal(calls,3);
  assert.equal((await recover(s,deps)).status,'cycle_exhausted');assert.equal(calls,3);
  at+=600000;
  const healthy={...deps,probe:async()=>{calls++;return {healthy:true,httpStatus:401}}};
  assert.equal((await recover(s,healthy)).status,'recovered');assert.equal(calls,4);
  assert.equal(read(d).fatal,null);assert.equal(read(d).degraded,true);
  assert.deepEqual(read(d).transportRecovery.attempts,[1,2,3]);passed++;
 }
 {
  const d=temp();write(d,{fatal:stop()});let at=1000,calls=0;
  const deps={clock:()=>at,sleep:async ms=>{at+=ms},probe:async()=>{calls++;return {healthy:false}}};
  const s={directory:d,maxAttempts:3,delayMs:1,probeTimeoutMs:30,cycleWaitMs:600000,budgetKind:'startup',noProgressDeadlineMs:4000000,requireProbe:true};
  assert.equal((await recover(s,deps)).status,'cycle_exhausted');assert.equal(calls,3);
  s.budgetKind='transport';
  const r=await recover(s,{...deps,probe:async()=>({healthy:true,httpStatus:401})});
  assert.equal(r.status,'recovered');passed++;
 }
 {
  const d=temp();write(d,{fatal:stop()});let at=1000;
  const r=await recover({directory:d,maxAttempts:3,delayMs:1,probeTimeoutMs:30,cycleWaitMs:600000,budgetKind:'transport',noProgressDeadlineMs:1000},
    {clock:()=>at,sleep:async ms=>{at+=ms},probe:async()=>{throw Error('Expired');}});
  assert.equal(r.status,'no_progress_timeout');assert.ok(read(d).fatal);passed++;
 }
 {
  const d=temp();write(d,{fatal:stop()});const s={directory:d,maxAttempts:3,delayMs:1,probeTimeoutMs:30,cycleWaitMs:600000,budgetKind:'transport',noProgressDeadlineMs:Date.now()+3600000};let calls=0;
  const probe=async()=>{calls++;write(d,{...read(d),fatal:{atMs:2,status:401,code:'auth'}});return {healthy:true}};
  assert.equal((await recover(s,{probe})).status,'protected_stop');assert.equal(read(d).fatal.status,401);passed++;
 }
 console.log(JSON.stringify({passed,real_network_calls:0}));
}
main().catch(e=>{console.error(e);process.exitCode=1});
