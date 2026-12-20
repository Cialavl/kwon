'use strict';
// A non-self-contained fragment and edits that change the direct imports
// without saving, restarting clangd, or changing the compilation database.
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path');
const {pathToFileURL}=require('node:url');
const {adapter,base,exe}=require('./dev');
const {Clangd,key}=require(path.join(adapter,'clangd'));
const {loadProject}=require(path.join(adapter,'project'));
const root=fs.mkdtempSync(path.join(base,'draft-context-dev-'));
function put(name,text) {
    const file=path.join(root,name);
    fs.writeFileSync(file,text);
    return file;
}
const api=put('api.cppm','export module calc;\nexport struct Counter { int steps() const { return 3; } };\n');
const other=put('other.cppm','export module other;\nexport struct Extra { int count; };\n');
const fragment=put('view.inc','#pragma once\ninline int read(Counter c) { return c.steps(); }\n');
const owner=put('use.cpp','import calc;\nnamespace nested {\n#include "view.inc"\n}\nint after;\n');
const decoy=put('decoy.cpp','struct Unrelated { int steps; };\n');
const original='import other;\nint run() { Extra e{}; return e.count; }\n';
const main=put('main.cpp',original);
put('compile_commands.json',JSON.stringify([api,other,owner,decoy,main].map(file=>({
    directory:root,file,target:'app',arguments:['clang++','-std=c++23','-c',file]
}))));
async function check(project,phase) {
    let log='';
    const c=new Clangd(exe,project,s=>{log+=s;});
    const uri=f=>pathToFileURL(f).href;
    const doc=f=>({textDocument:{uri:uri(f)}});
    async function errors(f,version) {
        await c.request('sync',null);
        const diagnostics=c.diagnostics.get(uri(f));
        assert(diagnostics,'missing diagnostic publication');
        assert.equal(Number(diagnostics.version),version);
        return diagnostics.diagnostics.filter(d=>d.severity===1);
    }
    async function definitions(f,version,line,text,word) {
        const character=text.split('\n')[line].indexOf(word);
        assert(character>=0);
        const hits=await c.query('definition',f,version,{line,character});
        return hits.map(h=>[key(h.path),h.range.start.line,h.range.start.character]);
    }
    try {
        await c.ready;
        await c.request('sync',null);
        const source=fs.readFileSync(fragment,'utf8');
        c.update(fragment,1,source,false);
        const outline=await c.request('textDocument/documentSymbol',doc(fragment));
        assert.deepEqual(outline.map(s=>s.name),['read']);
        assert.equal(outline[0].selectionRange.start.line,1);
        assert.deepEqual(await errors(fragment,1),[]);
        const hits=[[key(api),1,28]];
        assert.deepEqual(await definitions(fragment,1,1,source,'steps'),hits);
        const bad=source.replace('steps','missing');
        c.update(fragment,2,bad,true);
        await c.request('textDocument/semanticTokens/full',doc(fragment));
        assert((await errors(fragment,2)).some(d=>d.range.start.line===1 && d.message.includes('missing')));
        c.close(fragment);
        const edit='import calc;\nint run() { Counter c; return c.steps(); }\n';
        const invalid=edit.replace('import calc;','import other;');
        let version=0;
        for(const text of [edit,original,invalid,edit]) {
            c.update(main,++version,text,text!==original);
            const expected=text===edit?hits:text===original?[[key(other),1,26]]:[];
            // This request must observe the new BMI set immediately.
            assert.deepEqual(await definitions(main,version,1,text,text===original?'count':'steps'),expected);
            const diags=await errors(main,version);
            if(text===invalid) assert(diags.some(d=>d.message.includes('Counter')));
            else assert.deepEqual(diags,[]);
        }
        assert.equal(fs.readFileSync(main,'utf8'),original);
        assert.equal(fs.readFileSync(fragment,'utf8'),source);
        console.log(phase,'PASS');
    } finally {
        c.dispose();
        await c.exited;
        fs.writeFileSync(path.join(root,phase+'.log'),log);
    }
}
(async()=>{
    console.log(root);
    const project=await loadProject(root,{buildDirectory:root});
    await check(project,'cold');
    await check(project,'warm');
})().catch(e=>{console.error(e);process.exitCode=1;});
