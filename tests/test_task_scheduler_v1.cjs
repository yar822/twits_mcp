'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {create}=require('../llm_backend/task_scheduler_v1.cjs');
const policy={version:'shared-task-scheduler-v1.0',startConcurrency:2,maxConcurrency:3,normalIntervalMs:1,rateBackoffMs:10,capacityWindowMs:100,leaseTtlMs:50,jobTtlMs:1000};
async function main(){
 const dir=fs.mkdtempSync(path.join(os.tmpdir(),'scheduler-test-'));let now=1000;
 const s=create(dir,policy,{clock:()=>now,alive:pid=>pid!==999});
 for(const job of ['judgeA','judgeB','constructor'])await s.register(job,process.pid,job==='constructor'?1:3);
 await s.enqueue({id:'a1',jobId:'judgeA',eligibleAt:1000});await s.enqueue({id:'a2',jobId:'judgeA',eligibleAt:1000});
 await s.enqueue({id:'b1',jobId:'judgeB',eligibleAt:1000});await s.enqueue({id:'c1',jobId:'constructor',eligibleAt:1000});
 const a=await s.admit('judgeA');assert.equal(a.status,'admitted');await s.begin(a.lease.id,process.pid);now++;
 assert.equal((await s.admit('judgeA')).status,'waiting_fair_share');const b=await s.admit('judgeB');await s.begin(b.lease.id,process.pid);now++;
 assert.equal((await s.admit('constructor')).status,'waiting_capacity');
 await s.release(a.lease.id,{kind:'not_sent'});const c=await s.admit('constructor');assert.equal(c.status,'admitted');await s.begin(c.lease.id,process.pid);
 assert.equal((await s.snapshot()).leases.length,2);
 await s.release(b.lease.id,{kind:'http_complete'});await s.release(c.lease.id,{kind:'http_complete'});now++;
 // A delayed retry consumes no lease and cannot starve eligible work.
 await s.enqueue({id:'retry',jobId:'judgeB',eligibleAt:now+5000});const next=await s.admit('judgeA');assert.equal(next.status,'admitted');
 await s.begin(next.lease.id,process.pid);await s.release(next.lease.id,{kind:'rate_limited',retryAfterMs:20});
 const rate=await s.snapshot();assert.equal(rate.current,1);assert(rate.blockedUntil>=now+20);
 now+=10;assert.equal((await s.admit('judgeA')).status,'waiting_pacing');now+=100;
 // Auth blocks every job and cannot be cleared by transport success.
 await s.enqueue({id:'auth',jobId:'constructor',eligibleAt:0});const auth=await s.admit('constructor');assert.equal(auth.status,'admitted');await s.begin(auth.lease.id,process.pid);
 await s.release(auth.lease.id,{kind:'protected_stop',httpStatus:401,code:'auth'});
 assert.equal((await s.admit('judgeA')).status,'protected_stop');
 await assert.rejects(create(dir,{...policy,startConcurrency:1}).snapshot(),/policy mismatch/);
 // Lost ownership marks unknown delivery, never automatically queues a replay.
 const other=fs.mkdtempSync(path.join(os.tmpdir(),'scheduler-owner-'));
 const lost=create(other,policy,{clock:()=>now,alive:pid=>pid!==999});await lost.register('lost',process.pid,2);await lost.enqueue({id:'lost1',jobId:'lost',eligibleAt:0});
 const l=await lost.admit('lost');await lost.begin(l.lease.id,999);now+=51;
 const snap=await lost.snapshot();assert.equal(snap.leases.length,0);assert.equal(snap.tasks[0].status,'uncertain');assert.equal((await lost.admit('lost')).status,'no_eligible_task');
 console.log('fairness, aggregate capacity, deferred tasks, rate/auth protection, version conflict and uncertain ownership passed');
}
main().catch(e=>{console.error(e);process.exitCode=1;});
