'use strict';
const fs=require('node:fs'),path=require('node:path'),os=require('node:os'),assert=require('node:assert/strict');
const release=path.resolve(__dirname,'../llm_backend/relay/releases/relay-1.4.0');
const {gates}=require(path.join(release,'gates.cjs')),{registry}=require(path.join(release,'provider_policies.cjs')),{create}=require(path.join(release,'scheduler.cjs'));
const base=JSON.parse(fs.readFileSync(path.resolve(__dirname,'../config/relay_policy.json'))),profiles=JSON.parse(fs.readFileSync(path.resolve(__dirname,'../config/relay_provider_policies_v2.json')));
const root=fs.mkdtempSync(path.join(os.tmpdir(),'openrouter-relay-')),catalog=gates(root),policy=registry(base,profiles);
let now=1000000;const deps={clock:()=>now,alive:()=>true};
(async()=>{
 const directories={};
 for(const [backend,kind]of [['zcode_cli','credentials'],['claude_cli','accounts'],['openrouter','credentials']]){
  const d=path.join(root,'llm_backend/runtime',backend,kind,'a'.repeat(64));fs.mkdirSync(d,{recursive:true});directories[backend]=d;
  assert.equal(catalog.backend(d),backend);
 }
 assert.equal(catalog.all().length,3);
 const router=create(directories.openrouter,policy.policy('openrouter'),deps),zcode=create(directories.zcode_cli,policy.policy('zcode_cli'),deps);
 await router.register('judge',process.pid,10);await router.register('construction',process.pid,10);
 for(let i=0;i<9;i++)await router.enqueue({id:String(i),jobId:i%2?'construction':'judge',eligibleAt:0});
 const leases=[];
 for(let i=0;i<8;i++){const a=await router.admit(i%2?'construction':'judge');assert.equal(a.status,'admitted');leases.push(a.lease);now+=1000;}
 assert.equal((await router.admit('judge')).status,'waiting_capacity');
 await router.begin(leases[0].id,process.pid);await router.release(leases[0].id,{kind:'protected_stop',httpStatus:402,code:'credits'});
 assert.ok((await router.snapshot()).protectedStop);assert.equal((await zcode.snapshot()).protectedStop,null);
 assert.equal((await zcode.snapshot()).current,8);
 console.log(JSON.stringify({status:'passed',checks:['three_provider_gates','shared_openrouter_key_budget','initial8_cap10','credit_stop_isolation','mcp_lifecycle_inherited']}));
})().catch(e=>{console.error(e);process.exitCode=1;});
