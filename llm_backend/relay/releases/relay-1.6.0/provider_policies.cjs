'use strict';
const PROVIDERS=['claude_cli','codex_cli','openrouter','zcode_cli'];
const FIELDS=['maxConcurrency','normalIntervalMs','startConcurrency'];
function registry(base,document){
 if(!document||document.schema!=='relay-provider-policies-v4'||
    JSON.stringify(Object.keys(document).sort())!==JSON.stringify(['providers','schema'])||
    !document.providers||JSON.stringify(Object.keys(document.providers).sort())!==JSON.stringify(PROVIDERS))
  throw Error('Explicit Claude, Codex, OpenRouter and ZCode provider policies required');
 const policies={};
 for(const backend of PROVIDERS){
  const p=document.providers[backend];
  if(!p||JSON.stringify(Object.keys(p).sort())!==JSON.stringify(FIELDS)||
     !FIELDS.every(k=>Number.isSafeInteger(p[k])&&p[k]>=1)||
     p.startConcurrency>p.maxConcurrency||p.maxConcurrency>(backend==='openrouter'?20:10))
   throw Error('Invalid provider admission policy: '+backend);
  policies[backend]=Object.freeze({...base,...p});
 }
 function policy(backend){if(!Object.hasOwn(policies,backend))throw Error('Unknown Relay provider');return policies[backend];}
 function args(backend,operation,values){
  const result=[...values];
  // A frozen workflow advertises its demand; provider policy limits admission.
  // The validated-seed demand of one remains one.
  if(operation==='register'&&Number.isInteger(result[2])&&result[2]>policy(backend).maxConcurrency)
   result[2]=policy(backend).maxConcurrency;
  return result;
 }
 return {policy,args};
}
module.exports={registry};
