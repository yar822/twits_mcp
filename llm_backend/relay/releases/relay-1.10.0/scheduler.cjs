'use strict';
// Shared admission only: no prompts, JSON repair, network calls or workflow rules.
const fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto');
const VERSION='shared-task-scheduler-v1.0';
const RECOVERY_COOLDOWN_MS=300000;
const RECOVERY_LEASE_MS=30000;
const pause=ms=>new Promise(r=>setTimeout(r,ms));
function canonical(x){return JSON.stringify(x&&typeof x==='object'?(Array.isArray(x)?x.map(v=>JSON.parse(canonical(v))):Object.fromEntries(Object.keys(x).sort().map(k=>[k,JSON.parse(canonical(x[k]))]))):x);}
function policyId(p){return crypto.createHash('sha256').update(canonical(p)).digest('hex');}
function alive(pid){try{process.kill(pid,0);return true;}catch(e){return e.code==='EPERM';}}
function validate(p){
 if(!p||p.version!==VERSION||!Number.isInteger(p.startConcurrency)||!Number.isInteger(p.maxConcurrency)||p.startConcurrency<1||p.startConcurrency>p.maxConcurrency||p.maxConcurrency>20)throw Error('Invalid scheduler capacity policy');
 for(const k of ['normalIntervalMs','rateBackoffMs','capacityWindowMs','leaseTtlMs','jobTtlMs'])if(!Number.isFinite(p[k])||p[k]<1)throw Error('Invalid scheduler timing '+k);
}
function create(directory,policy,deps={}){
 validate(policy);if(!path.isAbsolute(directory))throw Error('Absolute canonical key directory required');
 const clock=deps.clock||Date.now,sleep=deps.sleep||pause,living=deps.alive||alive;
 const fingerprint=policyId(policy);
 const {DatabaseSync}=require('node:sqlite');
 const file=path.join(directory,'task_scheduler.sqlite3');
 fs.mkdirSync(directory,{recursive:true});
 async function transaction(fn){
  const db=new DatabaseSync(file);db.exec('PRAGMA busy_timeout=30000; PRAGMA journal_mode=WAL; PRAGMA synchronous=FULL; CREATE TABLE IF NOT EXISTS state(id INTEGER PRIMARY KEY CHECK(id=1),value TEXT NOT NULL); CREATE TABLE IF NOT EXISTS relay_receipts(id TEXT PRIMARY KEY,payload_hash TEXT NOT NULL,result TEXT NOT NULL,at INTEGER NOT NULL); CREATE INDEX IF NOT EXISTS relay_receipts_at ON relay_receipts(at)');
  try{
   db.exec('BEGIN IMMEDIATE');
   const row=db.prepare('SELECT value FROM state WHERE id=1').get();const state=row?JSON.parse(row.value):{};
   // Retain old protected stops and server deadlines during a coordinated cutover.
   const legacyFile=path.join(directory,'state.json');const legacy=fs.existsSync(legacyFile)?JSON.parse(fs.readFileSync(legacyFile,'utf8')):{};
   state.legacyFatal=legacy.fatal||null;
   state.blockedUntilMs=Math.max(Number(state.blockedUntilMs)||0,Number(legacy.blockedUntilMs)||0);
   const now=clock();let s=state.taskSchedulerV1;
   if(s&&s.policyId!==fingerprint)throw Error('Shared scheduler policy mismatch; coordinated migration required');
   if(!s)s=state.taskSchedulerV1={version:VERSION,policyId:fingerprint,policy,current:policy.startConcurrency,confirmed:null,freezeUntil:now+policy.capacityWindowMs,lastStart:null,lastJob:null,blockedUntil:0,lastRateIncident:null,saturatedSince:null,healthy:0,jobs:{},tasks:{},leases:{},events:[]};
   s.legacyLastStart=Number(legacy.lastStartMs)||0;
   for(const lease of Object.values(s.leases))if(lease.active&&lease.expiresAt<=now&&(lease.recovery||!living(lease.pid))){
    lease.active=false;lease.status='owner_lost';lease.finishedAt=now;
    const task=s.tasks[lease.taskId];task.status='uncertain';task.delivery='unknown';
    s.events.push({at:now,event:'owner_lost',taskId:task.id,delivery:'unknown'});
   }
   const prior=deps.requestId?db.prepare('SELECT *FROM relay_receipts WHERE id=?').get(deps.requestId):null;
   if(prior){
    if(prior.payload_hash!==deps.payloadHash)throw Error('RPC request ID reused for a different operation');
    db.exec('COMMIT');return JSON.parse(prior.result);
   }
   const result={...fn(s,state,now),...(deps.relay?{relay:deps.relay}:{})};
   if(result.lease&&deps.relay)result.lease.relay=deps.relay;
   if(deps.requestId)db.prepare('INSERT INTO relay_receipts VALUES(?,?,?,?)').run(deps.requestId,deps.payloadHash,JSON.stringify(result),now);
   // Ten minutes exceeds the client's bounded same-ID RPC retry window.
   db.prepare('DELETE FROM relay_receipts WHERE at<?').run(now-600000);
   db.prepare('INSERT INTO state(id,value)VALUES(1,?)ON CONFLICT(id)DO UPDATE SET value=excluded.value').run(JSON.stringify(state));
   db.exec('COMMIT');return result;
  }catch(e){try{db.exec('ROLLBACK');}catch{}throw e;}finally{db.close();}
 }
 const active=(s,job)=>Object.values(s.leases).filter(l=>l.active&&(!job||l.jobId===job));
 function stops(state){
  return [['fatal',state.fatal],['legacyFatal',state.legacyFatal]].filter(([source,f])=>
   f&&!(f.code==='transport_exhausted'&&f.status==null)&&
   !(source==='legacyFatal'&&canonical(f)===state.recoveredLegacy1310));
 }
 function protectedStop(state){return stops(state)[0]?.[1]||null;}
 function recoveryTarget(state){
  const entries=stops(state);
  if(entries.length!==1)return null;
  const [source,fatal]=entries[0];
  return fatal.status===429&&['1308','1310'].includes(String(fatal.code))?{source,fatal}:null;
 }
 function recoveryReady(s,state,now,jobId){
  return deps.recoveryEnabled&&!deps.draining&&recoveryTarget(state)&&!active(s).length&&
   now>=Math.max(s.recoveryRetryAt||0,s.blockedUntil,Number(state.blockedUntilMs)||0,
     Math.max(s.lastStart??0,s.legacyLastStart)+policy.normalIntervalMs)&&
   living(s.jobs[jobId]?.pid)&&Object.values(s.tasks).some(t=>
     t.status==='queued'&&t.jobId===jobId&&t.eligibleAt<=now);
 }
 function rate(s,state,now,l,retryAfter){
  const delay=Math.max(policy.rateBackoffMs,Number(retryAfter)||0);s.blockedUntil=Math.max(s.blockedUntil,now+delay);
  state.blockedUntilMs=Math.max(Number(state.blockedUntilMs)||0,s.blockedUntil);
  // Coalesce rejected requests that were admitted before the same incident.
  if(s.lastRateIncident==null||l.startedAt>s.lastRateIncident){s.current=Math.max(1,s.current-1);s.lastRateIncident=now;}
  s.freezeUntil=Math.max(s.freezeUntil,now+policy.capacityWindowMs);s.saturatedSince=null;s.healthy=0;
 }
 return {
  async register(jobId,pid,limit){return transaction((s,_state,now)=>{
   if(!jobId||!Number.isInteger(pid)||!Number.isInteger(limit)||limit<1||limit>policy.maxConcurrency)throw Error('Invalid scheduler job');
   s.jobs[jobId]={...(s.jobs[jobId]||{}),pid,limit,lastSeen:now};return {status:'registered'};
  });},
  async enqueue(task){return transaction((s,_state,now)=>{
   if(!s.jobs[task.jobId]||!task.id||!Number.isFinite(task.eligibleAt))throw Error('Invalid scheduler task');
   const old=s.tasks[task.id];
   if(old){if(old.jobId!==task.jobId||old.eligibleAt!==task.eligibleAt)throw Error('Task identity conflict');return old;}
   return s.tasks[task.id]={id:task.id,jobId:task.jobId,eligibleAt:task.eligibleAt,createdAt:now,status:'queued'};
  });},
  async admit(jobId){return transaction((s,state,now)=>{
   if(!s.jobs[jobId])throw Error('Unknown scheduler job');s.jobs[jobId].lastSeen=now;if(deps.draining)return {status:'waiting_service_drain'};
   const fatal=protectedStop(state);
   if(fatal){
    if(deps.recoveryEnabled&&active(s).some(l=>l.recovery))return {status:'waiting_recovery'};
    if(deps.recoveryEnabled&&recoveryTarget(state))return {
     status:'waiting_recovery',check:!!recoveryReady(s,state,now,jobId),
     retryAt:Math.max(s.recoveryRetryAt||0,s.blockedUntil,Number(state.blockedUntilMs)||0)};
    return {status:'protected_stop',fatal};
   }
   const due=Math.max(Number(state.blockedUntilMs)||0,s.blockedUntil,Math.max(s.lastStart==null?now-policy.normalIntervalMs:s.lastStart,s.legacyLastStart)+policy.normalIntervalMs);
   if(now<due)return {status:'waiting_pacing',eligibleAt:due};
   if(active(s).length>=s.current)return {status:'waiting_capacity'};
   const ready=Object.values(s.tasks).filter(t=>t.status==='queued'&&t.eligibleAt<=now&&s.jobs[t.jobId]&&living(s.jobs[t.jobId].pid)&&now-s.jobs[t.jobId].lastSeen<=policy.jobTtlMs&&active(s,t.jobId).length<s.jobs[t.jobId].limit).sort((a,b)=>a.createdAt-b.createdAt||a.id.localeCompare(b.id));
   const jobs=Object.keys(s.jobs),eligible=new Set(ready.map(t=>t.jobId));if(!eligible.size){s.saturatedSince=null;return {status:'no_eligible_task'};}
   const previous=jobs.indexOf(s.lastJob);let chosen;
   for(let offset=1;offset<=jobs.length;offset++){const candidate=jobs[(previous+offset)%jobs.length];if(eligible.has(candidate)){chosen=candidate;break;}}
   if(chosen!==jobId)return {status:'waiting_fair_share',nextJob:chosen};
   const task=ready.find(t=>t.jobId===jobId);const id=crypto.randomUUID();
   const lease=s.leases[id]={id,taskId:task.id,jobId,pid:s.jobs[jobId].pid,phase:'reserved',active:true,admittedAt:now,expiresAt:now+policy.leaseTtlMs};
   task.status='admitted';task.leaseId=id;s.lastStart=now;s.lastJob=jobId;
   // Legacy clients see the same start spacing; no flag/cooldown is erased.
   state.lastStartMs=now;return {status:'admitted',lease};
  });},
  async recoveryStart(jobId){return transaction((s,state,now)=>{
   if(!recoveryReady(s,state,now,jobId))return {status:'unchanged'};
   const id=crypto.randomUUID(),taskId='recovery:'+id,target=recoveryTarget(state);
   s.tasks[taskId]={id:taskId,status:'running',createdAt:now};
   s.leases[id]={id,taskId,pid:process.pid,phase:'reserved',recovery:target,
    active:true,startedAt:now,expiresAt:now+RECOVERY_LEASE_MS};
   s.lastStart=state.lastStartMs=now;
   s.recoveryRetryAt=now+RECOVERY_COOLDOWN_MS;
   s.events.push({event:'zai_recovery_started',at:now,id,target,relay:deps.relay});
   return {status:'started',id};
  });},
  async recoveryProbeBegin(id){return transaction((s,state,now)=>{
   const lease=s.leases[id];
   if(!deps.recoveryEnabled||deps.draining||deps.isDraining?.()||!lease?.active||!lease.recovery||
      lease.phase!=='reserved'||active(s).length!==1||
      canonical(recoveryTarget(state))!==canonical(lease.recovery))return {status:'unchanged'};
   lease.phase='recovery_probe';lease.startedAt=now;
   lease.expiresAt=now+RECOVERY_LEASE_MS;
   s.events.push({event:'zai_recovery_probe_started',at:now,id,relay:deps.relay});
   return {status:'started'};
  });},
  async recoveryFinish(id,result){return transaction((s,state,now)=>{
   const lease=s.leases[id];
   if(!deps.recoveryEnabled||!lease?.active||!lease.recovery)return {status:'unchanged'};
   const target=recoveryTarget(state);
   const cleared=result.success===true&&lease.phase==='recovery_probe'&&active(s).length===1&&
    target!==null&&canonical(target)===canonical(lease.recovery);
   if(cleared){
    if(target.source==='fatal')delete state.fatal;
    else state.recoveredLegacy1310=canonical(target.fatal);
   }
   if(!cleared)s.recoveryRetryAt=Math.max(s.recoveryRetryAt,now+(result.retryAfterMs||0));
   lease.active=false;lease.finishedAt=now;lease.phase='recovery_finished';
   s.tasks[lease.taskId].status='finished';
   s.events.push({event:'zai_recovery_finished',at:now,id,cleared,result,relay:deps.relay});
   return {status:cleared?'cleared':'retained'};
  });},
  async begin(leaseId,pid){return transaction((s,state,now)=>{
   const l=s.leases[leaseId];if(!l||!l.active||l.phase!=='reserved')return {status:'admission_denied',reason:'inactive_lease'};
   if(deps.draining){l.active=false;l.phase='cancelled_before_send';s.tasks[l.taskId].status='cancelled';return {status:'admission_denied',reason:'service_draining'};}
   const fatal=protectedStop(state);const due=Math.max(Number(state.blockedUntilMs)||0,s.blockedUntil);
   if(fatal||now<due){l.active=false;l.phase='cancelled_before_send';s.tasks[l.taskId].status='cancelled';return {status:'admission_denied',reason:fatal?'protected_stop':'server_cooldown',eligibleAt:due};}
   l.pid=pid;l.phase='connecting';l.startedAt=now;l.expiresAt=now+policy.leaseTtlMs;s.tasks[l.taskId].status='running';
   const started=active(s).filter(x=>x.phase!=='reserved').length;
   if(started>=s.current&&s.saturatedSince==null)s.saturatedSince=now;
   return {status:'started'};
  });},
  async heartbeat(id,phase){return transaction((s,_state,now)=>{const l=s.leases[id];if(!l||!l.active)return {status:'inactive'};l.expiresAt=now+policy.leaseTtlMs;if(phase)l.phase=phase;return {status:'alive'};});},
  async release(id,outcome={}){return transaction((s,state,now)=>{
   const l=s.leases[id];if(!l)return {status:'unknown_lease'};if(!l.active)return {status:'already_released'};
   l.active=false;l.finishedAt=now;l.phase=outcome.kind||'released';s.tasks[l.taskId].status='finished';s.tasks[l.taskId].outcome=outcome;
   if(outcome.kind==='rate_limited')rate(s,state,now,l,outcome.retryAfterMs);
   if(outcome.kind==='server_cooldown'){s.blockedUntil=Math.max(s.blockedUntil,now+Math.max(policy.rateBackoffMs,Number(outcome.retryAfterMs)||0));state.blockedUntilMs=Math.max(Number(state.blockedUntilMs)||0,s.blockedUntil);}
   if(outcome.kind==='protected_stop')state.fatal={atMs:now,status:outcome.httpStatus,code:outcome.code};
   // Connection failures are task-local: they never change key pacing/capacity.
   return {status:'released'};
  });},
  async healthy(id){return transaction((s,_state,now)=>{
   const l=s.leases[id];if(!l||l.nativeHealthy)return {status:'unchanged'};l.nativeHealthy=true;s.healthy++;
   if(s.saturatedSince!=null&&s.healthy&&now-s.saturatedSince>=policy.capacityWindowMs&&now>=s.freezeUntil){
    s.confirmed=s.current;
    if(Object.values(s.tasks).some(t=>t.status==='queued'&&t.eligibleAt<=now)&&s.current<policy.maxConcurrency)s.current++;
    s.freezeUntil=now+policy.capacityWindowMs;s.saturatedSince=null;s.healthy=0;
   }
   return {status:'recorded',current:s.current};
  });},
  async cancel(id){return transaction(s=>{const t=s.tasks[id];if(t?.status==='queued'){t.status='cancelled';return {status:'cancelled'};}return {status:'unchanged'};});},
  async task(id){return transaction(s=>{const task=s.tasks[id];return task?{task,lease:task.leaseId?s.leases[task.leaseId]:null}:{task:null};});},
  async snapshot(){return transaction((s,state,now)=>({at:now,current:s.current,maximum:policy.maxConcurrency,protectedStop:protectedStop(state),blockedUntil:Math.max(Number(state.blockedUntilMs)||0,s.blockedUntil),leases:active(s),tasks:Object.values(s.tasks).filter(t=>t.status==='queued'||t.status==='uncertain'),policyId:fingerprint}));}
 };
}
module.exports={VERSION,create,policyId,validate};
if(require.main===module){let input='';process.stdin.setEncoding('utf8');process.stdin.on('data',s=>input+=s);process.stdin.on('end',async()=>{try{const x=JSON.parse(input),c=create(x.directory,x.policy);if(!Object.hasOwn(c,x.operation))throw Error('Unknown scheduler operation');const result=await c[x.operation](...(x.args||[]));process.stdout.write(JSON.stringify(result));}catch(e){process.stdout.write(JSON.stringify({status:'scheduler_error',error:e.message}));process.exitCode=3;}});}
