'use strict';
// Check graph routing directly, then query the extension's navigation adapter.
//  1. unambiguous module imports -> interface module declaration
//  2. gsv_caption call sites -> one verified declaration or definition
//  3. known collision regressions: Workbench class, annotation_ui::layout inline, voc.audio.wav import
const {indexErrors,waitForIndex}=require('./auditChecks');
const fs=require('node:fs'),path=require('node:path'),Module=require('node:module');
const {adapter,exe,base}=require('./dev');
const root=path.resolve(process.env.KWON_VOC_ROOT || path.join(require('node:os').homedir(),'Desktop','mkvoc','code'));
const rootsFile=path.resolve(__dirname,'../../tools/probes/source_roots.json');
const empty=()=>({dispose(){}});
const events=obj=>new Proxy(obj,{get:(t,k)=>t[k]||(String(k).startsWith('onDid')?empty:undefined)});
const folder={name:'code',uri:{fsPath:root,scheme:'file',toString:()=>require('node:url').pathToFileURL(root).href}};
const vscode={workspace:events({workspaceFolders:[folder],isTrusted:true,textDocuments:[],getConfiguration:()=>({get:(k,d)=>d}),getWorkspaceFolder:u=>u.fsPath.toLowerCase().startsWith(root.toLowerCase())?folder:undefined,createFileSystemWatcher:()=>events(empty())}),window:events({}),languages:{},Uri:{file:p=>({fsPath:p,toString:()=>p})},commands:{},RelativePattern:class{constructor(base,pattern){this.base=base;this.pattern=pattern;}}};
const load=Module._load;Module._load=function(r,...a){if(r==='vscode')return vscode;return load.call(this,r,...a);};
const nav=require(path.join(adapter,'nativeNavigation'));const {loadProject}=require(path.join(adapter,'project'));
const {expandRoots}=(()=>{const raw=JSON.parse(fs.readFileSync(rootsFile,'utf8').replace(/^\uFEFF/,''));const ex=s=>s.replace(/%([^%]+)%/g,(_,n)=>process.env[n]||(n==='USERPROFILE'?require('node:os').homedir():''));return {expandRoots:()=>Object.fromEntries(Object.entries(raw).map(([k,v])=>[ex(k),ex(v)]))};})();
const output={text:'',append(s){this.text+=s;},appendLine(s){this.text+=s+'\n';}};
const context={subscriptions:[],asAbsolutePath:p=>exe};
const token={isCancellationRequested:false,onCancellationRequested(){return {dispose(){}};}};
const norm=p=>path.resolve(p).replace(/\\/g,'/').toLowerCase();
const fmt=h=>path.relative(root,h.path).replace(/\\/g,'/')+':'+(h.range.start.line+1)+':'+h.range.start.character;
async function main(){
  const start=Date.now();
  const project=await loadProject(root,{buildDirectory:path.join(root,'out/build/default'),sourceRoots:Object.entries(expandRoots())});
  let failed=0,total=0;const failures=[];
  // Phase 1: all unambiguous project-graph import directives.
  const grouped=new Map();
  for(const [from,name,to] of project.targets.imports){if(!from||!name||!to||!fs.existsSync(from)||!fs.existsSync(to))continue;const k=from+'|'+name;if(!grouped.has(k))grouped.set(k,new Set());grouped.get(k).add(to);}
  const sources=new Map();let importChecked=0;
  for(const [k,targets] of grouped){if(targets.size!==1)continue;const [from,name]=k.split('|');const to=[...targets][0];
    let lines=sources.get(from);if(!lines){lines=fs.readFileSync(from,'utf8').replace(/^\uFEFF/,'').split(/\r?\n/);sources.set(from,lines);}
    const esc=name.replace(/[.*+?^$()|[\]\\]/g,'\\$&');const re=new RegExp('^\\s*(?:export\\s+)?import\\s+('+esc+')(?=\\s*;)');
    for(let li=0;li<lines.length;li++){const m=re.exec(lines[li]);if(!m)continue;total++;importChecked++;
      const targetLines=fs.readFileSync(to,'utf8').replace(/^\uFEFF/,'').split(/\r?\n/);let exp=null;for(let ti=0;ti<targetLines.length;ti++){const mm=new RegExp('\\bmodule\\s+'+esc+'(?![\\w.:])').exec(targetLines[ti]);if(mm){exp={line:ti,character:mm.index+mm[0].length-name.length};break;}}
      const hit=nav.moduleDefinition(project,{fileName:from,lineAt:n=>({text:lines[n]})},{line:li,character:m.index+m[0].length-name.length+1});
      const ok=hit&&norm(hit.path)===norm(to)&&exp&&hit.range.start.line===exp.line&&hit.range.start.character===exp.character;
      if(!ok){failed++;failures.push({phase:'import',file:path.relative(root,from),line:li+1,name,got:hit&&fmt(hit),expect:to+':'+(exp?.line+1)});}
    }
  }
  console.log('imports checked',importChecked,'failed',failed);
  // Provider for call-site phases
  const query=nav.register(context,output,rootsFile);
  await waitForIndex(output);
  console.log('clangd index ready ms',Date.now()-start, 'imports checked',importChecked);
  const docs=new Map();
  const docOf=file=>{if(docs.has(file))return docs.get(file);const text=fs.readFileSync(file,'utf8').replace(/^\uFEFF/,'');const lines=text.split(/\r?\n/);const doc={fileName:file,version:1,isClosed:false,isDirty:false,uri:{fsPath:file,scheme:'file',toString:()=>file},getText:()=>text,lineAt:n=>({text:lines[n]})};docs.set(file,{doc,lines,text});return docs.get(file);};
  const jump=async(op,file,line,word,offset=0)=>{const {doc,lines}=docOf(file);const col=lines[line].indexOf(word);if(col<0)throw Error('missing '+word+' at '+file+':'+(line+1));return await query(op,doc,{line,character:col+offset},token);};
  // Phase 2: count native declarations separately from concrete definitions.
  let declarations=0,definitions=0;
  const files=fs.readdirSync(root,{recursive:true,withFileTypes:true}).filter(d=>d.isFile()&&/\.(?:cpp|ixx|cppm)$/i.test(d.name)&&!/(?:^|[\\/])(?:out|\.kwon|build)(?:[\\/]|$)/i.test(path.join(d.parentPath||'',d.name))).map(d=>path.join(d.parentPath||'',d.name));
  const callSites=[];
  for(const f of files){const lines=fs.readFileSync(f,'utf8').split(/\r?\n/);for(let i=0;i<lines.length;i++){const line=lines[i];if(/^\s*#include/.test(line))continue;if(/^\s*(?:const\s+char\s*\*|std::string)\s*(?:[A-Za-z_]\w*::)*gsv_caption\s*\(/.test(line))continue;const re=/\bgsv_caption\s*\(/g;let m;while((m=re.exec(line))){if(/\/\//.test(line.slice(0,m.index)))continue;callSites.push({file:f,line:i,col:m.index+2});}}}
  let callsChecked=0;
  for(const site of callSites){const {doc}=docOf(site.file);let hits=[];try{hits=await query('definition',doc,{line:site.line,character:site.col},token);}catch(e){}
    total++;callsChecked++;
    // Expected target family is derived from the qualified spelling / source family,
    // never from the returned suffix alone. Cross-target definitions may legitimately
    // remain at clangd's native declaration when the plugin cannot prove identity.
    const rel=path.relative(root,site.file).replace(/\\/g,'/');
    const srcLine=fs.readFileSync(site.file,'utf8').split(/\r?\n/)[site.line];
    const lineOf=(file,needle)=>{const ls=fs.readFileSync(path.join(root,file),'utf8').split(/\r?\n/);const i=ls.findIndex(l=>l.includes(needle));return {file,line:i,char:ls[i].indexOf('gsv_caption')};};
    const srcText=fs.readFileSync(site.file,'utf8');
    let family;
    if(srcLine.includes('gsv::i18n::')) family='i18n';
    else if(srcText.includes('voc.compute.gsv.synthesis_service')||rel==='backend/compute/gsv/synthesis_service.ixx'||rel.includes('gsv_weight_catalog')||rel.includes('/gsv/synthesis_session.cpp')) family='synthesis';
    else if(srcText.includes('voc.training.service')||/^backend\/(?:training|inference\/service\/training|workflows\/workshop)\//.test(rel)) family='training';
    else if(srcText.includes('voc.inference.service.gsv')) family='synthesis';
    else family='i18n';
    const i18nDef=lineOf('backend/models/torch/gsv/common/src/core/gsv_i18n.cpp','const char* gsv_caption');
    const trainDef=lineOf('backend/inference/service/training/training_job.cpp','const char* gsv_caption');
    const synthDef=lineOf('backend/inference/service/inference/gsv/synthesis_session.cpp','std::string gsv_caption');
    const i18nDecl=lineOf('backend/compute/gsv/contracts/gsv_service_api.ixx','const char* gsv_caption');
    const trainDecl=lineOf('backend/inference/service/training/service_api.ixx','const char* gsv_caption');
    const synthDecl=lineOf('backend/compute/gsv/synthesis_service.ixx','std::string gsv_caption');
    const allowed=family==='i18n'?[i18nDef,i18nDecl]:family==='training'?[trainDef,trainDecl]:[synthDef,synthDecl];
    const same=(h,e)=>norm(h.path)===norm(path.join(root,e.file))&&h.range.start.line===e.line&&h.range.start.character===e.char;
    const ok=Array.isArray(hits)&&hits.length===1&&allowed.some(e=>same(hits[0],e));
    if(ok){ if(same(hits[0],allowed[0])) definitions++; else declarations++; }
    if(!ok){failed++;failures.push({phase:'gsv_caption-call',family,file:rel,line:site.line+1,got:(hits||[]).map(fmt),allowed:allowed.map(e=>e.file+':'+(e.line+1)+':'+e.char)});}
  }
  console.log('gsv_caption usage sites checked',callsChecked,'failed',failed);
  // Phase 3: known collision regressions through real provider with explicit targets.
  const expectedAt=(rel,needle,symbol)=>{const lines=fs.readFileSync(path.join(root,rel),'utf8').split(/\r?\n/);const i=lines.findIndex(l=>l.includes(needle));if(i<0)throw Error('missing '+needle+' in '+rel);return {line:i,character:lines[i].indexOf(symbol)};};
  const wbDoc=expectedAt('app/gui/windows/main_window.ixx','class Workbench','Workbench');
  const annDoc=expectedAt('app/gui/windows/annotation_layout.ixx','auto layout() {','layout');
  const annCallLines=fs.readFileSync(path.join(root,'app/gui/windows/annotation_window.cpp'),'utf8').split(/\r?\n/);const annCallLine=annCallLines.findIndex(l=>l.includes('annotation_ui::layout'));const annCallChar=annCallLines[annCallLine].lastIndexOf('layout');
  const checks=[
    ['Workbench class', 'app/gui/windows/main_window.cpp', 23, 5, 'app/gui/windows/main_window.ixx', wbDoc],
    ['Workbench template arg', 'app/gui/windows/main_window.cpp', 23, 34, 'app/gui/windows/main_window.ixx', wbDoc],
    ['annotation inline layout', 'app/gui/windows/annotation_window.cpp', annCallLine, annCallChar, 'app/gui/windows/annotation_layout.ixx', annDoc],
  ];
  for(const [label,rel,line,character,expRel,expPos] of checks){const file=path.join(root,rel);let hits=[];try{hits=await query('definition',docOf(file).doc,{line,character},token);}catch(e){}total++;const ok=hits.length===1&&norm(hits[0].path)===norm(path.join(root,expRel))&&hits[0].range.start.line===expPos.line&&hits[0].range.start.character===expPos.character;if(!ok){failed++;failures.push({phase:label,file:rel,line:line+1,character,got:(hits||[]).map(fmt),expect:expRel+':'+(expPos.line+1)+':'+expPos.character});}else console.log('case',label,'->',fmt(hits[0]));}
  // import voc.audio.wav every segment via provider
  for(const colOffset of [0,2,4,6,8]){const file=path.join(root,'backend/audio/codec/wav_io.cpp');let hits=[];try{hits=await query('definition',docOf(file).doc,{line:2,character:8+colOffset},token);}catch(e){}total++;const ok=hits.length===1&&/wav\.ixx$/i.test(hits[0].path)&&hits[0].range.start.line===0;if(!ok){failed++;failures.push({phase:'import voc.audio.wav',colOffset,got:(hits||[]).map(fmt)});}}
  const errors=indexErrors(output.text);
  if(!importChecked || !callsChecked || total!==importChecked+callsChecked+8)
    errors.push('missing required navigation samples');
  const report={ok:!failed && !errors.length,total,passed:total-failed,failed,importChecked,callsChecked,definitions,declarations,
    fingerprint:project.fingerprint,errors,failures};
  fs.mkdirSync(path.join(base,'navigation-audit'),{recursive:true});fs.writeFileSync(path.join(base,'navigation-audit','result.json'),JSON.stringify(report,null,2));
  console.log('SUMMARY',JSON.stringify({total,passed:total-failed,failed,importChecked,callsChecked}));
  if(failures.length)console.log('FAILURES',JSON.stringify(failures.slice(0,20),null,2));
  fs.writeFileSync(path.join(base,'navigation-audit','provider.log'),output.text);
  if(errors.length)console.error('AUDIT ERRORS',errors);
  process.exitCode=failed || errors.length ? 1 : 0;
}
main().catch(e=>{console.error(e.stack);process.exitCode=1;}).finally(()=>{
  for(const d of context.subscriptions)d.dispose?.();
  Module._load=load;
});
