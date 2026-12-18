'use strict';
// Read-only latency percentiles from a Kwon C++ output log.
// Usage: node tests/clangd/latencyAudit.js [path-to-1-Kwon-C++.log]
const fs=require('node:fs'), path=require('node:path'), os=require('node:os');
let file=process.argv[2];
if(!file){
  const root=path.join(process.env.APPDATA||path.join(os.homedir(),'AppData','Roaming'),'Code','logs');
  let newest=null;
  const walk=d=>{ for(const e of fs.readdirSync(d,{withFileTypes:true})){ const f=path.join(d,e.name); if(e.isDirectory()) walk(f); else if(e.name==='1-Kwon C++.log'){ const s=fs.statSync(f); if(!newest||s.mtimeMs>newest.time) newest={f,time:s.mtimeMs}; } } };
  try{ walk(root); }catch{}
  if(!newest) throw new Error('no Kwon C++ log found'); file=newest.f;
}
const lines=fs.readFileSync(file,'utf8').split(/\r?\n/);
const stats=new Map(), slowCancels=[];
for(const l of lines){
  let m=l.match(/reply:textDocument\/([^()]+)\((\d+)\) (\d+) ms(.*)/);
  if(m){ const k=m[1],ms=+m[3],cancel=m[4].includes('error'); const s=stats.get(k)||{total:0,ok:0,cancelled:0,okMs:[],allMs:[]}; s.total++; s.allMs.push(ms); if(cancel)s.cancelled++; else{s.ok++;s.okMs.push(ms)} stats.set(k,s); continue; }
  m=l.match(/LSP #\d+ textDocument\/([^ ]+) cancelled (\d+)ms (file:\/\/\/.+)/);
  if(m&&+m[2]>=5000) slowCancels.push({method:m[1],ms:+m[2],uri:decodeURIComponent(m[3]).replace(/^file:\/\/\//,'').replace(/\//g,'\\')});
}
const pct=(a,p)=>{if(!a.length)return null;const b=[...a].sort((x,y)=>x-y);return b[Math.min(b.length-1,Math.floor((b.length-1)*p))]};
const methods={};
for(const [k,s] of stats){const ok=s.okMs.sort((a,b)=>a-b); methods[k]={total:s.total,ok:s.ok,cancelled:s.cancelled,under100ms:ok.filter(x=>x<100).length,under500ms:ok.filter(x=>x<500).length,under1s:ok.filter(x=>x<1000).length,medianMs:pct(ok,.5),p90Ms:pct(ok,.9),maxOkMs:ok.at(-1)??null,maxAllMs:Math.max(...s.allMs)}}
console.log(JSON.stringify({file,lines:lines.length,methods,slowCancels:slowCancels.slice(0,20)},null,2));
