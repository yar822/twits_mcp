'use strict';
// Credential-free, key-wide serialized reconciliation of transport-only stops.
const fs=require('node:fs'),path=require('node:path'),https=require('node:https'),crypto=require('node:crypto');
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
const eligible=f=>!!f&&f.code==='transport_exhausted'&&f.status==null&&Number.isFinite(f.atMs);
const identity=f=>f?JSON.stringify([f.atMs,f.status??null,f.code]):'no-stop';

function probe(timeoutMs) {
  return new Promise(resolve=>{
    const started=Date.now();let finished=false,timer;
    const done=value=>{if(!finished){finished=true;clearTimeout(timer);resolve({...value,elapsedMs:Date.now()-started,credentialsSent:false,inference:false});}};
    const request=https.request('https://api.z.ai/api/anthropic/v1/messages',
      {method:'GET',agent:false,headers:{'User-Agent':'transport-health-check/1'}},response=>{
        response.resume();done({httpStatus:response.statusCode,healthy:[401,405].includes(response.statusCode)});
      });
    request.setTimeout(timeoutMs,()=>request.destroy(Object.assign(new Error('Probe timeout'),{code:'ETIMEDOUT'})));
    timer=setTimeout(()=>request.destroy(Object.assign(new Error('Probe timeout'),{code:'ETIMEDOUT'})),timeoutMs);
    request.on('error',error=>done({healthy:false,errorCode:error.code||'NETWORK_ERROR'}));
    request.end();
  });
}

async function recover(spec,deps={}) {
  const clock=deps.clock||Date.now,pause=deps.sleep||sleep,check=deps.probe||probe;
  if(!path.isAbsolute(spec.directory)||!Number.isInteger(spec.maxAttempts)||spec.maxAttempts<1||spec.maxAttempts>3||
     !Number.isFinite(spec.delayMs)||spec.delayMs<1||!Number.isFinite(spec.probeTimeoutMs)||spec.probeTimeoutMs<1)
    throw new Error('Invalid bounded transport recovery policy');
  const directory=spec.directory,file=path.join(directory,'state.json'),lock=path.join(directory,'state.lock');
  fs.mkdirSync(directory,{recursive:true});let claimed=0;
  const owner=crypto.randomUUID(),events=[];
  const event=value=>{
    const e={atUtc:new Date(clock()).toISOString(),...value};events.push(e);
    fs.appendFileSync(path.join(directory,'transport_recovery_events.jsonl'),JSON.stringify(e)+'\n');
  };
  async function update(fn) {
    const began=clock();
    while(true){
      try{fs.mkdirSync(lock);break;}catch(e){
        if(e.code!=='EEXIST')throw e;
        if(clock()-began>30000)throw new Error('Shared recovery lock timed out');
        await pause(25);
      }
    }
    try{
      const s=fs.existsSync(file)?JSON.parse(fs.readFileSync(file,'utf8')):{};
      const value=fn(s,clock());const temp=file+'.recovery.'+process.pid+'.tmp';
      fs.writeFileSync(temp,JSON.stringify(s));fs.renameSync(temp,file);return value;
    }finally{fs.rmdirSync(lock);}
  }
  if(!['startup','transport'].includes(spec.budgetKind)||!Number.isFinite(spec.cycleWaitMs)||spec.cycleWaitMs<1||!Number.isFinite(spec.noProgressDeadlineMs))throw new Error('Invalid cycle policy');
  const deadline=Math.min(spec.noProgressDeadlineMs,clock()+Math.max(120000,7*spec.delayMs+spec.maxAttempts*spec.probeTimeoutMs+120000));
  while(clock()<deadline){
    if(spec.stopFile&&fs.existsSync(spec.stopFile))return {status:'stopped',attemptsClaimed:claimed,events};
    const action=await update((s,now)=>{
      if(s.fatal&&!eligible(s.fatal))return {status:'protected_stop',fatal:s.fatal};
      if(!s.fatal&&!spec.requireProbe)return {status:'not_stopped'};
      const r=s.transportRecovery||{};
      if(r.lease&&r.lease.expiresMs>now)return {status:'wait',waitMs:Math.min(1000,r.lease.expiresMs-now)};
      const budgets=s.transportRecoveryV2||(s.transportRecoveryV2={});
      let bucket=budgets[spec.budgetKind];
      if(!bucket||bucket.closed||(bucket.nextCycleAtMs&&now>=bucket.nextCycleAtMs))bucket=budgets[spec.budgetKind]={attempts:[],cycleStartedAtMs:now};
      const recent=bucket.attempts;
      if(recent.length>=spec.maxAttempts||claimed>=spec.maxAttempts){
        const next=bucket.nextCycleAtMs||(bucket.nextCycleAtMs=now+spec.cycleWaitMs);
        return {status:'cycle_exhausted',retryNotBeforeMs:next};
      }
      const due=Math.max(Number(s.blockedUntilMs)||0,now+spec.delayMs*2**recent.length);
      if(due+spec.probeTimeoutMs>deadline)return {status:'cooldown_exceeds_recovery_budget',retryNotBeforeMs:due};
      const fatal=s.fatal?{...s.fatal}:null;
      const lease={owner,expiresMs:due+spec.probeTimeoutMs+30000,stopId:identity(fatal)};
      bucket.attempts.push(now);s.transportRecovery={...r,lease};claimed++;
      event({event:'recovery_reserved',stop:fatal,probeAfterMs:due,attemptInWindow:recent.length});
      return {status:'probe',due,fatal,lastRateLimitMs:s.lastRateLimitMs??null,lease};
    });
    if(action.status==='wait'){await pause(action.waitMs);continue;}
    if(action.status!=='probe')return {...action,attemptsClaimed:claimed,events};
    while(action.due>clock()){
      if(spec.stopFile&&fs.existsSync(spec.stopFile)){
        await update(s=>{if(s.transportRecovery?.lease?.owner===owner)delete s.transportRecovery.lease;});
        return {status:'stopped',attemptsClaimed:claimed,events};
      }
      await pause(Math.min(1000,action.due-clock()));
    }
    const observation=await check(spec.probeTimeoutMs);
    const result=await update((s,now)=>{
      if(!s.transportRecovery?.lease||s.transportRecovery.lease.owner!==owner)
        return {status:'lease_changed'};
      delete s.transportRecovery.lease;
      if(spec.stopFile&&fs.existsSync(spec.stopFile))return {status:'stopped'};
      if(s.fatal&&!eligible(s.fatal)){
        event({event:'protected_stop_during_probe',stop:s.fatal});return {status:'protected_stop',fatal:s.fatal};
      }
      if(identity(s.fatal??null)!==identity(action.fatal)||
         (s.lastRateLimitMs??null)!==action.lastRateLimitMs){
        event({event:'stop_changed_during_probe'});return {status:'stop_changed'};
      }
      event({event:'connectivity_probe',...observation});
      const bucket=s.transportRecoveryV2[spec.budgetKind];
      if(!observation.healthy){if(bucket.attempts.length>=spec.maxAttempts)bucket.nextCycleAtMs=now+spec.cycleWaitMs;return {status:'probe_failed'};}
      bucket.closed=true;
      if(action.fatal){s.fatal=null;s.transportFailures=0;}
      // Cooldowns, degraded mode, pacing, timestamps and success counters stay intact.
      event({event:action.fatal?'transport_stop_reconciled':'connectivity_verified',stop:action.fatal});
      return {status:action.fatal?'recovered':'connectivity_verified'};
    });
    if(['recovered','connectivity_verified','protected_stop','lease_changed','stopped'].includes(result.status))
      return {...result,attemptsClaimed:claimed,events};
    // A changed stop needs a fresh reservation/probe; it must never be cleared on old evidence.
  }
  return {status:clock()>=spec.noProgressDeadlineMs?'no_progress_timeout':'recovery_deadline',attemptsClaimed:claimed,events};
}

module.exports={recover,probe,eligible};
if(require.main===module){
  let input='';process.stdin.setEncoding('utf8');process.stdin.on('data',s=>input+=s);
  process.stdin.on('end',()=>recover(JSON.parse(input)).then(r=>process.stdout.write(JSON.stringify(r)))
    .catch(e=>{process.stdout.write(JSON.stringify({status:'recovery_error',errorType:e.name}));process.exitCode=1;}));
}
