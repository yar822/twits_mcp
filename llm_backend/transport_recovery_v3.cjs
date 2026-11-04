'use strict';
// Fast probes, state captured immediately before I/O, immutable older helpers.
const fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto');
const pause=ms=>new Promise(r=>setTimeout(r,ms));
const eligible=f=>!!f&&f.code==='transport_exhausted'&&f.status==null&&Number.isFinite(f.atMs);
const identity=f=>JSON.stringify(f?[f.atMs,f.status??null,f.code]:null);
async function probe(timeoutMs,modulePath){
 const started=Date.now();let agent;
 try{
  if(!modulePath)throw Error('Explicit HTTP stack required');
  agent=new(require(modulePath).Agent)({connect:{timeout:timeoutMs},headersTimeout:timeoutMs,bodyTimeout:timeoutMs});
  const response=await fetch('https://api.z.ai/api/anthropic/v1/messages',{
   method:'GET',dispatcher:agent,signal:AbortSignal.timeout(timeoutMs),headers:{'User-Agent':'transport-health-check/3'}});
  await response.body?.cancel();return {healthy:[401,405].includes(response.status),httpStatus:response.status,
   elapsedMs:Date.now()-started,credentialsSent:false,inference:false};
 }catch(e){return {healthy:false,errorCode:e.cause?.code||e.code||e.name,elapsedMs:Date.now()-started,credentialsSent:false,inference:false};}
 finally{if(agent)await agent.destroy();}
}
async function recover(spec,deps={}){
 if(!path.isAbsolute(spec.directory)||!Number.isInteger(spec.maxAttempts)||spec.maxAttempts<1||spec.maxAttempts>3||
    !Number.isFinite(spec.delayMs)||spec.delayMs<1||!Number.isFinite(spec.probeTimeoutMs)||spec.probeTimeoutMs<1||
    !Number.isFinite(spec.cycleWaitMs)||spec.cycleWaitMs<1||!Number.isFinite(spec.noProgressDeadlineMs)||
    !['startup','transport'].includes(spec.budgetKind))throw Error('Invalid bounded policy');
 const clock=deps.clock||Date.now,sleep=deps.sleep||pause,check=deps.probe||(()=>probe(spec.probeTimeoutMs,spec.undiciModule));
 const file=path.join(spec.directory,'state.json'),lock=path.join(spec.directory,'state.lock');fs.mkdirSync(spec.directory,{recursive:true});
 const owner=crypto.randomUUID(),events=[];let claimed=0;
 const event=e=>{const row={atUtc:new Date(clock()).toISOString(),version:'fast-transport-recovery-v3',...e};events.push(row);
  fs.appendFileSync(path.join(spec.directory,'transport_recovery_events.jsonl'),JSON.stringify(row)+'\n');};
 async function update(fn){
  const began=clock();while(true){try{fs.mkdirSync(lock);break;}catch(e){if(e.code!=='EEXIST'||clock()-began>30000)throw e;await sleep(25);}}
  try{const s=fs.existsSync(file)?JSON.parse(fs.readFileSync(file,'utf8')):{};const value=fn(s,clock());
   const temp=file+'.fast.'+process.pid+'.tmp';fs.writeFileSync(temp,JSON.stringify(s));fs.renameSync(temp,file);return value;
  }finally{fs.rmdirSync(lock);}
 }
 while(clock()<spec.noProgressDeadlineMs){
  if(spec.stopFile&&fs.existsSync(spec.stopFile))return {status:'stopped',events,attemptsClaimed:claimed};
  const action=await update((s,now)=>{
   if(s.fatal&&!eligible(s.fatal))return {status:'protected_stop',fatal:s.fatal};
   if(!s.fatal&&!spec.requireProbe)return {status:'not_stopped'};
   if(s.transportRecovery?.lease?.expiresMs>now)return {status:'wait',waitMs:Math.min(1000,s.transportRecovery.lease.expiresMs-now)};
   const budgets=s.transportRecoveryV2||(s.transportRecoveryV2={});let b=budgets[spec.budgetKind];
   if(!b||b.closed||(b.nextCycleAtMs&&now>=b.nextCycleAtMs))b=budgets[spec.budgetKind]={attempts:[],cycleStartedAtMs:now};
   if(b.attempts.length>=spec.maxAttempts||claimed>=spec.maxAttempts){
    b.nextCycleAtMs||=now+spec.cycleWaitMs;return {status:'cycle_exhausted',retryNotBeforeMs:b.nextCycleAtMs};
   }
   const due=Math.max(s.blockedUntilMs||0,b.lastProbeFinishedMs?b.lastProbeFinishedMs+spec.delayMs:now);
   if(due>now)return {status:'wait',waitMs:Math.min(1000,due-now)};
   if(now+spec.probeTimeoutMs>spec.noProgressDeadlineMs)return {status:'no_progress_timeout'};
   // Reserve only at the instant of dispatch, after every pacing/cooldown wait.
   const fatal=s.fatal?{...s.fatal}:null;const lastRateLimitMs=s.lastRateLimitMs??null;
   s.transportRecovery={...s.transportRecovery,lease:{owner,expiresMs:now+spec.probeTimeoutMs+30000,stopId:identity(fatal)}};
   b.attempts.push(now);claimed++;event({event:'probe_started',fatal,attemptInCycle:b.attempts.length});
   return {status:'probe',fatal,lastRateLimitMs};
  });
  if(action.status==='wait'){await sleep(action.waitMs);continue;}
  if(action.status!=='probe')return {...action,events,attemptsClaimed:claimed};
  const observation=await check();
  event({event:'connectivity_probe',...observation}); // Retain evidence even when CAS cannot apply it.
  const result=await update((s,now)=>{
   if(s.transportRecovery?.lease?.owner!==owner)return {status:'lease_changed'};
   delete s.transportRecovery.lease;const b=s.transportRecoveryV2[spec.budgetKind];b.lastProbeFinishedMs=now;
   if(s.fatal&&!eligible(s.fatal))return {status:'protected_stop',fatal:s.fatal};
   if(!s.fatal){b.closed=true;return {status:observation.healthy?'connectivity_verified':'not_stopped'};}
   if(identity(s.fatal)!==identity(action.fatal)||(s.lastRateLimitMs??null)!==action.lastRateLimitMs){
    event({event:'state_changed_during_probe',healthy:observation.healthy});return {status:'state_changed'};
   }
   if(!observation.healthy){if(b.attempts.length>=spec.maxAttempts)b.nextCycleAtMs=now+spec.cycleWaitMs;return {status:'probe_failed'};}
   s.fatal=null;s.transportFailures=0;b.closed=true;event({event:'transport_stop_reconciled',fatal:action.fatal});return {status:'recovered'};
  });
  if(['protected_stop','not_stopped','connectivity_verified','recovered','lease_changed'].includes(result.status))return {...result,events,attemptsClaimed:claimed};
 }
 return {status:'no_progress_timeout',events,attemptsClaimed:claimed};
}
module.exports={recover,probe,eligible};
if(require.main===module){let input='';process.stdin.setEncoding('utf8');process.stdin.on('data',s=>input+=s);
 process.stdin.on('end',()=>recover(JSON.parse(input)).then(r=>process.stdout.write(JSON.stringify(r))).catch(e=>{process.stdout.write(JSON.stringify({status:'recovery_error',errorType:e.name}));process.exitCode=1;}));}
