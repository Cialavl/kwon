'use strict';
// Two independently linked programs share a declaration. Preserve both
// bodies in a single process, even if a third target has the same SymbolID.
const assert=require('node:assert/strict');
const path=require('node:path');
const fs=require('node:fs');
const {adapter,exe,base}=require('./dev');
const {loadProject}=require(path.join(adapter,'project'));
const {Clangd,key}=require(path.join(adapter,'clangd'));
const root=fs.mkdtempSync(path.join(base,'targets-'));
const build=path.join(root,'build');
const reply=path.join(build,'.cmake/api/v1/reply');
fs.mkdirSync(reply,{recursive:true});
const write=(file,data)=>fs.writeFileSync(file,typeof data==='string'?data:JSON.stringify(data));
const graph={alpha:['coreA'],beta:['coreB'],other:[],coreA:[],coreB:[],unrelated:[],
    contract:[],bridge:['contract'],provider:['bridge'],another:['bridge'],
    impostor:['bridge'],caller:['contract'],headers:[],elsewhere:[]};
const includeName=process.platform==='win32'?'nestedapi.h':'NestedAPI.h';
const reverse={
    contract:'#include "contract.h"\n',
    bridge:'int bridge();\n',
    provider:'#include "contract.h"\nint produce() { return 1; }\n',
    another:'#include "contract.h"\nint produce() { return 2; }\n',
    impostor:'int produce() { return 3; }\n',
    caller:'#include "contract.h"\nint consume() { return produce(); }\n',
    headers:'#include "layer.h"\nint use() { return apiCall(); }\n',
    elsewhere:'#include "separate.h"\nint otherUse() { return apiCall(); }\n'
};
const app='#include "api.h"\nstruct Demo {};\nint main() { Demo d; return choose(); }\n';
const body='#include "api.h"\nint choose() { return ';
const targets=[],rows=[];
write(path.join(root,'api.h'),'int choose();\n');
write(path.join(root,'contract.h'),'int produce();\n');
write(path.join(root,'layer.h'),'#include "'+includeName+'"\n');
write(path.join(root,'NestedAPI.h'),'int apiCall();\n');
write(path.join(root,'separate.h'),'\nint apiCall();\n');
for (const [name,links] of Object.entries(graph)) {
    const file=path.join(root,name+'.cpp');
    const target={name,id:name+'::id',jsonFile:name+'.json'};
    const executable=['alpha','beta','other'].includes(name);
    const sources=[{path:name+'.cpp'}];
    if (name==='alpha'||name==='beta') sources.push({path:'api.h'});
    if (name==='contract') sources.push({path:'contract.h'});
    write(file,reverse[name] ?? (executable ? app : body+rows.length+'; }\n'));
    rows.push({directory:build,file,output:'CMakeFiles/'+name+'.dir/'+name+'.obj',
        arguments:['clang++','-std=c++20','-c',file]});
    write(path.join(reply,target.jsonFile),{...target,sources,
        type:executable?'EXECUTABLE':'STATIC_LIBRARY',
        linkLibraries:links.map(lib=>({id:lib+'::id'}))});
    targets.push(target);
}
write(path.join(build,'compile_commands.json'),rows);
write(path.join(reply,'index-1.json'),{objects:[{kind:'codemodel',version:{major:2,minor:12},jsonFile:'model.json'}]});
write(path.join(reply,'model.json'),{paths:{source:root,build},configurations:[{name:'Release',targets}]});

async function run(p,warm) {
    let log='';
    const server=new Clangd(exe,p,s=>{log+=s;});
    async function check(name,word,op,to) {
        const file=path.join(root,name);
        const text=fs.readFileSync(file,'utf8');
        server.update(file,1,text);
        const line=text.split('\n').findIndex(l=>l.includes(word) && !l.includes('struct'));
        const character=text.split('\n')[line].indexOf(word)+1;
        const hits=await server.navigate(op,file,1,{line,character});
        assert.deepEqual(hits.map(h=>key(h.path)).sort(),to.map(n=>key(path.join(root,n))).sort(),
            [name,word,op].join(' '));
        for (const hit of hits) {
            const {start,end}=hit.range;
            assert.equal(fs.readFileSync(hit.path,'utf8').split('\n')[start.line].slice(start.character,end.character),word);
        }
    }
    try {
        await server.ready;
        await server.request('sync',null);
        const workers=Number(log.match(/Background index worker limit: (\d+)/)?.[1]);
        assert.ok(workers>=1 && workers<=4);
        assert.equal(Number(log.match(/Large import worker limit: (\d+)/)?.[1]),
            Math.max(1,Math.floor(workers/2)));
        assert.match(log,/Project preamble worker limit: 1\b/);
        const indexed=Array.from(log.matchAll(/ Indexed (.+) \(\d+ symbols, /g),m=>key(m[1]));
        assert.deepEqual(indexed.sort(),warm?[]:p.commands.map(c=>key(c.file)).sort());
        // Unowned transitive headers must follow actual includes, even on a
        // case-insensitive volume with two declarations of the same USR.
        await check('headers.cpp','apiCall','definition',['NestedAPI.h']);
        await check('headers.cpp','apiCall','declaration',['NestedAPI.h']);
        await check('elsewhere.cpp','apiCall','definition',['separate.h']);
        await server.request('sync',null);
        assert.doesNotMatch(log,/ASTWorker building file .*(headers|elsewhere)\.cpp/);
        if (warm) {
            // Keep the source unchanged and move just the indirect declaration.
            // A live unsaved header and a subsequent save must both supersede
            // the previous on-disk binding.
            const source=path.join(root,'headers.cpp');
            const header=path.join(root,'NestedAPI.h');
            const pos={line:1,character:fs.readFileSync(source,'utf8').split('\n')[1].indexOf('apiCall')};
            const moved=async line=>{
                const hits=await server.navigate('definition',source,1,pos);
                assert.equal(hits.length,1);
                assert.equal(key(hits[0].path),key(header));
                assert.deepEqual(hits[0].range.start,{line,character:4});
            };
            server.update(header,1,'\nint apiCall();\n');
            await moved(1);
            server.close(header);
            server.close(source);
            write(header,'\n\nint apiCall();\n');
            server.changed([{file:header,type:2}]);
            await server.request('sync',null);
            server.update(source,1,fs.readFileSync(source,'utf8'));
            await moved(2);
        }
        // A clean, uniquely bound reference should not build another AST.
        await check('caller.cpp','produce','definition',['contract.h']);
        await check('caller.cpp','produce','declaration',['contract.h']);
        await server.request('sync',null);
        assert.doesNotMatch(log,/ASTWorker building file .*caller\.cpp/);
        const caller=path.join(root,'caller.cpp');
        const draft='int changed();\nint consume() { return changed(); }\n';
        server.update(caller,2,draft);
        const changed=await server.navigate('definition',caller,2,
            {line:1,character:draft.split('\n')[1].indexOf('changed')});
        assert.equal(changed.length,1);
        assert.equal(key(changed[0].path),key(caller));
        assert.deepEqual(changed[0].range.start,{line:0,character:4});
        server.close(caller);
        // Only a declaration may search reverse links. The two real providers
        // share the same declaration. The third defines its own same-USR symbol.
        await check('contract.h','produce','implementation',['provider.cpp','another.cpp']);
        await check('contract.h','produce','definition',['provider.cpp','another.cpp']);
        await check('caller.cpp','produce','implementation',[]);
        for (const [name,lib] of [['alpha.cpp','coreA.cpp'],['beta.cpp','coreB.cpp']]) {
            await check(name,'Demo','definition',[name]);
            await check(name,'choose','declaration',['api.h']);
            await check(name,'choose','definition',[lib]);
            await check(name,'choose','implementation',[lib]);
        }
        await check('other.cpp','choose','implementation',[]);
        await check('api.h','choose','implementation',['coreA.cpp','coreB.cpp']);
        await check('api.h','choose','definition',['coreA.cpp','coreB.cpp']);
        assert.ok(log.includes('CMake navigation scopes: '+Object.keys(graph).length));
        if (warm) assert.match(log,/scheduling 0 TUs/);
        assert.doesNotMatch(log,/Failed to compile|Failed to write/);
        console.log(warm?'warm':'cold','PASS target scopes, reverse links, canonical declarations, saved and edited drafts');
    } finally {server.dispose();await server.exited;}
}
(async()=>{
    const full=await loadProject(root);
    const single=await loadProject(root,{target:'beta'});
    assert.deepEqual(single.commands.map(c=>path.basename(c.file)).sort(),['beta.cpp','coreB.cpp']);
    await run(full,false);
    await run(await loadProject(root),true);
    const file=path.join(reply,'beta.json');
    const edit=JSON.parse(fs.readFileSync(file,'utf8'));
    edit.linkLibraries=[{id:'coreA::id'}];
    write(file,edit);
    assert.notEqual(full.fingerprint,(await loadProject(root)).fingerprint);
    console.log('PASS link-only update changes fingerprint');
})().catch(e=>{console.error(e);process.exitCode=1;});
