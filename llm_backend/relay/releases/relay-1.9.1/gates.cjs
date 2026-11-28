'use strict';
const fs=require('node:fs'),path=require('node:path');
function gates(root){
 const roots=[['openrouter',path.resolve(root,'llm_backend/runtime/openrouter/credentials')],['zcode_cli',path.resolve(root,'llm_backend/runtime/zcode_cli/credentials')],
              ['claude_cli',path.resolve(root,'llm_backend/runtime/claude_cli/accounts')],
              ['codex_cli',path.resolve(root,'llm_backend/runtime/codex_cli/accounts')]];
 for(const [,base]of roots)fs.mkdirSync(base,{recursive:true});
 const canonical=roots.map(([backend,base])=>[backend,fs.realpathSync(base)]);
 function directory(value){
  const actual=fs.realpathSync(value),parent=path.dirname(actual).toLowerCase();
  if(actual.toLowerCase()!==path.resolve(value).toLowerCase()||!fs.statSync(actual).isDirectory()||!/^[a-f0-9]{64}$/.test(path.basename(actual))||!canonical.some(([,base])=>parent===base.toLowerCase()))
   throw Error('Noncanonical backend account/key gate');
  return actual;
 }
 function all(){return canonical.flatMap(([backend,base])=>fs.readdirSync(base)
  .filter(name=>/^[a-f0-9]{64}$/.test(name)).map(name=>({backend,directory:directory(path.join(base,name))})));}
 function backend(value){const d=directory(value);return canonical.find(([,base])=>path.dirname(d).toLowerCase()===base.toLowerCase())[0];}
 return {directory,all,backend};
}
module.exports={gates};
