'use strict';
// Local IPC only. Shares the exact controller used inside ZCode's Node guard.
const fs=require('node:fs');
const {createController}=require('./cli_rate_limit.cjs');
(async()=>{
  const spec=JSON.parse(fs.readFileSync(0,'utf8'));
  const audit=event=>spec.audit&&fs.appendFileSync(spec.audit,
    JSON.stringify({atUtc:new Date().toISOString(),...event})+'\n');
  const controller=createController(spec.directory,spec.policy,audit);
  let value;
  switch(spec.action){
    case 'acquire':value=await controller.acquire();break;
    case 'success':await controller.success(spec.slot);break;
    case 'limited':await controller.limited(spec.delayMs||0);break;
    case 'transport':value=await controller.transport(spec.code);break;
    case 'fatal':await controller.fatal(spec.status??null,spec.code);break;
    default:throw new Error('Unknown controller operation');
  }
  process.stdout.write(JSON.stringify({ok:true,value:value??null}));
})().catch(error=>{process.stderr.write(error.message);process.exitCode=1;});
