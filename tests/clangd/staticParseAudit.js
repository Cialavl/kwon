'use strict';
// Read-only smoke audit: replay compile_commands.json through dev clang -fsyntax-only.
const fs=require('node:fs'),path=require('node:path'),cp=require('node:child_process');
const project=process.argv[2] || process.env.KWON_VOC_ROOT || path.join(require('node:os').homedir(),'Desktop','mkvoc','code');
const clang=process.env.KWON_CLANG || path.resolve(__dirname,'../../build/dev/native/clangd/bin/clang.exe');
const limitArg=process.argv.find(a=>a.startsWith('--limit=')); const limit=limitArg?Number(limitArg.split('=')[1]):0;
const dbPath=path.join(project,'out/build/default/compile_commands.json');
const db=JSON.parse(fs.readFileSync(dbPath,'utf8')); const entries=(limit?db.slice(0,limit):db);
function splitCmd(s){ const out=[]; let cur='',q=false; for(let i=0;i<s.length;i++){ const c=s[i]; if(c==='"'){q=!q;continue;} if(!q&&/\s/.test(c)){if(cur){out.push(cur);cur='';}continue;} cur+=c;} if(cur)out.push(cur); return out; }
function rewrite(e){ const tokens=splitCmd(e.command); tokens.shift(); const out=[]; let file=null; for(const t of tokens){ if(/^\/Fo|^\/Fd|^\/Fe|^\/FS$/i.test(t))continue; if(t.startsWith('@'))continue; if(/^\/c$/i.test(t))continue; if(/^\/TP$/i.test(t)){out.push('/TP');continue;} if(!t.startsWith('/')&&!t.startsWith('-')&&/\.(cpp|cc|cxx|ixx|cppm)$/i.test(t)){file=t;continue;} out.push(t); } if(!file) file=e.file; const args=['--driver-mode=cl','-fsyntax-only',...out]; if(moduleMap.size)args.push('@'+rspPath); args.push(file); return {args,file}; }
// Reuse persistent project PCM mappings recorded by clangd (no writes to project).
const rspPath=path.resolve(__dirname,'../../build/dev/native/p3/static-parse-modules.rsp'); const moduleMap=new Map();
try{ const logsRoot=path.join(process.env.APPDATA||'', 'Code','logs'); let newest=null; const walk=d=>{ for(const e of fs.readdirSync(d,{withFileTypes:true})){ const p=path.join(d,e.name); if(e.isDirectory())walk(p); else if(e.name==='1-Kwon C++.log'){ const s=fs.statSync(p); if(!newest||s.mtimeMs>newest.m)newest={p,m:s.mtimeMs}; } } }; walk(logsRoot);
 const logs=[]; if(newest)logs.push(newest.p); const warm=path.resolve(__dirname,'../../build/dev/native/p3/warm-foundation.log'); if(fs.existsSync(warm))logs.push(warm); for(const lf of logs){ for(const line of fs.readFileSync(lf,'utf8').split(/\r?\n/)){ let m=line.match(/Built module ([^ ]+) to ([^\r\n]+\.pcm)(?:\s|$)/); if(!m)m=line.match(/Reusing (?:persistent )?module ([^ ]+) from ([^\r\n]+\.pcm)(?:\s|$)/); if(m&&fs.existsSync(m[2]))moduleMap.set(m[1],m[2]); } }
}catch{}
if(moduleMap.size){ fs.writeFileSync(rspPath,[...moduleMap].map(([k,v])=>`-fmodule-file=${k}=${v}`).join('\n')+'\n'); }
console.error('module_map_entries='+moduleMap.size);
const results=[]; let ok=0,moduleGap=0,actualFail=0,other=0; const t0=Date.now();
for(const e of entries){ const {args,file}=rewrite(e); const r=cp.spawnSync(clang,args,{cwd:e.directory,encoding:'utf8',timeout:60000,maxBuffer:2*1024*1024}); const text=(r.stdout||'')+(r.stderr||''); const status=r.status; let cls='ok'; if(status!==0){ if(/module .*not found|module .*has not been built|imported module|failed to find module|unable to find module|cannot find module|module interface|module map|no such module/i.test(text)) cls='module-environment'; else if(/fatal error: .*file not found|No such file or directory/i.test(text)) cls='missing-input'; else cls='parse-error'; } if(cls==='ok')ok++; else if(cls==='module-environment')moduleGap++; else actualFail++; results.push({file,relative:path.relative(project,file),status,classification:cls,firstError:(text.split(/\r?\n/).find(l=>/error:|fatal error:/i.test(l))||'').slice(0,260),detail:cls==='parse-error'?text.slice(0,5200):undefined}); }
const summary={project,clang,total:entries.length,ok,moduleEnvironment:moduleGap,actualFail,other,elapsedMs:Date.now()-t0,results};
const out=path.resolve(__dirname,'../../build/dev/native/p3/static-parse-audit.json'); fs.writeFileSync(out,JSON.stringify(summary,null,2));
console.log(JSON.stringify({...summary,results:results.filter(x=>x.status!==0).slice(0,12)},null,2));
process.exit(actualFail?1:0);