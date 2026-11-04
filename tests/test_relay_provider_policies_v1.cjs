'use strict';
// Finite SQLite tests; no service/listening socket or model call.
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),os=require('node:os');
const release=path.resolve(__dirname,'../llm_backend/relay/releases/relay-1.2.0');
const {registry}=require(path.join(release,'provider_policies.cjs'));
const {create}=require(path.join(release,'scheduler.cjs'));
const base=JSON.parse(fs.readFileSync(path.resolve(__dirname,'../config/relay_policy.json')));
const profile=JSON.parse(fs.readFileSync(path.resolve(__dirname,'../config/relay_provider_policies.json')));
const r=registry(base,profile);
assert.deepEqual(r.policy('zcode_cli'),base);
assert.deepEqual(r.policy('claude_cli'),base);
assert.throws(()=>r.policy('unknown'),/Unknown/);
for(const values of [{startConcurrency:0},{maxConcurrency:11},{normalIntervalMs:-1},{unexpected:1}]){
 const bad=structuredClone(profile);Object.assign(bad.providers.claude_cli,values);
 assert.throws(()=>registry(base,bad),/Invalid/);
}
const specific=structuredClone(profile);specific.providers.claude_cli={startConcurrency:2,maxConcurrency:3,normalIntervalMs:2000};
const tuned=registry(base,specific);
assert.equal(tuned.policy('zcode_cli').maxConcurrency,10);
assert.equal(tuned.args('claude_cli','register',['job',process.pid,10])[2],3);
assert.equal(tuned.args('claude_cli','register',['job',process.pid,1])[2],1);
let now=1000000;const deps={clock:()=>now,alive:()=>true};
const root=fs.mkdtempSync(path.join(os.tmpdir(),'relay-provider-policy-'));
(async()=>{
 const old=create(path.join(root,'existing'),base,deps);
 await old.register('oldjob',process.pid,10);
 await old.enqueue({id:'oldtask',jobId:'oldjob',eligibleAt:0});
 const admission=await old.admit('oldjob');await old.begin(admission.lease.id,process.pid);
 await old.release(admission.lease.id,{kind:'rate_limited',retryAfterMs:25000});
 const before=await old.snapshot();assert.equal(before.current,7);
 const resumed=create(path.join(root,'existing'),r.policy('zcode_cli'),deps);
 const after=await resumed.snapshot();assert.equal(after.current,7);assert.equal(after.blockedUntil,before.blockedUntil);assert.equal(after.policyId,before.policyId);
 const cli=create(path.join(root,'claude'),tuned.policy('claude_cli'),deps);
 await cli.register(...tuned.args('claude_cli','register',['claude',process.pid,10]));
 for(let i=0;i<3;i++)await cli.enqueue({id:'c'+i,jobId:'claude',eligibleAt:0});
 assert.equal((await cli.admit('claude')).status,'admitted');
 now+=1000;assert.equal((await cli.admit('claude')).status,'waiting_pacing');
 now+=1000;assert.equal((await cli.admit('claude')).status,'admitted');
 now+=2000;assert.equal((await cli.admit('claude')).status,'waiting_capacity');
 console.log(JSON.stringify({status:'passed',checks:['exact_three_fields','strict_validation','provider_isolation','demand_clamping','seed_demand','spacing','starting_capacity','learned_capacity_and_cooldown_preserved']}));
})().catch(e=>{console.error(e);process.exitCode=1;});
