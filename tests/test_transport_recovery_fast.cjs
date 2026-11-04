const assert=require('node:assert/strict'),fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {recover}=require('../llm_backend/transport_recovery_v3.cjs');
const temp=()=>fs.mkdtempSync(path.join(os.tmpdir(),'fast-recovery-'));
const read=d=>JSON.parse(fs.readFileSync(path.join(d,'state.json'),'utf8'));
const write=(d,s)=>fs.writeFileSync(path.join(d,'state.json'),JSON.stringify(s));
const stop=n=>({atMs:n,status:null,code:'transport_exhausted'});
async function main(){let passed=0;
 for(const mode of ['healthy','auth','quota']){
  const d=temp(),fatal=mode==='healthy'?null:{atMs:1,status:mode==='auth'?401:429,code:mode};write(d,{fatal});
  const r=await recover({directory:d,maxAttempts:3,delayMs:10000,probeTimeoutMs:15000,cycleWaitMs:600000,budgetKind:'transport',noProgressDeadlineMs:1000000},
   {clock:()=>1000,probe:async()=>{throw Error('Must not probe');}});
  assert.equal(r.status,mode==='healthy'?'not_stopped':'protected_stop');assert.deepEqual(read(d).fatal,fatal);passed++;
 }
 {
  const d=temp();write(d,{fatal:stop(1),blockedUntilMs:0});let at=1000;const starts=[];
  const r=await recover({directory:d,maxAttempts:3,delayMs:10000,probeTimeoutMs:15000,cycleWaitMs:600000,budgetKind:'transport',noProgressDeadlineMs:1000000},
   {clock:()=>at,sleep:async ms=>{at+=ms},probe:async()=>{starts.push(at);at+=15000;return {healthy:false,errorCode:'ETIMEDOUT'};}});
  assert.deepEqual(starts,[1000,26000,51000]);assert.equal(r.status,'cycle_exhausted');assert.equal(at,66000);assert.equal(r.retryNotBeforeMs,666000);passed++;
 }
 {
  const d=temp();write(d,{fatal:stop(1),blockedUntilMs:4000});let at=1000,changed=false;
  const r=await recover({directory:d,maxAttempts:3,delayMs:10000,probeTimeoutMs:15000,cycleWaitMs:600000,budgetKind:'transport',noProgressDeadlineMs:1000000},
   {clock:()=>at,sleep:async ms=>{at+=ms;if(!changed){write(d,{...read(d),fatal:stop(2)});changed=true;}},probe:async()=>({healthy:true,httpStatus:401})});
  assert.equal(r.status,'recovered');assert.equal(read(d).fatal,null);assert.equal(r.events.find(e=>e.event==='probe_started').fatal.atMs,2);passed++;
 }
 {
  const d=temp();write(d,{fatal:stop(1)});let at=1000;
  const r=await recover({directory:d,maxAttempts:3,delayMs:10000,probeTimeoutMs:15000,cycleWaitMs:600000,budgetKind:'transport',noProgressDeadlineMs:1000000},
   {clock:()=>at,sleep:async ms=>{at+=ms},probe:async()=>{write(d,{...read(d),fatal:{atMs:2,status:401,code:'auth'}});return {healthy:true,httpStatus:401};}});
  assert.equal(r.status,'protected_stop');assert.ok(r.events.some(e=>e.event==='connectivity_probe'&&e.healthy));assert.equal(read(d).fatal.status,401);passed++;
 }
 console.log(JSON.stringify({passed,network_calls:0}));
}
main().catch(e=>{console.error(e);process.exitCode=1});
