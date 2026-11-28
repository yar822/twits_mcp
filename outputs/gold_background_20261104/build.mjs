import fs from 'node:fs/promises';
import {Workbook, SpreadsheetFile} from '@oai/artifact-tool';
const dir = new URL('.', import.meta.url).pathname.replace(/^\/(\w:)/, '$1');
const headers={'Content-Type':'application/json',Accept:'application/json, text/event-stream'};
async function rpc(body){
 const r=await fetch('http://127.0.0.1:8020/mcp',{method:'POST',headers,body:JSON.stringify(body)});
 if(!r.ok) throw new Error(`${r.status} ${await r.text()}`);
 if(r.headers.get('mcp-session-id')) headers['Mcp-Session-Id']=r.headers.get('mcp-session-id');
 const s=await r.text(); if(!s) return {};
 return s.trim().startsWith('{')?JSON.parse(s):JSON.parse(s.split('\n').filter(l=>l.startsWith('data: ')).at(-1).slice(6));
}
let data;
if(process.argv[2])data=JSON.parse(await fs.readFile(process.argv[2],'utf8'));
else {
 await rpc({jsonrpc:'2.0',id:1,method:'initialize',params:{protocolVersion:'2024-11-05',capabilities:{},clientInfo:{name:'excel-export',version:'1'}}});
 await rpc({jsonrpc:'2.0',method:'notifications/initialized'});
 const res=await rpc({jsonrpc:'2.0',id:2,method:'tools/call',params:{name:'get_asset_background',arguments:{instrument:'GC1!',channel:'marketfeed',start:'2025-01-01T00:00:00Z',end:'2026-11-04T23:59:59Z',as_of:'2026-11-05T00:00:00Z'}}});
 data=res.result.structuredContent??JSON.parse(res.result.content.find(c=>c.type==='text').text);
}
if(data.background_version!=='v3'||data.messages.length!==data.count)throw new Error('Unexpected response');
if(!process.argv[2])await fs.writeFile(`${dir}/source.json`,JSON.stringify(data));
if(data.policy){
 const wb=Workbook.create();
 const serial=s=>Date.parse(s)/86400000+25569;
 const specs=[
  {name:'Filtered Gold Background',table:'CurrentBackground',headers:['Publication time (UTC)','Message ID','Original message','Saved explanation','Source link','Judgment available (UTC)'],widths:[23,23,90,70,46,25],wrap:['C','D'],dates:['A','F'],rows:data.messages.map(m=>[serial(m.ts),m.source_id,m.text,m.reason,m.permalink,serial(m.selection_available_at_utc)])},
  {name:'Excluded messages',table:'ExcludedBackground',headers:['Publication time (UTC)','Message ID','Original message','Skip type','Skip reason','Earlier retained ID','Earlier original text','Similarity','Gap (minutes)','Anchor in saved selections','Source link'],widths:[23,23,90,23,48,23,90,14,18,25,46],wrap:['C','E','G'],dates:['A'],rows:data.skipped.map(m=>[serial(m.ts),m.source_id,m.text,m.skip_type,m.skip_reason,m.duplicate_of,m.earlier_text,m.similarity,m.gap_seconds==null?null:m.gap_seconds/60,m.anchor_in_background,m.permalink])}
 ];
 for(const spec of specs){
  const sh=wb.worksheets.add(spec.name),end=String.fromCharCode(64+spec.headers.length),n=spec.rows.length+5;
  sh.showGridLines=false;
  sh.getRange(`A1:${end}${n}`).format.font={name:'Arial',size:10};
  sh.getRange('A1').values=[[spec.name]];
  sh.getRange('A1').format.font={name:'Arial',size:14,bold:true};
  sh.getRange('A2').values=[[`${data.count} retained from ${data.selected_count} saved selections. Excluded: 42 digests and 24 duplicates.`]];
  sh.getRange('A3').values=[['Digest v2 structure. RapidFuzz token_set_ratio 80% / 120 minutes. Anchors checked across full MarketFeed.']];
  sh.getRange('A4').values=[['Saved Gold v3 selections: 2025-03-01 through 2026-10-20. Filtered export; published snapshot unchanged.']];
  sh.getRange(`A5:${end}${n}`).values=[spec.headers,...spec.rows];
  sh.getRange(`A5:${end}5`).format={fill:'#243746',font:{name:'Arial',size:10,bold:true,color:'#FFFFFF'},rowHeight:32,wrapText:true,horizontalAlignment:'center',verticalAlignment:'center'};
  sh.getRange(`A6:${end}${n}`).format.verticalAlignment='top';
  spec.widths.forEach((w,i)=>sh.getRange(`${String.fromCharCode(65+i)}5:${String.fromCharCode(65+i)}${n}`).format.columnWidth=w);
  for(const col of spec.wrap)sh.getRange(`${col}6:${col}${n}`).format.wrapText=true;
  for(const col of spec.dates)sh.getRange(`${col}6:${col}${n}`).setNumberFormat('yyyy-mm-dd hh:mm:ss');
  if(spec.name==='Excluded messages'){
   sh.getRange(`H6:H${n}`).setNumberFormat('0.0%');
   sh.getRange(`I6:I${n}`).setNumberFormat('0.0');
  }
  sh.getRange(`A6:${end}${n}`).format.autofitRows();
  sh.tables.add(`A5:${end}${n}`,true,spec.table);
  sh.freezePanes.freezeRows(5);
 }
 wb.recalculate();
 for(let i=0;i<specs.length;i++){
  console.log((await wb.inspect({kind:'region',sheetId:specs[i].name,range:'A5:B8',maxChars:600})).ndjson);
  const preview=await wb.render({sheetName:specs[i].name,range:'A1:D8',scale:1,format:'png'});
  await fs.writeFile(`${dir}/current_filter_preview_${i}.png`,new Uint8Array(await preview.arrayBuffer()));
 }
 const xlsx=await SpreadsheetFile.exportXlsx(wb);
 await xlsx.save(`${dir}/${process.argv[3]}`);
 console.log(JSON.stringify({retained:data.count,excluded:data.skipped.length,path:`${dir}/${process.argv[3]}`}));
 process.exit(0);
}
const wb=Workbook.create(),sh=wb.worksheets.add('Gold v3 messages');
const serial=s=>Date.parse(s)/86400000+25569;
const rows=[['Publication time (UTC)','Message ID','Original message','Saved explanation','Source link','Judgment available (UTC)'],...data.messages.map(m=>[serial(m.ts),m.source_id,m.text,m.reason,m.permalink,serial(m.selection_available_at_utc)])];
sh.getRange(`A1:F${rows.length}`).values=rows;
sh.showGridLines=false;
sh.getRange(`A1:F${rows.length}`).format.font={name:'Arial',size:10};
sh.getRange(`A2:F${rows.length}`).format.verticalAlignment='top';
sh.getRange(`C2:D${rows.length}`).format.wrapText=true;
sh.getRange('A1:F1').format={fill:'#243746',font:{name:'Arial',size:10,bold:true,color:'#FFFFFF'},rowHeight:30};
for(const [c,w] of [['A',23],['B',23],['C',90],['D',80],['E',46],['F',25]])sh.getRange(`${c}1:${c}${rows.length}`).format.columnWidth=w;
sh.getRange(`A2:A${rows.length}`).setNumberFormat('yyyy-mm-dd hh:mm:ss');
sh.getRange(`F2:F${rows.length}`).setNumberFormat('yyyy-mm-dd hh:mm:ss');
sh.getRange(`A2:F${rows.length}`).format.autofitRows();
sh.tables.add(`A1:F${rows.length}`,true,'GoldBackground');
sh.freezePanes.freezeRows(1);
if(data.skipped){
 const audit=wb.worksheets.add('Skipped repetitions');
 const details=[['Later publication (UTC)','Skipped message ID','Skipped original text','Earlier retained ID','Earlier original text','Similarity','Gap (minutes)'],...data.skipped.map(m=>[serial(m.ts),m.source_id,m.text,m.duplicate_of,m.earlier_text,m.similarity,m.gap_seconds/60])];
 audit.getRange(`A1:G${details.length}`).values=details;
 audit.showGridLines=false;
 audit.getRange(`A1:G${details.length}`).format.font={name:'Arial',size:10};
 audit.getRange(`A2:G${details.length}`).format.verticalAlignment='top';
 audit.getRange('A1:G1').format={fill:'#243746',font:{name:'Arial',size:10,bold:true,color:'#FFFFFF'},rowHeight:30};
 for(const [c,w] of [['A',23],['B',23],['C',90],['D',23],['E',90],['F',14],['G',18]])audit.getRange(`${c}1:${c}${details.length}`).format.columnWidth=w;
 audit.getRange(`C2:C${details.length}`).format.wrapText=true;
 audit.getRange(`E2:E${details.length}`).format.wrapText=true;
 audit.getRange(`A2:A${details.length}`).setNumberFormat('yyyy-mm-dd hh:mm:ss');
 audit.getRange(`F2:F${details.length}`).setNumberFormat('0.0%');
 audit.getRange(`G2:G${details.length}`).setNumberFormat('0.0');
 audit.getRange(`A2:G${details.length}`).format.autofitRows();
 audit.tables.add(`A1:G${details.length}`,true,'SkippedRepetitions');
 audit.freezePanes.freezeRows(1);
}
wb.recalculate();
console.log((await wb.inspect({kind:'region',sheetId:sh.name,range:'A1:B4',maxChars:700})).ndjson);
const outputName=process.argv[3]??(process.argv[2]?'Gold_background_v3_headlines_only.xlsx':'Gold_background_v3.xlsx');
const xlsx=await SpreadsheetFile.exportXlsx(wb);await xlsx.save(`${dir}/${outputName}`);
if(data.skipped){const preview=await wb.render({sheetName:sh.name,range:'A1:D4',format:'png'});await fs.writeFile(`${dir}/deduplicated_preview.png`,new Uint8Array(await preview.arrayBuffer()));}
// Small preview of the leading columns, avoiding a render of all 613 long rows.
console.log(JSON.stringify({count:data.count,version:data.rule_version,path:`${dir}/${outputName}`}));
