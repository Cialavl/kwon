'use strict';
// Read-only audit of the latest VS Code Kwon session and module cache coverage.
const fs=require('node:fs'), path=require('node:path'), os=require('node:os');
const logRoot=path.join(process.env.APPDATA || path.join(os.homedir(),'AppData','Roaming'),'Code','logs');
const project=process.argv[2] || path.resolve(__dirname,'../../../mkvoc/code');
let log=process.argv[3];
if(!log){
  let newest=null;
  for(const d of fs.readdirSync(logRoot,{withFileTypes:true})){
    if(!d.isDirectory()) continue;
    const walk=dir=>{ for(const e of fs.readdirSync(dir,{withFileTypes:true})){ const f=path.join(dir,e.name);
      if(e.isDirectory()) walk(f); else if(e.name==='1-Kwon C++.log'){ const s=fs.statSync(f); if(!newest||s.mtimeMs>newest.mtimeMs) newest={file:f,mtimeMs:s.mtimeMs}; } } };
    walk(path.join(logRoot,d.name));
  }
  if(!newest) throw new Error('no Kwon C++ log found'); log=newest.file;
}
const lines=fs.readFileSync(log,'utf8').split(/\r?\n/);
const starts=[]; const built=[]; const reused=new Map(); const requests=new Map(); let waits=0;
for(let i=0;i<lines.length;i++){
  const l=lines[i];
  if(l.includes('启动 clangd PID')) starts.push(i);
  if(l.includes('Still waiting for module lock')) waits++;
  let m=l.match(/Built module (.+?) to C:/); if(m){ (built[starts.length-1] ||= []).push(m[1]); }
  m=l.match(/Reusing (?:persistent )?module (.+?) from C:/); if(m){ const k=starts.length-1; const map=reused.get(k)||new Map(); map.set(m[1],(map.get(m[1])||0)+1); reused.set(k,map); }
  m=l.match(/reply:textDocument\/([^()]+)\(\d+\) (\d+) ms(.*)/); if(m){ const key=m[1]; const a=requests.get(key)||{count:0,cancelled:0,max:0,slow:0}; a.count++; if(m[3].includes('cancelled')) a.cancelled++; a.max=Math.max(a.max,+m[2]); if(+m[2]>=1000) a.slow++; requests.set(key,a); }
}
const allBuiltNames=[]; const processRows=[];
let prior=new Set();
for(let p=0;p<starts.length;p++){
  const names=built[p]||[]; const u=[...new Set(names)]; allBuiltNames.push(...u);
  const rmap=reused.get(p)||new Map(); const reusedNames=[...rmap.keys()];
  const prebuilt=reusedNames.filter(n=>prior.has(n));
  processRows.push({process:p+1,startLine:starts[p]+1,builtUnique:u.length,reusedUnique:reusedNames.length,reusedFromPriorProcesses:prebuilt.length,reusedWithoutBuild:reusedNames.filter(n=>!u.includes(n)).length});
  prior=new Set([...prior,...u]);
}
const modsDir=path.join(project,'.kwon','modules');
const cacheDirs=fs.existsSync(modsDir)?fs.readdirSync(modsDir,{withFileTypes:true}).filter(d=>d.isDirectory()&&/^[^-]+-[0-9A-Fa-f]{16}$/.test(d.name)).length:0;
const marker=path.join(project,'.kwon','toolchain','clang','23','.kwon-resource-sha256');
const stableSince=fs.existsSync(marker)?fs.statSync(marker).mtimeMs:0;
let stableCached=0;
if(fs.existsSync(modsDir)) for(const d of fs.readdirSync(modsDir,{withFileTypes:true})){ if(!d.isDirectory()||!/^[^-]+-[0-9A-Fa-f]{16}$/.test(d.name)) continue; const walkPcm=dir=>{ for(const e of fs.readdirSync(dir,{withFileTypes:true})){ const f=path.join(dir,e.name); if(e.isDirectory()){ if(walkPcm(f)) return true; } else if(e.name.endsWith('.pcm')&&fs.statSync(f).mtimeMs>=stableSince) return true; } return false; }; if(walkPcm(path.join(modsDir,d.name))) stableCached++; }
let compileDbModules=0;
const cdb=path.join(project,'out','build','default','compile_commands.json');
if(fs.existsSync(cdb)){ try{ const cmds=JSON.parse(fs.readFileSync(cdb,'utf8')); compileDbModules=new Set(cmds.map(c=>c.file).filter(f=>/\.(ixx|cppm)$/i.test(f))).size; }catch{} }
let projectModules=0;
const skip=/[\\/](?:out|\.kwon|\.git|third_party|node_modules)[\\/]/i;
function countModules(dir){ for(const e of fs.readdirSync(dir,{withFileTypes:true})){ const f=path.join(dir,e.name); if(skip.test(f+'/')) continue; if(e.isDirectory()) countModules(f); else if(/\.(?:ixx|cppm)$/i.test(e.name)) projectModules++; } }
countModules(project);
console.log(JSON.stringify({log,lines:lines.length,clangdStarts:starts.length,processRows,requests:Object.fromEntries(requests),lockWaits:waits,projectModules,compileDbModuleUnits:compileDbModules,cachedModuleSourceDirs:cacheDirs,stableCachedModuleDirs:stableCached,coverage:stableCached+'/'+(compileDbModules||projectModules)},null,2));