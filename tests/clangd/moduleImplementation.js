'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const Module=require('node:module');
const {adapter,base}=require('./dev');
const load=Module._load;
Module._load=function(request,...args){if(request==='vscode')return {workspace:{},window:{},languages:{},commands:{}};return load.call(this,request,...args);};
const {definitionsIn,symbolAt,findModuleDefinitions,typeInterfaceHit,interfaceHitHasBody,navigationHits,moduleDefinition,isSelfHit}=require(path.join(adapter,'nativeNavigation'));

const root=fs.mkdtempSync(path.join(base,'module-implementation-'));
const file=(name,text)=>{const f=path.join(root,name);fs.writeFileSync(f,text);return f;};
const api=file('api.ixx','export module demo.api;\nimport std;\nexport int exported_fn(int);\nexport inline int inline_fn() { return 1; }\n');
const impl=file('api.cpp','module demo.api;\nimport std;\nint exported_fn(int);\nint helper() { return exported_fn(1); }\nint exported_fn(int x) { return x + 1; }\nint guarded() try { return 2; } catch (...) { return 0; }\n');
const main=file('main.cpp','import demo.api;\nint main() { return exported_fn(1) + inline_fn(); }\n');
const project={targets:{targets:[{id:'demo',files:[api,impl,main]}]}};
const doc=(f)=>{const lines=fs.readFileSync(f,'utf8').split(/\r?\n/);return {fileName:f,lineAt(n){return {text:lines[n]};}};};
const cache=new Map(),logs=[];
const at=(f,line,word)=>{const lines=fs.readFileSync(f,'utf8').split(/\r?\n/);return {line,character:lines[line].indexOf(word)};};
// Declaration in the module interface -> source definition in its implementation unit.
let hits=findModuleDefinitions(project,doc(api),at(api,2,'exported_fn'),[{path:api}],cache,s=>logs.push(s));
assert.equal(hits.length,1);
assert.equal(path.basename(hits[0].path),'api.cpp');
assert.equal(hits[0].range.start.line,4);
assert.equal(hits[0].range.start.character,4);
// Call site in a consumer -> same implementation definition (Ctrl+click/F12 fallback).
hits=findModuleDefinitions(project,doc(main),at(main,1,'exported_fn'),[{path:api}],cache,s=>logs.push(s));
assert.equal(hits.length,1);
assert.equal(path.basename(hits[0].path),'api.cpp');
assert.equal(hits[0].range.start.line,4);
// try-function definition is recognized; constructor/call/declaration are not.
hits=findModuleDefinitions(project,doc(api),at(api,2,'exported_fn'),[{path:api}],cache,s=>logs.push(s));
assert.equal(hits.length,1);
assert.ok(logs.some(x=>x.includes('api.cpp:5')));
const guardedDoc={fileName:api,lineAt:()=>({text:'int guarded();'})};
hits=findModuleDefinitions(project,guardedDoc,{line:0,character:5},[{path:api}],cache,s=>logs.push(s));
assert.equal(hits.length,1);
assert.equal(hits[0].range.start.line,5);
// Inline-only interface symbol has no .cpp implementation: leave clangd result intact.
hits=findModuleDefinitions(project,doc(api),at(api,3,'inline_fn'),[{path:api}],cache,s=>logs.push(s));
assert.deepEqual(hits,[]);
// A file outside targets owning the interface must not be searched.
hits=findModuleDefinitions({targets:{targets:[{id:'other',files:[main]}]}},doc(api),at(api,2,'exported_fn'),[{path:api}],cache,s=>logs.push(s));
assert.deepEqual(hits,[]);
console.log('PASS module interface implementation fallback: declaration, call site, try-function, inline-only and target boundary');
// A class definition in an interface is final: Go to Definition must keep the
// class, not fall through to the same-named destructor/constructor in a .cpp.
const classApi=file('wb.ixx','export module demo.wb;\nimport std;\nexport class Workbench {\npublic:\n    ~Workbench();\n    void attach();\n};\n');
const classImpl=file('wb.cpp','module demo.wb;\nWorkbench::~Workbench() {}\nvoid Workbench::attach() {}\n');
const wbProject={targets:{targets:[{id:'wb',files:[classApi,classImpl]}]}};
const wbDoc=doc(classImpl), wbHits=[{path:classApi,range:{start:{line:2,character:13}}}];
assert.equal(typeInterfaceHit(wbHits),true);
assert.deepEqual(findModuleDefinitions(wbProject,wbDoc,at(classImpl,1,'Workbench'),[{path:classApi}],new Map(),()=>{},wbHits),[]);
assert.deepEqual(definitionsIn(fs.readFileSync(classImpl,'utf8'),'Workbench',classImpl),[]);
const fnHits=[{path:api,range:{start:{line:2,character:11}}}];
assert.equal(typeInterfaceHit(fnHits),false);
hits=findModuleDefinitions(project,doc(api),at(api,2,'exported_fn'),[{path:api}],new Map(),()=>{},fnHits);
assert.equal(hits.length,1); assert.equal(path.basename(hits[0].path),'api.cpp');
console.log('PASS module interface implementation fallback: destructor exclusion and class-definition preservation');
// Inline function already defined in the interface: no .cpp fallback may replace it
// with an unrelated same-named member (AnnotationWindow::layout vs annotation_ui::layout).
const inlineHit=[{path:api,range:{start:{line:3,character:18}}}];
assert.equal(interfaceHitHasBody(inlineHit),true);
assert.equal(interfaceHitHasBody(fnHits),false);
assert.deepEqual(findModuleDefinitions(project,doc(api),at(api,3,'inline_fn'),[{path:api}],new Map(),()=>{},inlineHit),[]);
console.log('PASS module inline definition preservation: interface body not replaced by same-named cpp member');
// A forwarding declaration and a different overload may share a line.
const forwarding='using demo::exported_fn; inline void exported_fn(double) {}';
const usingIx=file('using_api.ixx','export module demo.forwarding;\n'+forwarding+'\n');
const onLine=character=>({path:usingIx,range:{start:{line:1,character},end:{line:1,character:character+11}}});
const usingHit=onLine(forwarding.indexOf('exported_fn'));
const overload=onLine(forwarding.lastIndexOf('exported_fn'));
const declHit={path:api,range:{start:{line:2,character:11},end:{line:2,character:22}}};
const cppHit={path:impl,range:{start:{line:4,character:4},end:{line:4,character:15}}};
for (const op of ['definition','implementation']) {
    for (const candidates of [[usingHit,cppHit],[overload,cppHit],[declHit,cppHit],[usingHit]])
        assert.deepEqual(navigationHits(op,[...candidates],doc(main),at(main,1,'exported_fn')),candidates);
}
console.log('PASS using declaration, inline overload and concrete candidate preserved');
// Default-argument braces inside parentheses are not a function body.
const defaultArg=file('default_arg.ixx','export void configure(Options opt = {});\n');
assert.equal(interfaceHitHasBody([{path:defaultArg,range:{start:{line:0,character:12}}}]),false);
console.log('PASS interface body detection: default-argument {} rejected');
// Commented module pseudo-declaration is not a symbol target.
const commentMod=file('comment_mod.ixx','// module demo.api;\nexport module actual;\n');
const commentProject={targets:{imports:[[main,'demo.api',commentMod]]}};
assert.equal(moduleDefinition(commentProject,{fileName:main,lineAt:()=>({text:'import demo.api;'})},{line:0,character:9}),undefined);
console.log('PASS module directive: anchored module only, comments rejected');
const selfHit={path:main,range:{start:{line:10,character:4},end:{line:10,character:10}}};
assert.equal(isSelfHit(selfHit,{fileName:main},{line:10,character:6}),true);
assert.equal(isSelfHit(selfHit,{fileName:main},{line:11,character:6}),false);
console.log('PASS implementation self-hit detection');
