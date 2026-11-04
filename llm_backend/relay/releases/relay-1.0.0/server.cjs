'use strict';
const fs=require('node:fs'),path=require('node:path'),http=require('node:http'),crypto=require('node:crypto');
const {DatabaseSync}=require('node:sqlite');
const {create}=require('./scheduler.cjs');
const CONTRACT='relay-rpc-v1',RELEASE='relay-1.0.0';
const configFile=path.resolve(process.argv[2]),root=path.resolve(path.dirname(configFile),'..');
const config=JSON.parse(fs.readFileSync(configFile,'utf8'));
if(config.active_release!==RELEASE)throw Error('Inactive Relay release');
const manifestFile=path.resolve(root,config.release_manifest);
const hash=file=>crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex');
if(hash(manifestFile)!==config.manifest_sha256)throw Error('Relay release manifest mismatch');
for(const [name,expected]of Object.entries(JSON.parse(fs.readFileSync(manifestFile)).files))if(hash(path.resolve(path.dirname(manifestFile),name))!==expected)throw Error('Relay release file mismatch: '+name);
const policy=JSON.parse(fs.readFileSync(path.resolve(root,config.policy),'utf8'));
const runtime=path.resolve(root,config.runtime);fs.mkdirSync(runtime,{recursive:true});
const ownership=new DatabaseSync(path.join(runtime,'service.sqlite3'));ownership.exec('PRAGMA busy_timeout=30000; CREATE TABLE IF NOT EXISTS owner(id INTEGER PRIMARY KEY CHECK(id=1),pid INTEGER,nonce TEXT)');
const alive=pid=>{try{process.kill(pid,0);return true;}catch(e){return e.code==='EPERM';}};
const nonce=crypto.randomUUID();ownership.exec('BEGIN IMMEDIATE');
const old=ownership.prepare('SELECT *FROM owner WHERE id=1').get();
if(old&&alive(old.pid)){ownership.exec('ROLLBACK');throw Error('Relay already has a live owner');}
ownership.prepare('INSERT INTO owner VALUES(1,?,?)ON CONFLICT(id)DO UPDATE SET pid=excluded.pid,nonce=excluded.nonce').run(process.pid,nonce);ownership.exec('COMMIT');
const token=crypto.randomBytes(32).toString('hex'),endpoint=path.join(runtime,'endpoint.json');let draining=false;
const allowedRoot=fs.realpathSync(path.resolve(root,'llm_backend/runtime/zcode_cli/credentials'));
const directories=new Set();
function directory(value){const actual=fs.realpathSync(value);if(path.dirname(actual).toLowerCase()!==allowedRoot.toLowerCase()||!/^[a-f0-9]{64}$/.test(path.basename(actual)))throw Error('Noncanonical API key gate');return actual;}
const identity={contract:CONTRACT,release:RELEASE,instance:nonce,pid:process.pid,policy_sha256:hash(path.resolve(root,config.policy))};
const server=http.createServer(async(req,res)=>{
 res.setHeader('Content-Type','application/json');
 if(req.headers.authorization!=='Bearer '+token){res.statusCode=401;res.end(JSON.stringify({status:'relay_error',error:'Unauthorized local client'}));return;}
 let body='';for await(const chunk of req){body+=chunk;if(body.length>65536){res.statusCode=413;res.end();return;}}
 try{
  if(req.url==='/status'){res.end(JSON.stringify({...identity,status:draining?'draining':'running',policy,keys:directories.size}));return;}
  if(req.url==='/drain'){draining=true;res.end(JSON.stringify({...identity,status:'draining'}));return;}
  if(req.url==='/stop'){
   draining=true;
   for(const name of fs.readdirSync(allowedRoot))if(/^[a-f0-9]{64}$/.test(name)){
    const d=path.join(allowedRoot,name);if(fs.existsSync(path.join(d,'task_scheduler.sqlite3'))&&(await create(d,policy).snapshot()).leases.length)throw Error('Relay still has active requests; drain first');
   }
   res.end(JSON.stringify({status:'stopping',...identity}));server.close(()=>{cleanup();process.exit(0);});return;
  }
  if(req.url!=='/rpc'||req.method!=='POST')throw Error('Unknown Relay endpoint');
  const x=JSON.parse(body);if(x.contract!==CONTRACT||!/^[-a-f0-9]{36}$/.test(x.request_id))throw Error('Invalid RPC contract or request ID');
  const d=directory(x.directory);directories.add(d);
  const digest=crypto.createHash('sha256').update(body).digest('hex');
  const scheduler=create(d,policy,{requestId:x.request_id,payloadHash:digest,relay:identity,draining});
  if(!Object.hasOwn(scheduler,x.operation))throw Error('Unknown Relay operation');
  const result=await scheduler[x.operation](...(x.args||[]));res.end(JSON.stringify(result));
 }catch(e){res.end(JSON.stringify({status:'relay_error',error:e.message}));}
});
function cleanup(){try{const current=JSON.parse(fs.readFileSync(endpoint));if(current.instance===nonce)fs.unlinkSync(endpoint);}catch{}ownership.prepare('DELETE FROM owner WHERE nonce=?').run(nonce);ownership.close();}
server.listen(0,'127.0.0.1',()=>{const ep={...identity,port:server.address().port,token,started_at_utc:new Date().toISOString()};const temp=endpoint+'.'+nonce;fs.writeFileSync(temp,JSON.stringify(ep));fs.renameSync(temp,endpoint);process.stdout.write(JSON.stringify({...identity,status:'ready'})+'\n');});
// Termination stops admissions; active model streams belong to their workflow executors.
process.on('SIGTERM',()=>{draining=true;});
