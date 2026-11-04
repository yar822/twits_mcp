'use strict';
const fs=require('node:fs'),os=require('node:os'),path=require('node:path'),assert=require('node:assert/strict'),{spawn}=require('node:child_process');
const dir=fs.mkdtempSync(path.join(os.tmpdir(),'scheduler-multiprocess-'));
const modulePath=path.resolve(__dirname,'../llm_backend/task_scheduler_v1.cjs');
const worker=String.raw`
const fs=require('node:fs'),path=require('node:path'),{create}=require(process.argv[1]);
const dir=process.argv[2],job=process.argv[3],sleep=ms=>new Promise(r=>setTimeout(r,ms));
const p={version:'shared-task-scheduler-v1.0',startConcurrency:2,maxConcurrency:2,normalIntervalMs:1,rateBackoffMs:10,capacityWindowMs:10000,leaseTtlMs:1000,jobTtlMs:1000};
(async()=>{
 const c=create(dir,p);await c.register(job,process.pid,1);
 for(let i=0;i<3;i++)await c.enqueue({id:job+i,jobId:job,eligibleAt:0});
 fs.writeFileSync(path.join(dir,'ready-'+job),'');while(!fs.existsSync(path.join(dir,'start')))await sleep(5);
 let done=0,peak=0;
 while(done<3){await c.register(job,process.pid,1);const x=await c.admit(job);if(x.status!=='admitted'){await sleep(5);continue;}
  await c.begin(x.lease.id,process.pid);peak=Math.max(peak,(await c.snapshot()).leases.length);await sleep(30);
  await c.release(x.lease.id,{kind:'http_complete'});await c.healthy(x.lease.id);done++;
 }console.log(JSON.stringify({job,done,peak}));
})().catch(e=>{console.error(e);process.exitCode=1});`;
(async()=>{
 const children=['judgeA','judgeB','constructor'].map(job=>{const c=spawn(process.execPath,['-e',worker,modulePath,dir,job]);let out='',err='';c.stdout.on('data',x=>out+=x);c.stderr.on('data',x=>err+=x);return {c,done:new Promise((resolve,reject)=>c.on('exit',code=>code?reject(Error(err)):resolve(JSON.parse(out))))};});
 const began=Date.now();while(fs.readdirSync(dir).filter(n=>n.startsWith('ready-')).length<3){if(Date.now()-began>10000)throw Error('Worker registration timeout');await new Promise(r=>setTimeout(r,10));}
 fs.writeFileSync(path.join(dir,'start'),'');const results=await Promise.all(children.map(c=>c.done));
 assert(results.every(r=>r.done===3&&r.peak<=2));assert(results.some(r=>r.peak===2));
 console.log('Three OS processes shared two API leases fairly; all nine tasks completed');
})().catch(e=>{console.error(e);process.exitCode=1});
