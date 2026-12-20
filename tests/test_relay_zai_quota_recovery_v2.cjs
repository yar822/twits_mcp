'use strict';
const assert=require('node:assert/strict');
const {test}=require('node:test');
const fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {DatabaseSync}=require('node:sqlite');
const {create}=require('../llm_backend/relay/releases/relay-1.10.0/scheduler.cjs');
const {probe,quotaStatus,recover}=require('../llm_backend/relay/releases/relay-1.10.0/zai_recovery.cjs');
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
 assert.equal((await scheduler.admit('a')).check,true);
 const claims=await Promise.all([scheduler.recoveryStart('a'),scheduler.recoveryStart('b')]);
 assert.equal(claims.filter(x=>x.status==='started').length,1);
 assert.deepEqual(await scheduler.admit('b'),{status:'waiting_recovery'});
 const {id}=claims.find(x=>x.status==='started');
 assert.equal((await scheduler.snapshot()).leases[0].phase,'reserved');
 assert.equal((await scheduler.recoveryProbeBegin(id)).status,'started');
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
 assert.equal((await scheduler.admit('a')).check,false);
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

function quotaReply(five=12000,weekly=13009){
 return {code:200,success:true,data:{limits:[
  {type:'CREDIT_LIMIT',unit:3,number:5,remaining:five},
  {type:'CREDIT_LIMIT',unit:6,number:1,remaining:weekly},
 ]}};
}

test('1308 quota renewal clears only after a successful live probe',async t=>{
 const {scheduler}=await fixture(t,429,'1308');
 const requests=[];
 const send=async(url,options)=>{
  requests.push(url);
  if(url.endsWith('/quota/limit')){
   assert.equal(options.headers.authorization,'fake-key');
   return Response.json(quotaReply());
  }
  assert.equal((await scheduler.snapshot()).leases[0].phase,'recovery_probe');
  return Response.json({type:'message',stop_reason:'end_turn',content:[{type:'text',text:'OK'}]});
 };
 await recover(scheduler,'a','fake-key',send);
 assert.equal(requests.length,2);
 assert.equal((await scheduler.snapshot()).protectedStop,null);
});

test('exhausted or malformed quota never triggers a model request',async t=>{
 const {scheduler}=await fixture(t,429,'1308');
 let calls=0;
 await recover(scheduler,'a','fake-key',async()=>{
  calls++;return Response.json(quotaReply(0));
 });
 assert.equal(calls,1);
 assert.equal((await scheduler.snapshot()).protectedStop.code,'1308');
 assert.equal(quotaStatus({code:200,success:true,data:{limits:[]}}).available,false);
 const missing=quotaReply();delete missing.data.limits[0].remaining;
 assert.equal(quotaStatus(missing).available,false);
});

test('exhausted windows delay retry until the last relevant reset',()=>{
 const document=quotaReply(0,0);
 document.data.limits[0].nextResetTime=1000000;
 document.data.limits[1].nextResetTime=2000000;
 assert.equal(quotaStatus(document,500000).retryAfterMs,1510000);
});

test('simultaneous jobs share one quota check and one probe',async t=>{
 const {scheduler}=await fixture(t,429,'1308');
 let calls=0;
 await Promise.all(['a','b'].map(job=>recover(scheduler,job,'fake-key',async url=>{
  calls++;
  if(url.endsWith('/quota/limit'))return Response.json(quotaReply());
  return Response.json({type:'message',stop_reason:'end_turn',content:[{type:'text',text:'OK'}]});
 })));
 assert.equal(calls,2);
});

test('quota availability plus a failed probe retains the exact stop',async t=>{
 const {scheduler}=await fixture(t,429,'1308');
 await recover(scheduler,'a','fake-key',async url=>{
  if(url.endsWith('/quota/limit'))return Response.json(quotaReply());
  return Response.json({error:{code:'1308'}},{status:429});
 });
 assert.equal((await scheduler.snapshot()).protectedStop.code,'1308');
});

test('a replaced stop prevents starting a probe after the quota check',async t=>{
 const {scheduler,dir}=await fixture(t,429,'1308');
 let calls=0;
 await recover(scheduler,'a','fake-key',async()=>{
  calls++;
  const db=new DatabaseSync(path.join(dir,'task_scheduler.sqlite3'));
  const state=JSON.parse(db.prepare('SELECT value FROM state WHERE id=1').get().value);
  state.fatal={status:401,code:'auth',atMs:1001002};
  db.prepare('UPDATE state SET value=? WHERE id=1').run(JSON.stringify(state));db.close();
  return Response.json(quotaReply());
 });
 assert.equal(calls,1);
 assert.equal((await scheduler.snapshot()).protectedStop.code,'auth');
});
