'use strict';
const assert=require('node:assert/strict'),{PassThrough}=require('node:stream');
const fs=require('node:fs'),path=require('node:path'),os=require('node:os');
const {lifecycle}=require('../llm_backend/relay/releases/relay-1.3.0/mcp_lifecycle.cjs');
function fixture(leases,graceMs=100){
 let now=0,closed=0;const events=[],timers=[];
 const ctl=lifecycle({graceMs,inspect:()=>typeof leases==='function'?leases():leases,close:()=>closed++,audit:x=>events.push(x),clock:()=>now,schedule:(fn,delay)=>timers.push({fn,due:now+delay})});
 return {ctl,events,timers,closed:()=>closed,advance:async(ms)=>{now+=ms;const ready=timers.filter(x=>x.due<=now);for(const t of ready){timers.splice(timers.indexOf(t),1);await t.fn();}}};
}
(async()=>{
 const empty=fixture([]);empty.ctl.shutdown('normal');assert.ok(empty.ctl.isDraining());await empty.advance(0);
 assert.equal(empty.closed(),1);assert.equal(empty.events.at(-1).forced,false);empty.ctl.shutdown('again');assert.equal(empty.timers.length,0);
 let active=[{id:'inflight',delivery:'unknown_if_shutdown'}];
 const finish=fixture(()=>active);finish.ctl.shutdown('normal');await finish.advance(0);assert.equal(finish.closed(),0);
 active=[];await finish.advance(100);assert.equal(finish.closed(),1);assert.equal(finish.events.at(-1).forced,false);
 const timeout=fixture([{id:'unknown',pid:123}]);timeout.ctl.shutdown('normal');await timeout.advance(100);
 assert.equal(timeout.closed(),1);assert.equal(timeout.events.at(-1).forced,true);assert.equal(timeout.events.at(-1).uncertain_leases[0].id,'unknown');
 const broken=fixture(()=>{throw Error('storage unavailable');});broken.ctl.shutdown('normal');await broken.advance(100);assert.equal(broken.events.at(-1).inspection_error,'Error');
 const lost=fixture([]),pipe=new PassThrough();lost.ctl.bind(pipe);pipe.end();await new Promise(r=>setImmediate(r));await lost.advance(0);
 assert.equal(lost.events[0].reason,'mcp_parent_pipe_closed');assert.equal(lost.closed(),1);
 // Reserved, not-yet-sent leases must not begin after MCP shutdown starts.
 const {create}=require('../llm_backend/relay/releases/relay-1.3.0/scheduler.cjs');
 const policy=JSON.parse(fs.readFileSync(path.resolve(__dirname,'../config/relay_policy.json')));
 const root=fs.mkdtempSync(path.join(os.tmpdir(),'mcp-relay-drain-'));const s=create(root,policy);
 await s.register('job',process.pid,10);await s.enqueue({id:'task',jobId:'job',eligibleAt:0});const admission=await s.admit('job');
 const draining=create(root,policy,{draining:true});
 assert.equal((await draining.begin(admission.lease.id,process.pid)).reason,'service_draining');
 assert.equal((await draining.snapshot()).leases.length,0);
 assert.equal((await draining.admit('job')).status,'waiting_service_drain');
 console.log(JSON.stringify({status:'passed',checks:['graceful_exit','wait_for_active_calls','bounded_unknown_audit','storage_failure','parent_pipe_eof','idempotent_shutdown','reserved_begin_denied_on_drain']}));
})().catch(e=>{console.error(e);process.exitCode=1;});
