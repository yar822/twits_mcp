'use strict';
// Finite SQLite scheduling tests; no listening socket or model process.
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),os=require('node:os');
const root=fs.mkdtempSync(path.join(os.tmpdir(),'relay-accounts-'));
const release=path.resolve(__dirname,'../llm_backend/relay/releases/relay-1.1.0');
const {gates}=require(path.join(release,'gates.cjs')),{create}=require(path.join(release,'scheduler.cjs'));
const policy=JSON.parse(fs.readFileSync(path.resolve(__dirname,'../config/relay_policy.json')));
let now=1000000;const deps={clock:()=>now,alive:()=>true,relay:{release:'relay-1.1.0',instance:'finite-test'}};
(async()=>{
 const registry=gates(root);
 const z=path.join(root,'llm_backend/runtime/zcode_cli/credentials','a'.repeat(64));
 const c=path.join(root,'llm_backend/runtime/claude_cli/accounts','b'.repeat(64));
 fs.mkdirSync(z,{recursive:true});fs.mkdirSync(c,{recursive:true});
 assert.equal(registry.directory(c),fs.realpathSync(c));assert.equal(registry.all().length,2);
 assert.throws(()=>registry.directory(root),/Noncanonical/);
 const claude=create(c,policy,deps),zcode=create(z,policy,deps);
 await claude.register('judge',process.pid,10);await claude.register('construction',process.pid,10);
 for(let i=0;i<12;i++)await claude.enqueue({id:'j'+i,jobId:i%2?'construction':'judge',eligibleAt:0});
 const leases=[];
 for(let i=0;i<8;i++){
   const result=await claude.admit(i%2?'construction':'judge');assert.equal(result.status,'admitted');leases.push(result.lease);now+=1000;
 }
 assert.equal((await claude.snapshot()).leases.length,8);
 assert.equal((await claude.admit('judge')).status,'waiting_capacity');
 assert.equal((await zcode.snapshot()).current,8);
 await claude.begin(leases[0].id,process.pid);
 await claude.release(leases[0].id,{kind:'rate_limited',retryAfterMs:30000});
 assert.equal((await claude.snapshot()).current,7);
 assert.equal((await zcode.snapshot()).current,8);
 assert.ok((await claude.snapshot()).blockedUntil>now);
 await claude.release(leases[1].id,{kind:'protected_stop',httpStatus:429,code:'quota'});
 assert.ok((await claude.snapshot()).protectedStop);
 assert.equal((await zcode.snapshot()).protectedStop,null);
 assert.equal((await claude.release(leases[0].id,{kind:'rate_limited'})).status,'already_released');
 console.log(JSON.stringify({status:'passed',checks:['canonical_accounts','one_budget_across_claude_jobs','initial8_cap10','rate_adaptation','backend_isolation','quota_stop','idempotent_release']}));
})().catch(e=>{console.error(e);process.exitCode=1;});
