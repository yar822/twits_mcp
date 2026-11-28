'use strict';
const assert=require('node:assert/strict');
const {test}=require('node:test');
const fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {DatabaseSync}=require('node:sqlite');
const {create}=require('../llm_backend/relay/releases/relay-1.8.0/scheduler.cjs');
const {probe}=require('../llm_backend/relay/releases/relay-1.8.0/zai_recovery.cjs');
const policy=require('../config/relay_policy.json');

async function fixture(t,httpStatus=429,code='1310'){
 const dir=fs.mkdtempSync(path.join(os.tmpdir(),'relay-recovery-'));
 let now=1_000_000;
 const scheduler=create(dir,policy,{clock:()=>now,alive:()=>true,recoveryEnabled:true});
 t.after(()=>{
  for(const name of fs.readdirSync(dir))fs.unlinkSync(path.join(dir,name));
  fs.rmdirSync(dir);
 });
 await scheduler.register('old',123,1);
 await scheduler.enqueue({id:'previous',jobId:'old',eligibleAt:0});
 const prior=await scheduler.admit('old');
 await scheduler.begin(prior.lease.id,123);
 await scheduler.release(prior.lease.id,{kind:'protected_stop',httpStatus,code});
 now+=1000;
 for(const jobId of ['a','b']){
  await scheduler.register(jobId,123,1);
  await scheduler.enqueue({id:jobId,jobId,eligibleAt:0});
 }
 return {scheduler,dir,advance:ms=>{now+=ms;}};
}

test('one probe is admitted and a verified success resumes ordinary queued work',async t=>{
 const {scheduler,advance}=await fixture(t);
 assert.deepEqual(await scheduler.admit('a'),{status:'waiting_recovery',check:true});
 const claims=await Promise.all([scheduler.recoveryStart('a'),scheduler.recoveryStart('b')]);
 assert.equal(claims.filter(x=>x.status==='started').length,1);
 assert.deepEqual(await scheduler.admit('b'),{status:'waiting_recovery'});
 const {id}=claims.find(x=>x.status==='started');
 assert.equal((await scheduler.snapshot()).leases[0].phase,'recovery_probe');
 assert.equal((await scheduler.recoveryFinish(id,{success:true,status:200})).status,'cleared');
 advance(1000);
 assert.equal((await scheduler.admit('a')).status,'admitted');
 assert.equal((await scheduler.task('previous')).task.outcome.code,'1310');
});

test('failure retains the stop and enforces provider retry-after',async t=>{
 const {scheduler,advance}=await fixture(t);
 const claim=await scheduler.recoveryStart('a');
 await scheduler.recoveryFinish(claim.id,{success:false,status:429,retryAfterMs:500000});
 advance(499999);
 assert.equal((await scheduler.admit('a')).status,'protected_stop');
 advance(1);
 assert.equal((await scheduler.admit('a')).check,true);
});

test('a changed stop is retained even after a successful probe',async t=>{
 const {scheduler,dir}=await fixture(t);
 const claim=await scheduler.recoveryStart('a');
 const db=new DatabaseSync(path.join(dir,'task_scheduler.sqlite3'));
 const state=JSON.parse(db.prepare('SELECT value FROM state WHERE id=1').get().value);
 state.fatal={status:401,code:'authentication',atMs:1001001};
 db.prepare('UPDATE state SET value=? WHERE id=1').run(JSON.stringify(state));
 db.close();
 assert.equal((await scheduler.recoveryFinish(claim.id,{success:true,status:200})).status,'retained');
 assert.equal((await scheduler.admit('a')).fatal.status,401);
});

test('other stop codes never reach recovery',async t=>{
 const {scheduler}=await fixture(t,429,'1309');
 assert.equal((await scheduler.admit('a')).status,'protected_stop');
 assert.equal((await scheduler.recoveryStart('a')).status,'unchanged');
});

test('probe uses the Z.ai Messages endpoint and requires a completed response',async ()=>{
 const completed={type:'message',stop_reason:'end_turn',content:[{type:'text',text:'OK'}]};
 assert.equal((await probe('fake-key',async (url,options)=>{
  assert.equal(url,'https://api.z.ai/api/anthropic/v1/messages');
  assert.equal(options.headers.Authorization,'Bearer fake-key');
  assert.equal(JSON.parse(options.body).model,'GLM-5.3');
  return Response.json(completed);
 })).success,true);
 assert.equal((await probe('fake-key',async ()=>Response.json({...completed,stop_reason:'max_tokens'}))).success,false);
 assert.equal((await probe('fake-key',async ()=>{throw Error('transient');})).delivery,'unknown');
});
