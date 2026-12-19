'use strict';
// node tests/clangd/openmpIndex.js [mkvoc/code]
// No argument exercises both directions of OpenMP interoperability.
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path');
const {adapter,exe,base,selectCommands}=require('./dev');
const {Clangd,key}=require(path.join(adapter,'clangd'));
const {loadProject}=require(path.join(adapter,'project'));
const {indexErrors}=require('./auditChecks');
const scope=fs.mkdtempSync(path.join(base,'openmp-index-'));
// Provision a fresh cache for this run. The CDB and workspace remain unchanged.
process.env.KWON_DEV_ROOT=scope;
const fileText=f=>fs.readFileSync(f,'utf8').replace(/^\uFEFF/,'');

async function run(project,name,check) {
    let log='';
    const file=path.join(scope,name+'.log');
    const client=new Clangd(exe,project,s=>{log+=s;fs.appendFileSync(file,s);});
    try {
        await client.ready;
        const until=Date.now()+420000;
        while(!/Project index: restored [\s\S]*Background index idle/.test(log)) {
            if (Date.now()>until || client.stopped) throw Error('index did not finish, see '+file);
            await new Promise(r=>setTimeout(r,150));
        }
        assert.ok(key(client.cacheRoot).startsWith(key(scope)+path.sep));
        const shards=path.join(client.cacheRoot,'.kwon','index');
        assert.ok(fs.readdirSync(shards,{recursive:true}).some(f=>f.endsWith('.idx')));
        assert.ok(fs.existsSync(path.join(client.cacheRoot,'.kwon','modules')));
        assert.ok(log.includes('--resource-dir='+path.join(client.cacheRoot,'.kwon','toolchain')));
        await check(client,log);
    } finally {
        client.dispose();
        await client.exited;
    }
}

async function fixture() {
    const root=fs.mkdtempSync(path.join(base,'omp-source-'));
    const commands=[];
    function source(name,text,flags=[],driver='cl.exe') {
        const file=path.join(root,name);
        fs.writeFileSync(file,text);
        commands.push({file,directory:root,arguments:[driver,'/TP','/std:c++latest','/EHsc',...flags,'/c',file]});
        return file;
    }
    const api=source('plain.ixx','export module Plain;\n#ifdef _OPENMP\n#error wrong producer configuration\n#endif\nexport int plain() { return 42; }\n');
    source('parallel.ixx','export module Parallel;\nexport int parallel();\n',['/openmp','/clang:-fopenmp-version=45']);
    const use=source('consumer.cpp','#ifndef _OPENMP\n#error missing consumer flag\n#endif\nimport Plain;\nint run() { return plain(); }\n',['/openmp']);
    source('reverse.cpp','import Parallel;\nint run2() { return parallel(); }\n');
    source('unprojected.cpp','import Plain;\nint run3() { return plain(); }\n',['/openmp'],'clang-cl.exe');
    source('version.cpp','import Parallel;\nint run4() { return parallel(); }\n',['/openmp','/clang:-fopenmp-version=51']);
    source('dialect.cpp','import Plain;\nint run5() { return plain(); }\n',['/openmp','/std:c++20']);
    const project={root,directory:root,commands,modules:true};
    await run(project,'fixture',async (client,log)=>{
        const errors=indexErrors(log);
        assert.deepEqual(errors.map(s=>path.basename(s.split(', index may be incomplete')[0])).sort(),
            ['dialect.cpp','reverse.cpp','unprojected.cpp','version.cpp']);
        assert.ok(log.includes('Indexed '+use+' ('));
        const text=fileText(use);
        client.update(use,1,text,false);
        const hits=await client.query('definition',use,1,{line:4,character:text.split('\n')[4].indexOf('plain')});
        assert.deepEqual(hits.map(h=>[key(h.path),h.range.start.line,h.range.start.character]),[[key(api),4,11]]);
        assert.ok(!fs.existsSync(path.join(root,'.kwon')),'source workspace cache was touched');
    });
    console.log('PASS projected import and F12, producer macros, reverse, non-projected, version and dialect rejection');
}

async function live(root) {
    const project=await loadProject(root,{buildDirectory:path.join(root,'out/build/default')});
    const targets=project.commands.filter(c=>/dit_lt256_(?:kernel(?:_avx2)?|wrapper)\.cpp$/i.test(c.file));
    assert.equal(targets.length,3);
    const commands=selectCommands(project,targets.map(c=>c.file));
    console.log('Targeted commands',commands.map(c=>path.basename(c.file)));
    const subset={...project,commands};
    const failures=[];
    await run(subset,'cold',async (client,log)=>{
        failures.push(...indexErrors(log));
        assert.match(log,/restored 0 shards/);
        for(const c of targets) {
            assert.ok(log.includes('Indexed '+c.file+' ('),'no index result for '+c.file);
            if (failures.some(error=>error.includes(c.file))) continue;
            client.update(c.file,1,fileText(c.file),false);
            const rows=await client.query('outline',c.file,1,null,{
                isCancellationRequested:false,onCancellationRequested(){return {dispose(){}};}
            });
            assert.ok(rows?.length,'empty outline '+c.file);
            console.log('PASS',path.basename(c.file),rows.length,'top-level symbols');
            client.close(c.file);
        }
    });
    await run(subset,'warm',async (_,log)=>{
        failures.push(...indexErrors(log));
        const restored=log.match(/restored ([1-9]\d*) shards, scheduling (\d+) TUs/);
        assert.ok(restored,'missing warm index restore');
        console.log(restored[0]);
        if (Number(restored[2])!==0) failures.push(restored[0]);
    });
    assert.deepEqual(failures,[],'cold/warm index failures (see logs in '+scope+')');
    console.log('PASS cold index and warm restore of selected commands');
}
console.log(scope);
(process.argv[2]?live(path.resolve(process.argv[2])):fixture()).catch(e=>{
    console.error(e);process.exitCode=1;
});
