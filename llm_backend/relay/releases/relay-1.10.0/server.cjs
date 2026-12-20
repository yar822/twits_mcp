'use strict';
const fs=require('node:fs'),path=require('node:path'),http=require('node:http'),crypto=require('node:crypto');
const {DatabaseSync}=require('node:sqlite');
const {create}=require('./scheduler.cjs');
const {configuredKey,recover}=require('./zai_recovery.cjs');
const CONTRACT='relay-rpc-v1',RELEASE='relay-1.10.0';
const configFile=path.resolve(process.argv[2]),root=path.resolve(path.dirname(configFile),'..');
const config=JSON.parse(fs.readFileSync(configFile,'utf8'));
if(config.active_release!==RELEASE)throw Error('Inactive Relay release');
const manifestFile=path.resolve(root,config.release_manifest);
const hash=file=>crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex');
if(hash(manifestFile)!==config.manifest_sha256)throw Error('Relay release manifest mismatch');
for(const [name,expected]of Object.entries(JSON.parse(fs.readFileSync(manifestFile)).files))if(hash(path.resolve(path.dirname(manifestFile),name))!==expected)throw Error('Relay release file mismatch: '+name);
const policy=JSON.parse(fs.readFileSync(path.resolve(root,config.policy),'utf8'));
if(!config.provider_policies)throw Error('Explicit provider policy file required');
const providerDocument=JSON.parse(fs.readFileSync(path.resolve(root,config.provider_policies),'utf8'));
const providerRegistry=require('./provider_policies.cjs').registry(policy,providerDocument);
function option(name){const index=process.argv.indexOf(name);return index<0?null:process.argv[index+1];}
const parentPid=Number(option('--mcp-parent-pid')),parentInstance=option('--mcp-parent-instance');
const shutdownGraceMs=Number(option('--shutdown-grace-ms'));
if(!Number.isSafeInteger(parentPid)||parentPid<=0||parentPid!==process.ppid||
   !/^[-a-f0-9]{36}$/.test(parentInstance||'')||!Number.isSafeInteger(shutdownGraceMs)||shutdownGraceMs<1||shutdownGraceMs>3600000)
 throw Error('Relay must be started as an MCP-owned child with a parent lifeline');
const runtime=path.resolve(root,config.runtime);fs.mkdirSync(runtime,{recursive:true});
const ownership=new DatabaseSync(path.join(runtime,'service.sqlite3'));ownership.exec('PRAGMA busy_timeout=30000; CREATE TABLE IF NOT EXISTS owner(id INTEGER PRIMARY KEY CHECK(id=1),pid INTEGER,nonce TEXT)');
const alive=pid=>{try{process.kill(pid,0);return true;}catch(e){return e.code==='EPERM';}};
const nonce=crypto.randomUUID();ownership.exec('BEGIN IMMEDIATE');
const old=ownership.prepare('SELECT *FROM owner WHERE id=1').get();
if(old&&alive(old.pid)){ownership.exec('ROLLBACK');throw Error('Relay already has a live owner');}
ownership.prepare('INSERT INTO owner VALUES(1,?,?)ON CONFLICT(id)DO UPDATE SET pid=excluded.pid,nonce=excluded.nonce').run(process.pid,nonce);ownership.exec('COMMIT');
const token=crypto.randomBytes(32).toString('hex'),endpoint=path.join(runtime,'endpoint.json');let draining=false;
const gateRegistry=require('./gates.cjs').gates(root);
const directories=new Set();
const directory=gateRegistry.directory;
const identity={contract:CONTRACT,release:RELEASE,instance:nonce,pid:process.pid,policy_sha256:hash(path.resolve(root,config.policy)),provider_policy_sha256:hash(path.resolve(root,config.provider_policies)),mcp_parent_pid:parentPid,mcp_parent_instance:parentInstance,shutdown_grace_ms:shutdownGraceMs};
function inspectLeases(){
 const leases=[];
 for(const entry of gateRegistry.all()){
  const file=path.join(entry.directory,'task_scheduler.sqlite3');if(!fs.existsSync(file))continue;
  const db=new DatabaseSync(file,{readOnly:true});
  try{
   db.exec('PRAGMA busy_timeout=100');
   const row=db.prepare('SELECT value FROM state WHERE id=1').get();
   const state=row?JSON.parse(row.value):{};
   for(const lease of Object.values(state.taskSchedulerV1?.leases||{}))if(lease.active)
    leases.push({backend:entry.backend,gate:path.basename(entry.directory),id:lease.id,pid:lease.pid,phase:lease.phase,delivery:'unknown_if_shutdown'});
  }finally{db.close();}
 }
 return leases;
}
function lifecycleAudit(record){try{fs.appendFileSync(path.join(runtime,'mcp_lifecycle.jsonl'),JSON.stringify({...record,relay:identity})+'\n');}catch{process.stderr.write('Relay lifecycle audit write failed\n');}}
const lifetime=require('./mcp_lifecycle.cjs').lifecycle({graceMs:shutdownGraceMs,inspect:inspectLeases,audit:lifecycleAudit,close:()=>{
 server.close(()=>{cleanup();process.exit(0);});server.closeAllConnections();
 setTimeout(()=>{cleanup();process.exit(0);},1000).unref();
}});
const {startSampler}=require('./concurrency.cjs');
let stopSampler=()=>{};
const server=http.createServer(async(req,res)=>{
 res.setHeader('Content-Type','application/json');
 if(req.headers.authorization!=='Bearer '+token){res.statusCode=401;res.end(JSON.stringify({status:'relay_error',error:'Unauthorized local client'}));return;}
 let body='';for await(const chunk of req){body+=chunk;if(body.length>65536){res.statusCode=413;res.end();return;}}
 try{
  if(req.url==='/status'){res.end(JSON.stringify({...identity,status:draining||lifetime.isDraining()?'draining':'running',policy,provider_policies:providerDocument.providers,keys:directories.size}));return;}
  if(req.url==='/shutdown'){draining=true;res.end(JSON.stringify({...identity,status:'shutdown_requested'}));lifetime.shutdown('mcp_shutdown');return;}
  if(req.url==='/drain'){draining=true;res.end(JSON.stringify({...identity,status:'draining'}));return;}
  if(req.url==='/stop'){
   draining=true;
   for(const entry of gateRegistry.all()){
    const d=entry.directory;if(fs.existsSync(path.join(d,'task_scheduler.sqlite3'))&&(await create(d,providerRegistry.policy(entry.backend)).snapshot()).leases.length)throw Error('Relay still has active requests; drain first');
   }
   res.end(JSON.stringify({status:'stopping',...identity}));server.close(()=>{cleanup();process.exit(0);});return;
  }
  if(req.url!=='/rpc'||req.method!=='POST')throw Error('Unknown Relay endpoint');
  const x=JSON.parse(body);if(x.contract!==CONTRACT||!/^[-a-f0-9]{36}$/.test(x.request_id))throw Error('Invalid RPC contract or request ID');
  const d=directory(x.directory);directories.add(d);
  const digest=crypto.createHash('sha256').update(body).digest('hex');
  const backend=gateRegistry.backend(d);
  const recoveryKey=backend==='zcode_cli'&&x.operation==='admit'?configuredKey(root,d):null;
  const deps={relay:{...identity,backend},draining:draining||lifetime.isDraining(),
   isDraining:()=>draining||lifetime.isDraining(),recoveryEnabled:!!recoveryKey};
  const providerPolicy=providerRegistry.policy(backend);
  const scheduler=create(d,providerPolicy,{...deps,requestId:x.request_id,payloadHash:digest});
  if(x.operation.startsWith('recovery')||!Object.hasOwn(scheduler,x.operation))throw Error('Unknown Relay operation');
  const args=providerRegistry.args(backend,x.operation,x.args||[]);
  const result=await scheduler[x.operation](...args);
  if(result.check&&recoveryKey&&!draining&&!lifetime.isDraining())
   recover(create(d,providerPolicy,deps),args[0],recoveryKey).catch(()=>process.stderr.write('Relay Z.ai recovery operation failed\n'));
  res.end(JSON.stringify(result));
 }catch(e){res.end(JSON.stringify({status:'relay_error',error:e.message}));}
});
function cleanup(){stopSampler();try{const current=JSON.parse(fs.readFileSync(endpoint));if(current.instance===nonce)fs.unlinkSync(endpoint);}catch{}ownership.prepare('DELETE FROM owner WHERE nonce=?').run(nonce);ownership.close();}
server.listen(0,'127.0.0.1',()=>{const ep={...identity,port:server.address().port,token,started_at_utc:new Date().toISOString()};const temp=endpoint+'.'+nonce;fs.writeFileSync(temp,JSON.stringify(ep));fs.renameSync(temp,endpoint);stopSampler=startSampler({runtime,identity,gateRegistry,providers:providerDocument.providers});process.stdout.write(JSON.stringify({...identity,status:'ready'})+'\n');});
// Termination stops admissions; active model streams belong to their workflow executors.
lifetime.bind(process.stdin);
process.on('SIGTERM',()=>{draining=true;lifetime.shutdown('signal');});
process.on('SIGINT',()=>{draining=true;lifetime.shutdown('signal');});
