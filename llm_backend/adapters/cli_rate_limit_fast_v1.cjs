'use strict';
// One controller shared by every finite CLI process. No credentials/network.
const fs = require('node:fs');
const path = require('node:path');
const defaults = Object.freeze({normalMs:10000, slowMs:30000, firstPauseMs:10000,
  repeatedPauseMs:30000, recoveryMs:300000, recoverySuccesses:10, maxWaitMs:600000,
  transportPauseMs:30000, maxTransportFailures:3});
const transientCodes=new Set(['UND_ERR_CONNECT_TIMEOUT','UND_ERR_HEADERS_TIMEOUT',
  'UND_ERR_BODY_TIMEOUT','UND_ERR_SOCKET','ECONNRESET','ETIMEDOUT','EAI_AGAIN','ENOTFOUND','ECONNREFUSED']);
function transportCode(error) {return error?.cause?.code||error?.code||null;}
function isTransientTransport(error) {return transientCodes.has(transportCode(error));}
function onTransportFailure(state,now,code,policy=defaults) {
  const failures=(state.transportFailures||0)+1;
  return {...onRateLimit(state,now,policy.transportPauseMs,policy),transportFailures:failures,
    fatal:state.fatal||(failures>=policy.maxTransportFailures?{atMs:now,status:null,code:'transport_exhausted'}:null)};
}
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
function initial() { return {lastStartMs:null, blockedUntilMs:0, lastRateLimitMs:null,
  degraded:false, cleanSuccesses:0, fatal:null}; }
function onRateLimit(state, now, retryAfterMs, policy=defaults) {
  const pause = state.degraded ? policy.repeatedPauseMs : policy.firstPauseMs;
  return {...state, degraded:true, cleanSuccesses:0, lastRateLimitMs:now,
    blockedUntilMs:Math.max(state.blockedUntilMs, now + pause, now + retryAfterMs)};
}
function onSuccess(state, startedMs, now, policy=defaults) {
  if (!state.degraded || startedMs < state.lastRateLimitMs) return state;
  return maybeRecover({...state, cleanSuccesses:state.cleanSuccesses+1},now,policy);
}
function maybeRecover(state, now, policy=defaults) {
  if (state.degraded && now >= state.blockedUntilMs &&
      now-state.lastRateLimitMs >= policy.recoveryMs && state.cleanSuccesses >= policy.recoverySuccesses)
    return {...state,degraded:false,cleanSuccesses:0};
  return state;
}
function retryAfter(value,now) {
  if (!value) return 0;
  const seconds=Number(value);
  if (Number.isFinite(seconds) && seconds >= 0) return seconds*1000;
  const date=Date.parse(value);
  return Number.isFinite(date) ? Math.max(0,date-now) : 0;
}
function createController(directory,policy=defaults,audit=()=>{},options={}) {
  let localTransportFailures=0,localBlockedUntilMs=0;
  policy={...defaults,...policy};
  if (!path.isAbsolute(directory)) throw new Error('Rate controller needs an absolute directory');
  for (const value of Object.values(policy)) if (!Number.isFinite(value)||value<1)
    throw new Error('Rate policy values must be positive');
  fs.mkdirSync(directory,{recursive:true});
  const lock=path.join(directory,'state.lock'), file=path.join(directory,'state.json');
  async function update(fn) {
    const begin=Date.now();
    while (true) {
      try {fs.mkdirSync(lock);break;}
      catch(e) {
        if(e.code!=='EEXIST') throw e;
        if(Date.now()-begin>30000) throw new Error('Rate controller lock timed out; no inference sent');
        await sleep(25);
      }
    }
    try {
      const state=fs.existsSync(file)?JSON.parse(fs.readFileSync(file,'utf8')):initial();
      const result=fn(state,Date.now());
      const tmp=file+'.'+process.pid+'.tmp';
      fs.writeFileSync(tmp,JSON.stringify(result.state));fs.renameSync(tmp,file);
      return result.value;
    } finally {fs.rmdirSync(lock);}
  }
  return {
    async acquire() {
      const begin=Date.now();
      while (true) {
        const slot=await update((old,now)=>{
          const state=maybeRecover(old,now,policy);
          if(state.fatal && !(options.transportFailuresLocal && state.fatal.code==='transport_exhausted' && state.fatal.status==null)) return {state,value:{fatal:true}};
          const interval=state.degraded?policy.slowMs:policy.normalMs;
          const due=Math.max(state.blockedUntilMs,localBlockedUntilMs,state.lastStartMs===null?now:state.lastStartMs+interval);
          if(now<due) return {state,value:{wait:due-now}};
          return {state:{...state,lastStartMs:now},value:{startedMs:now,intervalMs:interval}};
        });
        if(slot.fatal)throw new Error('Selected backend stopped; no further request sent');
        if(!slot.wait) {audit({event:'rate_slot',...slot,waitedMs:Date.now()-begin});return slot;}
        if(Date.now()-begin>policy.maxWaitMs)throw new Error('Rate controller wait timed out; no inference sent');
        // Never reserve future slots. Every waiter rechecks changes after429.
        await sleep(Math.min(slot.wait,100));
      }
    },
    async limited(delayMs=0) {
      await update((s,now)=>({state:onRateLimit(s,now,delayMs,policy)}));
      audit({event:'rate_limited',retryAfterMs:delayMs,slowIntervalMs:policy.slowMs});
    },
    async success(slot) {
      await update((s,now)=>({state:{...onSuccess(s,slot.startedMs,now,policy),transportFailures:0}}));
    },
    async transport(code) {
      if(options.transportFailuresLocal){
        localTransportFailures++;
        const delay=options.retryDelaysMs?.[localTransportFailures-1]??policy.transportPauseMs;
        localBlockedUntilMs=Date.now()+delay;
        const fatal=localTransportFailures>=policy.maxTransportFailures;
        audit({event:'request_transport_failure',code,pauseMs:delay,fatal,
          failureScope:'request',sharedStopUnchanged:true});
        return fatal;
      }
      const fatal=await update((s,now)=>{const state=onTransportFailure(s,now,code,policy);
        return {state,value:!!state.fatal};});
      audit({event:'transport_cooldown',code,pauseMs:policy.transportPauseMs,fatal});
      return fatal;
    },
    async fatal(status,code) {
      await update((s,now)=>({state:{...s,fatal:{atMs:now,status,code}}}));
      audit({event:'backend_stopped',status,code});
    }
  };
}
module.exports={defaults,initial,onRateLimit,onSuccess,maybeRecover,retryAfter,createController,
  transportCode,isTransientTransport,onTransportFailure};
