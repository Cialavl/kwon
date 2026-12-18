'use strict';
// Open several internal-module consumers in one clangd session and verify Outline/AST availability.
const fs=require('fs'),path=require('path');
const {adapter,exe,base}=require('./dev');
const {loadProject}=require(path.join(adapter,'project'));
const {Clangd}=require(path.join(adapter,'clangd'));
(async()=>{
 const root=process.env.KWON_VOC_ROOT || path.join(require('node:os').homedir(),'Desktop','mkvoc','code'); const raw=JSON.parse(fs.readFileSync('mkvoc_type_probe/source_roots.json','utf8').replace(/^\uFEFF/,'')); const expandPath=s=>s.replace(/%([^%]+)%/g,(_,n)=>process.env[n] || (n==='USERPROFILE'?require('node:os').homedir():'')); const roots=Object.fromEntries(Object.entries(raw).map(([k,v])=>[expandPath(k),expandPath(v)]));
 const project=await loadProject(root,{buildDirectory:path.join(root,'out/build/default'),sourceRoots:Object.entries(roots)});
 const rels=process.argv.slice(2); const files=(rels.length?rels:['backend/foundation/gpu_adapter.cpp','backend/foundation/paths/fsutil.cpp','backend/foundation/paths/file_identity.cpp','backend/foundation/text/text.cpp','backend/foundation/text/similarity.cpp','backend/foundation/text/text_blocks.cpp']);
 const directory=fs.mkdtempSync(path.join(base,'consumers-')); let log=''; const client=new Clangd(exe,{...project,directory},chunk=>{log+=chunk;}); client.diskCache=null; let failed=0;
 try{ await client.ready; const token={isCancellationRequested:false,onCancellationRequested(){return {dispose(){}};}}; for(const rel of files){ const file=path.join(root,rel); const text=fs.readFileSync(file,'utf8'); const t=Date.now(); client.update(file,1,text,false); try{ const rows=await client.query('outline',file,1,null,token); const ok=Array.isArray(rows)&&rows.length>0; console.log((ok?'PASS':'EMPTY')+' '+rel+' symbols='+(rows?rows.length:0)+' ms='+(Date.now()-t)); if(!ok)failed++; }catch(e){console.log('FAIL '+rel+' ms='+(Date.now()-t)+' '+String(e).slice(0,180)); failed++;} } }finally{ client.dispose(); await client.exited; fs.writeFileSync(path.join(base,'internal-consumers.log'),log); }
 process.exitCode=failed?1:0;
})();