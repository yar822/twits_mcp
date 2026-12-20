'use strict';
// Parent pipe EOF is reliable even after abrupt MCP termination/PID reuse.
function lifecycle({graceMs,inspect,close,audit,clock=Date.now,schedule=setTimeout}){
 let requested=false,finished=false,deadline=null,reason=null;
 async function tick(){
  if(finished)return;
  let leases=[],error=null;
  try{leases=inspect();}catch(e){error=e.name;}
  if((!error&&!leases.length)||clock()>=deadline){
   finished=true;
   audit({event:'relay_mcp_shutdown',reason,forced:!!error||leases.length>0,
          uncertain_leases:leases,inspection_error:error,at:new Date(clock()).toISOString()});
   close();return;
  }
  schedule(tick,Math.min(200,Math.max(1,deadline-clock())));
 }
 function shutdown(why){
  if(requested)return;
  requested=true;reason=why;deadline=clock()+graceMs;
  audit({event:'relay_mcp_drain',reason,deadline,at:new Date(clock()).toISOString()});
  schedule(tick,0);
 }
 function bind(input){input.once('end',()=>shutdown('mcp_parent_pipe_closed'));input.once('error',()=>shutdown('mcp_parent_pipe_error'));input.resume();}
 return {shutdown,bind,isDraining:()=>requested};
}
module.exports={lifecycle};
