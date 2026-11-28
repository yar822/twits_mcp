import fs from 'node:fs/promises';
import {performance} from 'node:perf_hooks';
const dir='research/filters/incremental_live_check_20261105_v1';
const before=JSON.parse(await fs.readFile(`${dir}/before.json`,'utf8'));
const headers={'Content-Type':'application/json',Accept:'application/json, text/event-stream'};
async function rpc(body){
 const r=await fetch('http://127.0.0.1:8020/mcp',{method:'POST',headers,body:JSON.stringify(body)});
 if(!r.ok)throw new Error(`${r.status} ${await r.text()}`);
 if(r.headers.get('mcp-session-id'))headers['Mcp-Session-Id']=r.headers.get('mcp-session-id');
 const s=await r.text();if(!s)return {};
 return s.trim().startsWith('{')?JSON.parse(s):JSON.parse(s.split('\n').filter(l=>l.startsWith('data: ')).at(-1).slice(6));
}
const initialized=await rpc({jsonrpc:'2.0',id:1,method:'initialize',params:{protocolVersion:'2024-11-05',capabilities:{},clientInfo:{name:'filter-live-validation',version:'1'}}});
await rpc({jsonrpc:'2.0',method:'notifications/initialized'});
await fs.writeFile(`${dir}/mcp_initialize.json`,JSON.stringify(initialized,null,2));
const start=performance.now();
const response=await rpc({jsonrpc:'2.0',id:2,method:'tools/call',params:{name:'get_messages',arguments:{channel:'marketfeed',start:before.download_start,end:before.download_end,limit:1}}});
await fs.writeFile(`${dir}/mcp_download_response.json`,JSON.stringify(response,null,2));
const result=response.result?.structuredContent??JSON.parse(response.result?.content?.find(c=>c.type==='text')?.text??'{}');
console.log(JSON.stringify({elapsed_seconds:(performance.now()-start)/1000,isError:response.result?.isError,error:response.error,result},null,2));
if(response.error||response.result?.isError)process.exitCode=1;
