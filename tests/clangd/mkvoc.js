'use strict';
// node tests/clangd/mkvoc.js <mkvoc/code> [CMake build directory]
// Live source checks only. No recorded coordinates, baseline or test database.
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path');
const {adapter,exe,base}=require('./dev');
const {Clangd,key}=require(path.join(adapter,'clangd'));
const {loadProject}=require(path.join(adapter,'project'));
const {transition}=require('./transition');
const {pages}=require('./pages');

async function main(){
    const root=path.resolve(process.argv[2]);
    const project=await loadProject(root,{buildDirectory:process.argv[3]});
    assert.ok(!project.fallback && project.modules && project.targets,'missing CMake module commands');
    const dep=project.dependencies.find(d=>d.pairs.some(([sdk])=>path.basename(sdk)==='engine.cppm'));
    assert.ok(dep,'missing matching MKUI sources: '+project.warnings.join(', '));
    const sdk=name=>dep.pairs.find(([f])=>path.basename(f)===name)[0];
    const caller=sdk('engine.cppm'),header=sdk('window.cppm');
    const bodies=project.commands.filter(c=>key(c.directory)===key(dep.directory) &&
        path.basename(c.file)==='window_impl.cpp');
    assert.equal(bodies.length,1);
    const body=bodies[0].file;
    const {calls,declaration,definition}=transition(caller,header,body);
    const page=path.join(root,'app/gui/pages/gsv/synthesis/pages_gsv.cpp');
    // Keep the actual commands and CMake providers of these open files.
    const selected=new Set([page,caller,header,body].map(key));
    const edges=new Map();
    for(const [file,,provider] of project.targets.imports){
        const id=key(file);
        if(!edges.has(id)) edges.set(id,[]);
        edges.get(id).push(key(provider));
    }
    for(const id of selected) for(const provider of edges.get(id)||[]) selected.add(provider);
    const commands=project.commands.filter(c=>selected.has(key(c.file)));
    assert.deepEqual(new Set(commands.map(c=>key(c.file))),selected);
    const directory=fs.mkdtempSync(path.join(base,'mkvoc-current-'));
    console.log('Current inputs',root,project.directory,commands.length,'of',project.commands.length);
    let log='',idle;
    const drained=new Promise(resolve=>{idle=resolve;});
    const client=new Clangd(exe,{...project,commands,directory},chunk=>{
        log+=chunk;
        if(log.includes('Background index idle')) idle();
    });
    const timer=setTimeout(()=>client.dispose(new Error('current source check timed out')),600000);
    try {
        await Promise.race([client.ready.then(()=>drained),client.exited.then(code=>{
            throw Error('clangd exited while indexing '+code);
        })]);
        await client.request('sync',null);
        const issues=log.split(/\r?\n/).filter(s=>/Failed to build module|Scanning modules dependencies .* failed|Failed to compile|Indexing .* failed|Failed to write/.test(s));
        console.log('Index issues',issues);
        console.log('Editor',await pages(client,root));
        client.update(caller,1,fs.readFileSync(caller,'utf8').replace(/^\uFEFF/,''),false);
        for(const at of calls){
            for(const [op,file,pos] of [['declaration',header,declaration],
                ['definition',body,definition],['implementation',body,definition]]){
                const hits=await client.navigate(op,caller,1,at);
                assert.equal(hits.length,1,op+' at '+(at.line+1));
                assert.equal(key(hits[0].path),key(file));
                assert.deepEqual(hits[0].range,{start:pos,end:{...pos,character:pos.character+'transition'.length}});
                console.log('transition',at.line+1,op,path.basename(file),pos.line+1);
            }
        }
        assert.deepEqual(issues,[]);
        console.log('PASS current mkvoc sources');
    } finally {
        clearTimeout(timer);
        client.dispose();
        await client.exited;
    }
}
main().catch(e=>{console.error(e);process.exitCode=1;});
