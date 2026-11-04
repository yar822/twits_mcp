'use strict';
const fs=require('node:fs'),path=require('node:path'),os=require('node:os'),assert=require('node:assert/strict');
const root=path.resolve(__dirname,'..'),release=path.join(root,'llm_backend/relay/releases/relay-1.5.0');
const {registry}=require(path.join(release,'provider_policies.cjs')),{create}=require(path.join(release,'scheduler.cjs'));
const base=JSON.parse(fs.readFileSync(path.join(root,'config/relay_policy.json'))),document=JSON.parse(fs.readFileSync(path.join(root,'config/relay_provider_policies_v3.json')));
const policies=registry(base,document);let now=1000000;
const directory=fs.mkdtempSync(path.join(os.tmpdir(),'relay-capacity20-'));
(async()=>{
 assert.equal(policies.policy('openrouter').startConcurrency,15);
 assert.equal(policies.policy('openrouter').maxConcurrency,20);
 assert.equal(policies.policy('zcode_cli').maxConcurrency,10);
 assert.equal(policies.policy('claude_cli').maxConcurrency,10);
 assert.equal(policies.args('openrouter','register',['job',process.pid,1])[2],1);
 assert.equal(policies.args('openrouter','register',['job',process.pid,99])[2],20);
 const bad=structuredClone(document);bad.providers.claude_cli.maxConcurrency=11;
 assert.throws(()=>registry(base,bad));
 const scheduler=create(directory,policies.policy('openrouter'),{clock:()=>now,alive:()=>true});
 await scheduler.register('job',process.pid,20);
 for(let i=0;i<30;i++)await scheduler.enqueue({id:String(i),jobId:'job',eligibleAt:0});
 const leases=[];
 for(let i=0;i<15;i++){const a=await scheduler.admit('job');assert.equal(a.status,'admitted');await scheduler.begin(a.lease.id,process.pid);leases.push(a.lease);now+=1000;}
 assert.equal((await scheduler.admit('job')).status,'waiting_capacity');
 for(let i=0;i<5;i++){
  now+=base.capacityWindowMs+1;await scheduler.register('job',process.pid,20);
  await scheduler.healthy(leases[i].id);
  assert.equal((await scheduler.snapshot()).current,16+i);
  const a=await scheduler.admit('job');assert.equal(a.status,'admitted');await scheduler.begin(a.lease.id,process.pid);leases.push(a.lease);now+=1000;
  assert.equal((await scheduler.admit('job')).status,'waiting_capacity');
 }
 const full=await scheduler.snapshot();assert.equal(full.current,20);assert.equal(full.maximum,20);assert.equal(full.leases.length,20);
 await scheduler.release(leases[0].id,{kind:'rate_limited',retryAfterMs:10000});
 assert.ok((await scheduler.snapshot()).current<20);
 console.log(JSON.stringify({status:'passed',checks:['start15','adaptive_growth_to20','hard_cap20','rate_reduction','seed1_preserved','other_backends_cap10']}));
})().catch(e=>{console.error(e);process.exitCode=1;});
