const assert=require('node:assert/strict'),fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {createController}=require('../llm_backend/adapters/cli_rate_limit_v2.cjs');
async function main(){let passed=0;
 const policy={normalMs:1,slowMs:1,transportPauseMs:1,firstPauseMs:1,repeatedPauseMs:1,maxWaitMs:1000};
 for(const fatal of [{atMs:1,status:401,code:'auth'},{atMs:1,status:429,code:'quota'}]){
  const d=fs.mkdtempSync(path.join(os.tmpdir(),'local-transport-'));fs.writeFileSync(path.join(d,'state.json'),JSON.stringify({fatal,blockedUntilMs:0,lastStartMs:null}));
  const c=createController(d,policy,()=>{},{transportFailuresLocal:true});await assert.rejects(c.acquire(),/backend stopped/);passed++;
 }
 {
  const d=fs.mkdtempSync(path.join(os.tmpdir(),'local-transport-'));const file=path.join(d,'state.json');
  const fatal={atMs:1,status:null,code:'transport_exhausted'};fs.writeFileSync(file,JSON.stringify({fatal,blockedUntilMs:0,lastStartMs:null,degraded:false,transportFailures:3}));
  const events=[];const c=createController(d,policy,e=>events.push(e),{transportFailuresLocal:true});
  await c.acquire();assert.deepEqual(JSON.parse(fs.readFileSync(file)).fatal,fatal);passed++;
  const before=fs.readFileSync(file,'utf8');assert.equal(await c.transport('ECONNRESET'),false);assert.equal(await c.transport('ECONNRESET'),false);assert.equal(await c.transport('ECONNRESET'),true);
  assert.equal(fs.readFileSync(file,'utf8'),before);assert.equal(events.filter(e=>e.event==='request_transport_failure').length,3);passed++;
 }
 console.log(JSON.stringify({passed,network_calls:0}));
}
main().catch(e=>{console.error(e);process.exitCode=1});
