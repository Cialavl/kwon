const fs=require('fs'),path=require('path');
const {adapter,exe,base}=require('./dev');
const {loadProject}=require(path.join(adapter,'project'));
const {Clangd,key}=require(path.join(adapter,'clangd'));
(async()=>{
 const root=process.env.KWON_VOC_ROOT || path.join(require('node:os').homedir(),'Desktop','mkvoc','code');
 const raw=JSON.parse(fs.readFileSync('mkvoc_type_probe/source_roots.json','utf8').replace(/^\uFEFF/,'')); const expandPath=s=>s.replace(/%([^%]+)%/g,(_,n)=>process.env[n] || (n==='USERPROFILE'?require('node:os').homedir():'')); const roots=Object.fromEntries(Object.entries(raw).map(([k,v])=>[expandPath(k),expandPath(v)]));
 const project=await loadProject(root,{buildDirectory:path.join(root,'out/build/default'),sourceRoots:Object.entries(roots)});
 const rel=process.argv[2] || 'backend/foundation/gpu_adapter.cpp'; const file=path.join(root,rel); const text=fs.readFileSync(file,'utf8');
 const directory=fs.mkdtempSync(path.join(base,'warm-foundation-')); let log=''; let idleResolve; const idle=new Promise(r=>idleResolve=r); let sawIdle=false;
 const client=new Clangd(exe,{...project,commands:project.commands,directory},chunk=>{log+=chunk; if(!sawIdle&&log.includes('Background index idle')){sawIdle=true;idleResolve();}});
 try{ await client.ready; const t=Date.now(); client.update(file,1,text,false); const token={isCancellationRequested:false,onCancellationRequested(){return {dispose(){}};}}; const rows=await client.query('outline',file,1,null,token); console.log('ROWS='+(rows?rows.length:'null')+' elapsedMs='+(Date.now()-t));
 const timeout=new Promise(r=>setTimeout(()=>r('timeout'),120000)); const idleResult=await Promise.race([idle,timeout]); console.log('wait='+idleResult+' logTail='+log.slice(-1200)); fs.writeFileSync(path.join(base,'warm-foundation.log'),log);
 }catch(e){console.error('ERR',e.stack); fs.writeFileSync(path.join(base,'warm-foundation.log'),log); process.exitCode=1;}finally{client.dispose();await client.exited;}
})();