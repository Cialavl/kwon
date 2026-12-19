'use strict';
// Check preservation of raw clangd definition candidates at outline positions.
// The real extension provider is exercised; an audit sink captures clangd's
// raw candidates. Compare with the actual value returned after stale checks.
const fs=require('node:fs'),path=require('node:path'),Module=require('node:module');
const {adapter,exe,base}=require('./dev');
const root=path.resolve(process.env.KWON_VOC_ROOT || path.join(require('node:os').homedir(),'Desktop','mkvoc','code'));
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
const {positions,difference,checkCoverage,indexErrors,waitForIndex}=require('./auditChecks');
const dir=path.join(base,'full-navigation-vs-ast');
const suffix=only?'-single':'';
const report={partial:true,strict:true,jobs,files:0,doneFiles:0,totalSymbols:0,compared:0,
    exactMatches:0,astTargetDiffs:0,rawEmpty:0,failed:0,failures:[]};
const started=Date.now();
function fail(kind,details={}) {
    report.failed++;
    if (report.failures.length<200) report.failures.push({kind,...details});
}
function persist() {
    fs.mkdirSync(dir,{recursive:true});
    report.elapsedMs=Date.now()-started;
    fs.writeFileSync(path.join(dir,'result'+suffix+'.json'),JSON.stringify(report,null,2));
}
const id=(file,pos)=>norm(file)+'|'+pos.line+'|'+pos.character;
const eventsByPosition=new Map();
nav.setAuditSink(e=>{
    if (e.op==='definition') eventsByPosition.set(id(e.file,e.position),e);
});
async function auditFile(query,file) {
    const text=fs.readFileSync(file,'utf8').replace(/^\uFEFF/,'');
    const lines=text.split(/\r?\n/);
    const doc={fileName:file,languageId:'cpp',version:1,isClosed:false,isDirty:false,
        uri:{fsPath:file,scheme:'file',toString:()=>file},getText:()=>text,lineAt:n=>({text:lines[n]})};
    const source=path.relative(root,file);
    let rows;
    try { rows=positions(await query('outline',doc,null,token)); }
    catch (e) { fail('outline-error',{file:source,error:String(e)}); return; }
    for (const {name,pos} of rows) {
        report.totalSymbols++;
        const k=id(file,pos);
        const site={file:source,line:pos.line+1,column:pos.character+1,name};
        try {
            const returned=await query('definition',doc,pos,token);
            const event=eventsByPosition.get(k);
            if (event?.module) {
                // This suite requires a raw definition for every comparison.
                // Module graph routes are tested separately by navigationAudit.
                fail('no-ast-comparison-for-module',site);
                continue;
            }
            if (event && !event.raw?.length) report.rawEmpty++;
            if (event && Array.isArray(returned)) report.compared++;
            const error=difference(event,returned);
            if (error) {
                report.astTargetDiffs++;
                fail(error,{...site,raw:event?.raw,returned});
            } else report.exactMatches++;
        } catch (e) { fail('query-error',{...site,error:String(e)}); }
        finally { eventsByPosition.delete(k); }
    }
}
async function main() {
    if (!Number.isSafeInteger(jobs) || jobs<1) throw Error('invalid worker count');
    const project=await loadProject(root,{buildDirectory:path.join(root,'out/build/default'),sourceRoots:[]});
    let files=[...new Set(project.commands.map(c=>c.file))]
        .filter(f=>/\.(?:cpp|cc|ixx|cppm)$/i.test(f)&&norm(f).startsWith(norm(root)+'/')).sort();
    if (only) files=files.filter(f=>norm(f).endsWith('/'+only.replace(/\\/g,'/').toLowerCase()));
    if (!files.length) throw Error('no files selected');
    report.files=files.length;
    report.fingerprint=project.fingerprint;
    persist();
    const query=nav.register(context,out,rootsFile);
    await waitForIndex(out);
    let next=0;
    async function worker() {
        while (next<files.length) {
            await auditFile(query,files[next++]);
            if (++report.doneFiles%60===0) persist();
        }
    }
    await Promise.all(Array.from({length:Math.min(jobs,files.length)},worker));
    report.partial=false;
    if (!checkCoverage(report) && !report.failed) fail('incomplete-coverage');
}
main().catch(e=>fail('audit-error',{error:String(e.stack||e)})).finally(async()=>{
    nav.setAuditSink(null);
    for (const d of context.subscriptions) d.dispose?.();
    Module._load=load;
    for (const error of indexErrors(out.text)) fail('index-error',{error});
    persist();
    fs.writeFileSync(path.join(dir,'provider'+suffix+'.log'),out.text);
    console.log('FULL_AST_STRICT_SUMMARY',JSON.stringify({...report,failures:report.failures.slice(0,3)}));
    process.exitCode=report.partial || report.failed || !checkCoverage(report) ? 1 : 0;
});
