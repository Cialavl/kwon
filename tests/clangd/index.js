'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {adapter,exe,base}=require('./dev');
const {Clangd} = require(path.join(adapter,'clangd'));
const {loadProject} = require(path.join(adapter,'project'));
const dir = fs.mkdtempSync(path.join(base,'index-'));
const services = new Set();
function file(root,name,text) {
    const nameOnDisk = path.join(root,name);
    fs.mkdirSync(path.dirname(nameOnDisk),{recursive:true});
    fs.writeFileSync(nameOnDisk,text);
    return nameOnDisk;
}
function fixture(name) {
    const root=path.join(dir,name);
    file(root,'shared.hpp','#pragma once\ninline int common() { return 1; }\n');
    file(root,'nested.hpp','#include "shared.hpp"\n');
    file(root,'a.cpp','#include "nested.hpp"\nint first() { return common(); }\n');
    file(root,'b.cpp','#include "nested.hpp"\nint second() { return common(); }\n');
    file(root,'other.cpp','int independent'+name+'() { return 3; }\n');
    return root;
}
function database(root,define='',extra=[]) {
    const commands=['a.cpp','b.cpp','other.cpp'].map(name=>({directory:root,file:path.join(root,name),
        arguments:['clang++','-std=c++23',...(name==='a.cpp' && define ? ['-D'+define] : []),name]}));
    file(root,'build/compile_commands.json',JSON.stringify([...commands,...extra]));
}
async function start(project) {
    const out={text:''};
    const client = new Clangd(exe,project,s=>{
        out.text+=s;
        process.stderr.write(s);
    });
    services.add(client);
    await client.ready;
    client.idle = async (label,want)=>{
        await client.request('sync',null);
        // stderr is a separate stream from LSP.
        await new Promise(resolve=>setTimeout(resolve,45));
        const got=Array.from(out.text.matchAll(/Indexed (.+?) \(\d+ symbols/g),m=>path.basename(m[1])).sort();
        console.log(label,got);
        assert.deepEqual(got,want.sort(),label);
        assert.doesNotMatch(out.text,/Indexing .* failed|Failed to compile/);
        out.text='';
    };
    client.symbols = async query=>(await client.request('workspace/symbol',{query})).map(s=>s.name);
    return client;
}
// Exercise both priority heaps. sync must cover the entire import group,
// including queued consumers, and a save must reuse the same worker budget.
async function mixedImports() {
    const root=path.join(dir,'mixed-imports');
    const providers=Array.from({length:64},(_,i)=>
        file(root,'m'+i+'.cppm','export module M'+i+';\nexport int value'+i+'();\n'));
    const imports=providers.map((_,i)=>'import M'+i+';\n').join('');
    const consumers=Array.from({length:6},(_,i)=>
        file(root,'use'+i+'.cpp',imports+'int use'+i+'() { return value0(); }\n'));
    const other=file(root,'other.cpp','int unrelated;\n');
    const files=[...providers,...consumers,other];
    const project=await loadProject(root);
    project.targets={targets:[{files,dependencies:[]}],
        imports:consumers.flatMap(c=>providers.map((p,i)=>[c,'M'+i,p]))};
    const names=paths=>paths.map(p=>path.basename(p));
    const client=await start(project);
    await client.idle('mixed cold',names(files));
    fs.appendFileSync(providers[0],'export int afterEdit();\n');
    client.changed([{file:providers[0],type:2}]);
    await client.idle('mixed save',names([providers[0],...consumers]));
    assert.ok((await client.symbols('afterEdit')).includes('afterEdit'));
    client.dispose();
    await client.exited;
    const warm=await start(project);
    await warm.idle('mixed warm',[]);
    warm.dispose();
    await warm.exited;
}
async function main() {
    const root=fixture('East'), west=fixture('West');
    database(root);
    const p=await loadProject(root);
    const q=await loadProject(west);
    assert.equal(p.directory,path.join(root,'build'));
    assert.equal(q.directory,west);
    assert.ok(q.fallback && !p.fallback);
    let a=await start(p),b=await start(q);
    const all=['a.cpp','b.cpp','other.cpp'];
    await a.idle('cold',all);
    await b.idle('other root without CDB',all);
    for (const project of [p,q]) {
        assert.ok(fs.readdirSync(path.join(project.root,'.kwon/index')).some(f=>f.endsWith('.idx')));
        assert.ok(fs.existsSync(path.join(project.root,'.kwon/pch')));
        assert.ok(!fs.existsSync(path.join(project.directory,'.cache/clangd')));
    }
    assert.ok((await a.symbols('independentEast')).includes('independentEast'));
    assert.ok(!(await b.symbols('independentEast')).includes('independentEast'));
    assert.ok((await b.symbols('independentWest')).includes('independentWest'));
    a.dispose();
    a=await start(await loadProject(root.replace(/^[A-Z]:/,c=>c.toLowerCase())));
    await a.idle('warm',[]);
    const other=file(root,'other.cpp','int changedEast() {return 4;}\n');
    a.changed([{file:other,type:2}]);
    await a.idle('one source',['other.cpp']);
    assert.ok(!(await a.symbols('independentEast')).includes('independentEast'));
    assert.ok((await a.symbols('changedEast')).includes('changedEast'));
    a.changed([{file:other,type:2}]);
    await a.idle('same bytes',[]);
    const header=file(root,'shared.hpp','#pragma once\ninline int common() {return 2;}\n');
    a.changed([{file:header,type:2}]);
    await a.idle('shared header',['a.cpp','b.cpp']);
    const shards=path.join(p.root,'.kwon/index');
    const bytes=()=>fs.readdirSync(shards).filter(f=>f.endsWith('.idx')).map(f=>fs.readFileSync(path.join(shards,f)));
    const before=bytes();
    a.update(other,1,'int onlyInMemory() {return 0;}\n');
    await a.idle('draft',[]);
    assert.deepEqual(bytes(),before);
    a.close(other);
    a.dispose();
    file(root,'shared.hpp','#pragma once\ninline int common() {return 3;}\n');
    a=await start(p);
    await a.idle('offline header edit',['a.cpp','b.cpp']);
    a.dispose();
    database(root,'SINGLE_TARGET');
    a=await start(await loadProject(root));
    await a.idle('one command',['a.cpp']);
    a.dispose();
    a=await start(await loadProject(root));
    await a.idle('warm after command',[]);
    a.dispose();
    const moved=path.join(dir,'Moved');
    fs.cpSync(root,moved,{recursive:true});
    database(moved);
    const copy=await start(await loadProject(moved));
    await copy.idle('project moved',all);
    copy.dispose();
    const victim=fs.readdirSync(shards).find(f=>f.startsWith('a.cpp.'));
    fs.unlinkSync(path.join(shards,victim));
    a=await start(await loadProject(root));
    await a.idle('resume missing shard',['a.cpp']);
    a.dispose();
    b.dispose();
    database(west);
    const real=await loadProject(west);
    assert.equal(real.directory,path.join(west,'build'));
    b=await start(real);
    await b.idle('CDB takes over',all);
    b.dispose();
    const blocked=fixture('Blocked');
    file(blocked,'.cache','a regular file prevents creating the index directory');
    const memory=await start(await loadProject(blocked));
    await memory.idle('no writable cache',all);
    assert.ok((await memory.symbols('independentBlocked')).includes('independentBlocked'));
    memory.dispose();
    const empty=path.join(dir,'empty');
    fs.mkdirSync(empty);
    const emptyClient=await start(await loadProject(empty));
    await emptyClient.idle('empty directory',[]);
    emptyClient.dispose();
    const variants=path.join(dir,'variants');
    const shared=file(variants,'shared.cpp','#if ONE\nint leftOnly;\n#else\nint rightOnly;\n#endif\n');
    const rows=[1,0].map(i=>({file:shared,directory:variants,
        output:'CMakeFiles/t'+i+'.dir/shared.cpp.obj',arguments:['clang++','-DONE='+i,shared]}));
    file(variants,'compile_commands.json',JSON.stringify(rows));
    const combined=await loadProject(variants);
    assert.equal(combined.commands.length,2);
    let client=await start(combined);
    await client.idle('both targets',['shared.cpp','shared.cpp']);
    assert.deepEqual((await client.symbols('Only')).sort(),['leftOnly','rightOnly']);
    client.dispose();
    await client.exited;
    client=await start(combined);
    await client.idle('both targets warm',[]);
    assert.deepEqual((await client.symbols('Only')).sort(),['leftOnly','rightOnly']);
    fs.appendFileSync(shared,'\nint both;\n');
    client.changed([{file:shared,type:2}]);
    await client.idle('shared source changes',['shared.cpp','shared.cpp']);
    client.dispose();
    await client.exited;
    rows[1].arguments.splice(1,0,'-DEXTRA');
    file(variants,'compile_commands.json',JSON.stringify(rows));
    const updated=await loadProject(variants);
    assert.notEqual(updated.fingerprint,combined.fingerprint);
    client=await start(updated);
    await client.idle('second target flags',['shared.cpp']);
    client.dispose();
    await client.exited;
    for (const i of [1,0]) {
        const project=await loadProject(variants,{target:'t'+i});
        client=await start(project);
        await client.idle('target '+i,['shared.cpp']);
        assert.deepEqual(await client.symbols('Only'),[i===1?'leftOnly':'rightOnly']);
        client.dispose();
    }
    const mod=path.join(dir,'modules');
    const iface=file(mod,'one.cppm','export module One;\nexport int original();\n');
    file(mod,'consumer.cpp','import One;\nint use() {return original();}\n');
    file(mod,'implementation.cpp','module One;\nint impl() {return original();}\n');
    file(mod,'unrelated.cpp','int unrelated;\n');
    const mp=await loadProject(mod);
    let m=await start(mp);
    await m.idle('module cold',['one.cppm','consumer.cpp','implementation.cpp','unrelated.cpp']);
    m.dispose();
    fs.appendFileSync(iface,'export int additional();\n');
    m=await start(mp);
    await m.idle('module interface',['one.cppm','consumer.cpp','implementation.cpp']);
    fs.appendFileSync(iface,'export int liveChange();\n');
    m.changed([{file:iface,type:2}]);
    await m.idle('live module interface',['one.cppm','consumer.cpp','implementation.cpp']);
    m.dispose();
    await m.exited;
    await mixedImports();
    console.log('PASS',dir);
}
main().catch(e=>{console.error(e);process.exitCode=1;}).finally(()=>{
    for (const client of services) client.dispose();
});
