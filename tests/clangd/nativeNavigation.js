'use strict';
// End-to-end native navigation checks against the live mkvoc project.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const Module=require('node:module');
const {adapter,exe,base,selectCommands}=require('./dev');
const {indexErrors}=require('./auditChecks');
const root=path.resolve(process.argv[2] || path.resolve(__dirname,'../../../mkvoc/code'));
assert.ok(fs.existsSync(path.join(root,'app','main.cpp')),'live project missing '+root);
if (process.argv.includes('--focused')) {
    process.env.KWON_DEV_ROOT=path.join(base,'focused-navigation');
    fs.mkdirSync(process.env.KWON_DEV_ROOT,{recursive:true});
    const projects=require(path.join(adapter,'project'));
    const loadProject=projects.loadProject;
    projects.loadProject=async (...args)=>{
        const p=await loadProject(...args);
        const files=['app/main.cpp','app/cli/entry.cpp','app/gui/testing/startup_hooks.cpp',
            'app/gui/application.cpp'].map(f=>path.join(root,f));
        const commands=selectCommands(p,files);
        console.log('Focused navigation',commands.length,'of',p.commands.length,'commands');
        return {...p,commands};
    };
}
const empty=()=>({dispose(){}});
const events=obj=>new Proxy(obj,{get:(t,k)=>t[k] || (String(k).startsWith('onDid')?empty:undefined)});
const folder={name:'code',uri:{fsPath:root,scheme:'file',toString:()=>require('node:url').pathToFileURL(root).href}};
const vscode={workspace:events({
    workspaceFolders:[folder],isTrusted:true,textDocuments:[],
    getConfiguration:()=>({get:(k,d)=>d}),
    getWorkspaceFolder:u=>u.fsPath.toLowerCase().startsWith(root.toLowerCase())?folder:undefined,
    createFileSystemWatcher:()=>events(empty())
}),window:events({}),languages:{},Uri:{file:p=>({fsPath:p,toString:()=>p})},commands:{},RelativePattern:class{constructor(base,pattern){this.base=base;this.pattern=pattern;}}};
const load=Module._load;
Module._load=function(request,...args){if(request==='vscode')return vscode;return load.call(this,request,...args);};
const {register}=require(path.join(adapter,'nativeNavigation'));
const output={text:'',append(s){this.text+=s;},appendLine(s){this.text+=s+'\n';}};
const context={subscriptions:[],asAbsolutePath:p=>exe};
const token={isCancellationRequested:false,onCancellationRequested(){return {dispose(){}};}};
const query=register(context,output,path.join(root,'missing-roots.json'));
const docOf=(rel)=>{const file=path.join(root,rel),text=fs.readFileSync(file,'utf8').replace(/^\uFEFF/,'');const lines=text.split(/\r?\n/);return {fileName:file,version:1,isClosed:false,isDirty:false,uri:{fsPath:file,scheme:'file',toString:()=>file},getText:()=>text,lineAt:n=>({text:lines[n]})};};
const at=(doc,line,word)=>{const t=doc.lineAt(line-1).text;return {line:line-1,character:t.indexOf(word)};};
const show=hits=>(hits||[]).map(h=>path.relative(root,h.path).replace(/\\/g,'/')+':'+(h.range.start.line+1));
(async()=>{try{
 // Navigation queries are meaningful only after clangd's background index is
 // restored/settled; otherwise AST-only early results may differ.
 const readyUntil=Date.now()+420000;
 while(!(output.text.includes('Project index: restored')&&output.text.includes('Background index idle'))){
   if(Date.now()>readyUntil) throw Error('clangd index not ready');
   await new Promise(r=>setTimeout(r,250));
 }
 assert.deepEqual(indexErrors(output.text),[]);
 const main=docOf('app/main.cpp'),ixx=docOf('app/cli/entry.ixx');
 const def=await query('definition',main,at(main,48,'voc_cli_main'),token); console.log('definition call ->',show(def));
 assert.deepEqual(show(def),['app/cli/entry.cpp:100']);
 const impl=await query('implementation',main,at(main,48,'voc_cli_main'),token); console.log('implementation call ->',show(impl));
 assert.deepEqual(show(impl),['app/cli/entry.cpp:100']);
 const decl=await query('declaration',main,at(main,48,'voc_cli_main'),token); console.log('declaration call ->',show(decl));
 assert.deepEqual(show(decl),['app/cli/entry.ixx:5']);
 const impl2=await query('implementation',ixx,at(ixx,5,'voc_cli_main'),token); console.log('implementation ixx ->',show(impl2));
 assert.deepEqual(show(impl2),['app/cli/entry.cpp:100']);
 const refs=await query('references',main,at(main,48,'voc_cli_main'),token); console.log('references call ->',show(refs));
 assert.ok(show(refs).includes('app/cli/entry.ixx:5'));
 assert.ok(show(refs).includes('app/main.cpp:48'));
 const uses=await query('usages',main,at(main,48,'voc_cli_main'),token); console.log('usages call ->',show(uses));
 assert.ok(show(uses).includes('app/main.cpp:48'));
 const forReal=await query('definition',main,at(main,51,'run_realtime_check'),token); console.log('definition realtime ->',show(forReal));
 assert.deepEqual(show(forReal),['app/gui/testing/startup_hooks.cpp:14']);
 const forDesktop=await query('implementation',main,at(main,52,'run_desktop'),token); console.log('implementation desktop ->',show(forDesktop));
 assert.deepEqual(show(forDesktop),['app/gui/application.cpp:24']);
 console.log('PASS native navigation: definition, implementation, declaration and call-site references/usages');
}catch(e){console.error(e);process.exitCode=1;}finally{
 if(process.env.KWON_NAV_LOG) fs.writeFileSync(process.env.KWON_NAV_LOG,output.text);
 for(const d of context.subscriptions)d.dispose?.();
 await new Promise(r=>setTimeout(r,800));
 Module._load=load;process.exit(process.exitCode||0);
}})();
