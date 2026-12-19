'use strict';
// Full VOC definition navigation audit compared against raw clangd AST results.
// The real extension provider is exercised; an audit sink captures clangd's
// raw AST candidates before plugin transforms and the final mapped result.
const fs=require('node:fs'),path=require('node:path'),Module=require('node:module');
const {adapter,exe,base}=require('./dev');
const root=process.env.KWON_VOC_ROOT || path.join(require('node:os').homedir(),'Desktop','mkvoc','code');
const rootsFile=path.resolve(__dirname,'../../tools/probes/source_roots.json');
const jobs=Number(process.argv[2]||4);const only=process.argv[3]||'';
const empty=()=>({dispose(){}});const events=obj=>new Proxy(obj,{get:(t,k)=>t[k]||(String(k).startsWith('onDid')?empty:undefined)});
const folder={name:'code',uri:{fsPath:root,scheme:'file',toString:()=>require('node:url').pathToFileURL(root).href}};
const vscode={workspace:events({workspaceFolders:[folder],isTrusted:true,textDocuments:[],getConfiguration:()=>({get:(k,d)=>d}),getWorkspaceFolder:u=>u.fsPath.toLowerCase().startsWith(root.toLowerCase())?folder:undefined,createFileSystemWatcher:()=>events(empty())}),window:events({}),languages:{},Uri:{file:p=>({fsPath:p,toString:()=>p})},commands:{},RelativePattern:class{constructor(base,pattern){this.base=base;this.pattern=pattern;}}};
const load=Module._load;Module._load=function(r,...a){if(r==='vscode')return vscode;return load.call(this,r,...a);};
const nav=require(path.join(adapter,'nativeNavigation'));const {loadProject}=require(path.join(adapter,'project'));
const out={text:'',append(s){this.text+=s;},appendLine(s){this.text+=s+'\n';}};
const context={subscriptions:[],asAbsolutePath:p=>exe};const token={isCancellationRequested:false,onCancellationRequested(){return {dispose(){}};}};
const norm=p=>path.resolve(p).replace(/\\/g,'/').toLowerCase();
const implExt=/\.(?:c|cc|cpp|cxx)$/i;
const crypto=require('node:crypto');const contentCache=new Map();
function contentId(p){const abs=path.resolve(p);let c=contentCache.get(abs);if(c)return c;try{const buf=fs.readFileSync(abs);c=crypto.createHash('sha256').update(buf).digest('hex');}catch{c='missing:'+norm(p);}contentCache.set(abs,c);return c;}
// Compare symbol targets by content hash + range: SDK files and source-alias mirrors
// are intentionally mapped by sourceLocations but hold identical source.
const keyHit=h=>contentId(h.path)+'|'+(h.range?.start?.line??-1)+'|'+(h.range?.start?.character??-1);
const fmt=h=>path.relative(root,h.path).replace(/\\/g,'/')+':'+(h.range.start.line+1)+':'+h.range.start.character;
const isUsingHit=h=>{try{const line=(fs.readFileSync(h.path,'utf8').split(/\r?\n/)[h.range.start.line]||'');return /^\s*using\s+(?:(?:typename|namespace)\s+)?[A-Za-z_]\w*(?:::\s*[A-Za-z_]\w*)*\s*;/.test(line);}catch{return false;}};
const waiters=new Map();
nav.setAuditSink(e=>{if(e.op!=='definition')return;const k=norm(e.file)+'|'+e.position.line+'|'+e.position.character;const arr=waiters.get(k);if(!arr)return;waiters.delete(k);for(const resolve of arr)resolve(e);});
(async()=>{
  const project=await loadProject(root,{buildDirectory:path.join(root,'out/build/default'),sourceRoots:[]});
  let files=[...new Set(project.commands.map(c=>c.file))].filter(f=>/\.(?:cpp|cc|ixx|cppm)$/i.test(f)&&norm(f).startsWith(norm(root)+'/')).sort();
  if(only)files=files.filter(f=>norm(f).endsWith('/'+only.toLowerCase()));
  if(!files.length)throw Error('no files selected');
  const docs=new Map();
  const docOf=file=>{if(docs.has(file))return docs.get(file);const text=fs.readFileSync(file,'utf8').replace(/^\uFEFF/,'');const lines=text.split(/\r?\n/);const doc={fileName:file,version:1,isClosed:false,isDirty:false,uri:{fsPath:file,scheme:'file',toString:()=>file},getText:()=>text,lineAt:n=>({text:lines[n]})};const d={doc,lines};docs.set(file,d);return d;};
  const query=nav.register(context,out,rootsFile);
  const started=Date.now();
  const readyBy=started+180000;
  while(!(out.text.includes('Project index: restored')&&out.text.includes('Background index idle'))){if(Date.now()>readyBy)throw Error('clangd index not ready for AST comparison');await new Promise(r=>setTimeout(r,250));}
  console.log('clangd index ready ms',Date.now()-started);const failures=[];let total=0,compared=0,rawEmpty=0,transforms=0,removedWithoutImpl=0,missingRawImpl=0,rawEmptyFinalNonEmpty=0,invalidFinal=0,errors=0,doneFiles=0,exactMatches=0,usingFoldOnly=0,astTargetDiffs=0;const diffSamples=[];
  const persistPartial=()=>{const report={partial:true,strict:true,files:files.length,doneFiles,totalSymbols:total,compared,exactMatches,usingFoldOnly,astTargetDiffs,rawEmpty,interfaceToImplTransforms:transforms,removedWithoutImpl,missingRawImpl,rawEmptyFinalNonEmpty,invalidFinal,failed:failures.length,elapsedMs:Date.now()-started,failures:failures.slice(0,200),diffSamples:diffSamples.slice(0,100)};const dir=path.join(base,'full-navigation-vs-ast');fs.mkdirSync(dir,{recursive:true});fs.writeFileSync(path.join(dir,'result.json'),JSON.stringify(report,null,2));};
  async function auditDefinition(file,pos){
    const k=norm(file)+'|'+pos.line+'|'+pos.character;
    const evPromise=new Promise(resolve=>{const arr=waiters.get(k)||[];arr.push(resolve);waiters.set(k,arr);});
    await query('definition',docOf(file).doc,pos,token);
    const ev=await Promise.race([evPromise,new Promise(r=>setTimeout(()=>r(null),100))]);waiters.delete(k);return ev;
  }
  async function auditFile(file){
    let rows;try{rows=await query('outline',docOf(file).doc,null,token);}catch(e){failures.push({kind:'outline-error',file:path.relative(root,file),error:String(e).slice(0,160)});errors++;return;}
    const flat=[];const walk=a=>{for(const s of a||[]){flat.push(s);if(s.children)walk(s.children);}};walk(rows);
    for(const sym of flat){const range=sym.selectionRange||sym.range;if(!range?.start)continue;const pos={line:range.start.line,character:range.start.character};total++;
      let ev;try{ev=await auditDefinition(file,pos);}catch(e){failures.push({kind:'query-error',file:path.relative(root,file),line:pos.line+1,name:sym.name,error:String(e).slice(0,120)});errors++;continue;}
      if(!ev)continue;compared++;
      const raw=ev.raw||[], final=ev.result||[];
      if(ev.module)continue;
      if(raw.length===0){rawEmpty++;if(final.length){rawEmptyFinalNonEmpty++;failures.push({kind:'raw-empty-final-nonempty',file:path.relative(root,file),line:pos.line+1,name:sym.name,raw:[],final:final.map(fmt)});}continue;}
      const rawKeys=new Set(raw.map(keyHit)), finalKeys=new Set(final.map(keyHit));
      const rawImpl=raw.filter(h=>implExt.test(h.path)), rawIf=raw.filter(h=>!implExt.test(h.path));
      const finalImpl=final.filter(h=>implExt.test(h.path));
      for(const h of rawImpl)if(!finalKeys.has(keyHit(h))){missingRawImpl++;failures.push({kind:'missing-raw-implementation',file:path.relative(root,file),line:pos.line+1,name:sym.name,raw:raw.map(fmt),final:final.map(fmt)});}
      const removedIf=rawIf.filter(h=>!finalKeys.has(keyHit(h)));
      if(removedIf.length){if(finalImpl.length)transforms++;else{removedWithoutImpl++;failures.push({kind:'removed-interface-without-impl',file:path.relative(root,file),line:pos.line+1,name:sym.name,raw:raw.map(fmt),final:final.map(fmt)});}}
      // Strict AST target-set comparison (after content-hash alias canonicalization).
      const added=final.filter(h=>!rawKeys.has(keyHit(h)));
      const removed=raw.filter(h=>!finalKeys.has(keyHit(h)));
      if(!added.length&&!removed.length){exactMatches++;}
      else if(!added.length&&removed.length&&removed.every(isUsingHit)){usingFoldOnly++;}
      else{astTargetDiffs++;if(diffSamples.length<100)diffSamples.push({file:path.relative(root,file).replace(/\\/g,'/'),line:pos.line+1,column:pos.character+1,symbol:sym.name,raw:raw.map(fmt),final:final.map(fmt),added:added.map(fmt),removed:removed.map(fmt)});}
      for(const h of finalImpl){if(rawKeys.has(keyHit(h)))continue;let ok=false;try{const t=fs.readFileSync(h.path,'utf8').split(/\r?\n/)[h.range.start.line]||'';const name=sym.name.replace(/\s*\(.*$/,'').split('::').pop();ok=new RegExp('(?:^|[^A-Za-z0-9_])'+name.replace(/[.*+?^$()|[\]\\]/g,'\\$&')+'(?:$|[^A-Za-z0-9_])').test(t);}catch{}if(!ok){invalidFinal++;failures.push({kind:'extra-cpp-target-name-mismatch',file:path.relative(root,file),line:pos.line+1,name:sym.name,hit:fmt(h),raw:raw.map(fmt),final:final.map(fmt)});}}
    }
  }
  try{
    let next=0;
    await Promise.all(Array.from({length:Math.min(jobs,files.length)},async()=>{for(;;){const i=next++;if(i>=files.length)return;await auditFile(files[i]);doneFiles++;if(doneFiles%60===0){console.log('progress',doneFiles+'/'+files.length,'symbols',compared,'failures',failures.length,'ms',Date.now()-started);persistPartial();}}}));
  }finally{for(const d of context.subscriptions)d.dispose?.();await new Promise(r=>setTimeout(r,800));Module._load=load;}
  const report={partial:false,strict:true,jobs,files:files.length,doneFiles,totalSymbols:total,compared,exactMatches,usingFoldOnly,astTargetDiffs,rawEmpty,rawEmptyFinalNonEmpty,interfaceToImplTransforms:transforms,removedWithoutImpl,missingRawImpl,invalidFinal,failed:failures.length,elapsedMs:Date.now()-started,failures:failures.slice(0,200),diffSamples:diffSamples.slice(0,100)};
  const dir=path.join(base,'full-navigation-vs-ast');fs.mkdirSync(dir,{recursive:true});fs.writeFileSync(path.join(dir,only?'result-single.json':'result.json'),JSON.stringify(report,null,2));fs.writeFileSync(path.join(dir,'provider.log'),out.text);
  console.log('FULL_AST_STRICT_SUMMARY',JSON.stringify({files:report.files,totalSymbols:report.totalSymbols,compared:report.compared,exactMatches:report.exactMatches,usingFoldOnly:report.usingFoldOnly,astTargetDiffs:report.astTargetDiffs,rawEmpty:report.rawEmpty,transforms:report.interfaceToImplTransforms,removedWithoutImpl:report.removedWithoutImpl,missingRawImpl:report.missingRawImpl,rawEmptyFinalNonEmpty:report.rawEmptyFinalNonEmpty,invalidFinal:report.invalidFinal,failed:report.failed,elapsedMs:report.elapsedMs}));
  if(failures.length)console.log('FAIL_KINDS',JSON.stringify([...new Set(failures.map(f=>f.kind))]));
  process.exitCode=failures.length?1:0;
})().catch(e=>{console.error(e.stack);process.exitCode=1;});