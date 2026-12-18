'use strict';
// Real extension registrations and clangd over stdio. Only VS Code's UI is stubbed.
const assert=require('node:assert/strict');
const fs=require('node:fs'), path=require('node:path'), cp=require('node:child_process');
const {pathToFileURL}=require('node:url');
const Module=require('node:module');
const {adapter,exe,base}=require('./dev');
const root=fs.mkdtempSync(path.join(base,'editor-'));
const project=path.join(root,'project'), file=path.join(project,'example.cpp');
fs.mkdirSync(project);
const text=`struct Box { int width; };
int read(Box input);
int read(Box input) { return input.width; }
int main() { Box box{}; return read(box); }
`;
fs.writeFileSync(file,text);
fs.writeFileSync(path.join(project,'compile_commands.json'),JSON.stringify([
    {directory:project,file,arguments:['clang++','-std=c++23',file]}]));
const uri=fsPath=>({fsPath,scheme:'file',toString:()=>pathToFileURL(fsPath).href});
const folder={name:'dev',uri:uri(project)};
const doc={fileName:file,languageId:'cpp',uri:uri(file),version:1,isDirty:false,getText:()=>text,
    offsetAt:p=>text.split('\n').slice(0,p.line).join('\n').length+p.character};
const providers={},commands=new Map(),children=[];
const empty=()=>({dispose(){}});
const events=obj=>new Proxy(obj,{get:(t,k)=>t[k] || (String(k).startsWith('onDid')?empty:undefined)});
const log=s=>fs.appendFileSync(path.join(root,'clangd.log'),s);
const workspace=events({
    workspaceFolders:[folder],isTrusted:true,textDocuments:[doc],
    getConfiguration:()=>({get:(k,d)=>d}),
    getWorkspaceFolder:u=>u.fsPath.startsWith(project)?folder:undefined,
    createFileSystemWatcher:()=>events(empty())
});
const vscode={
    workspace,extensions:{getExtension:()=>undefined},Uri:{file:uri},ExtensionMode:{Production:1,Test:3},RelativePattern:class {},
    ThemeColor:class {},DecorationRangeBehavior:{},EventEmitter:class {dispose(){}},
    window:events({visibleTextEditors:[],createTextEditorDecorationType:empty,
        createOutputChannel:()=>({...empty(),append:log,appendLine:s=>log(s+'\n')})}),
    commands:{registerCommand:(k,v)=>{commands.set(k,v);return empty();}},
    languages:new Proxy({match:()=>1,createDiagnosticCollection:empty},{
        get:(o,k)=>o[k] || ((selector,provider)=>{Object.assign(providers,provider);return empty();})}),
    Range:class {constructor(l,c,e,f){this.start={line:l,character:c};this.end={line:e,character:f};}},
    Location:class {constructor(uri,range){Object.assign(this,{uri,range});}},
    DocumentSymbol:class {constructor(name,detail,kind,range,selectionRange){
        Object.assign(this,{name,detail,kind,range,selectionRange});}},
    SemanticTokensLegend:class {},SemanticTokens:class {constructor(data){this.data=data;}},
    Hover:class {constructor(contents,range){Object.assign(this,{contents,range});}},
    MarkdownString:class {appendText(t){this.value=t;} appendMarkdown(t){this.value=t;}},
    CompletionItemKind:{Field:4},CompletionItem:class {constructor(label,kind){Object.assign(this,{label,kind});}},
    CompletionList:class {constructor(items){this.items=items;}},SnippetString:class {constructor(value){this.value=value;}},
    TextEdit:{replace:(range,text)=>({range,text})}
};
const load=Module._load, spawn=cp.spawn;
function activate(){
    const context={subscriptions:[],extensionMode:vscode.ExtensionMode.Production,
        globalStorageUri:uri(path.join(root,'storage')),extension:{packageJSON:require(path.join(adapter,'package.json'))},
        asAbsolutePath:relative=>{assert.equal(relative,'native/bin/clangd.exe');return exe;}};
    Module._load=function(id,...args){
        if (id==='vscode') return vscode;
        if (id==='./background') return {register(){}};
        if (id==='./navigationTabs') return {arrangeTabs:()=>({expect:(d,r)=>r})};
        return load.call(this,id,...args);
    };
    cp.spawn=(program,...args)=>{
        assert.equal(path.resolve(program),exe,'unexpected process (including Python)');
        // Module cache keys include the compile command's resource-dir: it must
        // be the project-stable copy, not the versioned VSIX installation path.
        assert.ok((args[0] || []).includes('--resource-dir='+path.join(project,'.kwon','toolchain','clang','23-p1467')),
            'clangd must use project-stable resource-dir');
        assert.ok((args[0] || []).includes('--background-index-priority=background'),
            'background indexing must run at background priority');
        assert.ok((args[0] || []).includes('-j=6'),'foreground AST worker pool must allow cold builds to run concurrently');
        const child=spawn(program,...args);
        children.push(child);
        return child;
    };
    const ext=require(path.join(adapter,'extension'));
    ext.activate(context);
    return ()=>{ext.deactivate();for (const d of context.subscriptions) d.dispose?.();};
}
async function run(){
    console.log(root);
    const dispose=activate();
    const token={isCancellationRequested:false,onCancellationRequested:empty};
    const pos=(line,word,offset=1)=>({line,character:text.split('\n')[line].indexOf(word)+offset});
    const call=pos(3,'read'), value=pos(3,'box');
    try {
        const outline=await providers.provideDocumentSymbols(doc,token);
        assert.ok(outline?.some(s=>s.name==='Box' && s.children.some(c=>c.name==='width')));
        const h=await providers.provideHover(doc,value,token);
        assert.match(h.contents.value,/Box/);
        assert.equal(h.contents.isTrusted,false);
        const colors=await providers.provideDocumentSemanticTokens(doc,token);
        assert.ok(colors.data instanceof Uint32Array && colors.data.length>10 && colors.data.length%5===0);
        const type=await providers.provideTypeDefinition(doc,value,token);
        assert.equal(type[0].range.start.line,0);
        const refs=await providers.provideReferences(doc,value,{includeDeclaration:true},token);
        const uses=await providers.provideReferences(doc,value,{includeDeclaration:false},token);
        assert.equal(refs.length,2);assert.equal(uses.length,1);
        const items=await providers.provideCompletionItems(doc,pos(2,'.'),token);
        assert.ok(items.items.some(i=>i.label.includes('width') && i.kind===4));
        const def=await providers.provideDefinition(doc,call,token);
        const decl=await providers.provideDeclaration(doc,call,token);
        const impl=await providers.provideImplementation(doc,call,token);
        assert.equal(decl[0].range.start.line,1);
        assert.equal(def[0].range.start.line,2);
        assert.equal(impl[0].range.start.line,2);
        assert.equal(await providers.provideHover(doc,value,{isCancellationRequested:true}),undefined);
        const external={...doc,uri:uri(path.join(root,'orphan.cpp')),fileName:path.join(root,'orphan.cpp')};
        assert.equal(await providers.provideDefinition(external,call,token),undefined);
        assert.equal(await providers.provideImplementation(external,call,token),undefined);
        assert.equal(children.length,1);
        assert.equal(require(path.join(adapter,'package.json')).name,'kwon-cpp-ifc');
        assert.ok(fs.existsSync(path.join(project,'.kwon/index')));
        console.log('PASS dev stdio, 9 native providers, cancellation, 1 clangd, 0 Python');
    } finally {
        dispose();Module._load=load;cp.spawn=spawn;
        await Promise.all(children.map(p=>p.exitCode!==null || p.signalCode ?
            Promise.resolve() : new Promise(resolve=>p.once('close',resolve))));
    }
}

// Reopening a clean TU with one owning target defers its AST. Each feature
// must work as the first request, without a prior navigation or fake edit.
async function firstRead() {
    const {Clangd,key}=require(path.join(adapter,'clangd'));
    const directory=path.join(root,'dev-index');
    fs.mkdirSync(directory);
    const commands=JSON.parse(fs.readFileSync(path.join(project,'compile_commands.json'),'utf8'));
    const targets={targets:[{id:'dev',files:[file],dependencies:[]}],imports:[]};
    const projectOptions={root:project,directory,commands,targets,fingerprint:'editor-fixture'};
    const client=new Clangd(exe,projectOptions,log);
    try {
        await client.ready;
        await client.request('sync',null);
        const line=text.split('\n');
        for(const op of ['outline','type','hover','references','tokens','complete']){
            client.update(file,1,text);
            const position=op==='complete' ? {line:2,character:line[2].indexOf('.')+1} :
                {line:3,character:line[3].indexOf('box')+1};
            const result=await client.query(op,file,1,position);
            if (op==='hover') assert.match(result.contents.value,/Box/);
            else if (op==='complete') assert.ok((result.items || result).some(i=>i.label.includes('width')));
            else assert.ok(result.length,op);
            client.close(file);
        }
        console.log('PASS six first reads from an indexed document');
    } finally {client.dispose();await client.exited;}
    // A fresh client/process must answer Outline from the disk cache without
    // issuing an LSP request for the unchanged snapshot.
    const restarted=new Clangd(exe,projectOptions,log);
    try {
        await restarted.ready;
        restarted.update(file,1,text,false);
        const cached=await restarted.query('outline',file,1,null,{isCancellationRequested:false,onCancellationRequested:empty});
        assert.ok(cached.some(s=>s.name==='Box'&&s.children.some(c=>c.name==='width')));
        assert.equal(restarted.pending.size,0,'disk outline cache must avoid an LSP request');
        const tokens=await restarted.query('tokens',file,1,null,{isCancellationRequested:false,onCancellationRequested:empty});
        assert.ok(tokens instanceof Uint32Array && tokens.length>10 && tokens.length%5===0);
        assert.equal(restarted.pending.size,0,'disk token cache must avoid an LSP request');
        console.log('PASS persistent outline and token disk cache across client restart');
    } finally {restarted.dispose();await restarted.exited;}
}
// Exercise the editor's cancellation contract without waiting on a slow machine.
async function lifecycle() {
    const {mock}=require('node:test');
    const {Clangd,key}=require(path.join(adapter,'clangd'));
    const messages=[];
    const client=Object.assign(Object.create(Clangd.prototype),{
        sequence:0,revision:0,pending:new Map(),documents:new Map(),send:m=>messages.push(m)
    });
    const header=path.join(project,'other.hpp');
    const token={isCancellationRequested:false,onCancellationRequested:empty};
    const query=()=>client.query('outline',file,1,null,token);
    const reply=()=>client.pending.get(client.sequence)(null,[{name:'Box'}]);
    mock.timers.enable({apis:['setTimeout']});
    try {
        client.update(file,1,text,false);
        const slow=query();
        client.update(header,1,'int x;',false);
        client.close(header);
        mock.timers.tick(60000);
        assert.equal(client.pending.size,1,'cold preamble must not expire a live editor request');
        reply();
        assert.equal((await slow)[0].name,'Box');
        const next=await query();
        assert.equal(next[0].name,'Box','unchanged clean outline is reused from result cache');
        client.cache.clear(); // continue lifecycle assertions that require a fresh LSP request
        const changes=()=>messages.filter(m=>m.method==='textDocument/didChange');
        assert.equal(changes().length,0,'clean tabs must not invalidate other drafts');

        const closed=query();
        const closedID=client.sequence;
        client.close(file);
        client.update(file,1,text,false);
        assert.ok(!client.pending.has(closedID),'cancel the closed snapshot immediately');
        const late=JSON.stringify({id:closedID,result:[{name:'old'}]});
        client.buffer=Buffer.alloc(0);
        client.receive(Buffer.from('Content-Length: '+late.length+'\r\n\r\n'+late));
        await assert.rejects(closed,/stale document/);
        client.update(header,1,'int x;',false);
        client.update(header,2,'int renamed;',true);
        const current=query();
        assert.ok(changes().at(-1).params.forceRebuild,'unsaved dependency');
        reply();
        await current;
        client.close(header);
        const restored=query();
        assert.ok(changes().at(-1).params.forceRebuild,'discarded dependency');
        assert.equal(changes().length,3);
        reply();
        await restored;
        client.cache.clear(); // shared-cancellation assertions need a live request

        let cancel;
        const pending=client.query('hover',file,1,{line:0,character:8},{
            onCancellationRequested(fn){cancel=fn;return empty();}
        });
        cancel();
        await assert.rejects(pending,/cancelled/);
        assert.equal(messages.at(-1).method,'$/cancelRequest');
        assert.equal(client.pending.size,0);

        const first=client.query('outline',file,1,null,{
            onCancellationRequested(fn){cancel=fn;return empty();}
        });
        const sharedID=client.sequence;
        const second=query();
        assert.equal(client.sequence,sharedID);
        cancel();
        await assert.rejects(first,/cancelled/);
        assert.ok(client.pending.has(sharedID));
        reply();
        assert.equal((await second)[0].name,'Box');

        const old=client.query('hover',file,1,{line:0,character:8},token);
        const latest=client.query('hover',file,1,{line:0,character:9},token);
        await assert.rejects(old,/cancelled/);
        assert.equal(client.pending.size,1);
        reply();
        await latest;
        const distinct=[8,9].map(character=>client.query('definition',file,1,{line:0,character},token));
        assert.equal(client.pending.size,2);
        for (const finish of client.pending.values()) finish(null,[]);
        await Promise.all(distinct);
        console.log('PASS shared outline, individual cancellation, latest hover, independent jumps');
        const count=m=>messages.filter(x=>x.method===m).length;
        client.cache.clear(); // timeout assertion needs an uncached request
        const script=client.query('outline',file,1,null);
        mock.timers.tick(15001);
        await assert.rejects(script,/timed out/);
        const closesBefore=count('textDocument/didClose'), opensBefore=count('textDocument/didOpen');
        client.release(file,false);
        assert.ok(client.retained.has(key(file)),'clean close keeps retained snapshot');
        assert.equal(count('textDocument/didClose'),closesBefore,'clean close must not send didClose');
        client.update(file,1,text,false);
        assert.ok(!client.retained.has(key(file)),'reopen clears retained flag');
        assert.equal(count('textDocument/didClose'),closesBefore,'reopen reuses snapshot');
        assert.equal(count('textDocument/didOpen'),opensBefore,'reopen must not send didOpen');
        client.cache ??= new Map();
        client.cache.clear();
        client.cache.set('outline\0'+key(file)+'\0'+1,{revision:client.revision,value:[{name:'CachedBox'}]});
        client.release(file,false);
        client.update(file,1,text,false);
        const pendingBefore=client.pending.size;
        const cached=await client.query('outline',file,1,null,token);
        assert.equal(cached[0].name,'CachedBox','reopen outline comes from extension cache');
        assert.equal(client.pending.size,pendingBefore,'cache hit must not issue LSP request');
        const cachedHover=await client.query('hover',file,1,{line:0,character:9},token);
        assert.equal(cachedHover[0].name,'Box','reopened hover result reuses position cache');
        assert.equal(client.pending.size,pendingBefore,'hover cache hit must not issue LSP request');
        client.update(file,2,text+'\n// edit',true);
        const editing=client.query('outline',file,2,null,token);
        assert.equal(client.pending.size,pendingBefore+1,'dirty edit must bypass clean result cache');
        client.pending.get(client.sequence)(null,[{name:'EditedBox'}]);
        assert.equal((await editing)[0].name,'EditedBox');
        console.log('PASS delayed response, clean tabs, dirty dependencies, close/reopen, sticky snapshot, cached outline, cache invalidation and cancellation');
    } finally {mock.timers.reset();}
}
run().then(firstRead).then(lifecycle).catch(e=>{console.error(e);process.exitCode=1;});
