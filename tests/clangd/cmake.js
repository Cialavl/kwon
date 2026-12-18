'use strict';
// node tests/clangd/cmake.js <mkui_learn root> [lesson00] [--consumer-only]
// Real CMake inputs, isolated shards, one native service, no editor or Python.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {createHash}=require('node:crypto');
const {adapter,exe,base}=require('./dev');
const {Clangd,key}=require(path.join(adapter,'clangd'));
const {loadProject}=require(path.join(adapter,'project'));
const root=path.resolve(process.argv[2]);
const consumerOnly=process.argv.includes('--consumer-only');
const target=process.argv.slice(3).find(a=>a!=='--consumer-only') || 'lesson00';
const tag=createHash('sha256').update(JSON.stringify([key(root),target])).digest('hex').slice(0,12);
const dir=path.join(base,'cmake-'+tag+(consumerOnly ? '-consumer' : ''));
const read=file=>fs.readFileSync(file,'utf8').replace(/^\uFEFF/,'');
const name=file=>path.basename(file);

async function main() {
    const project=await loadProject(root,{target});
    assert.deepEqual(project.warnings,[]);
    const dependency=project.dependencies.find(d=>d.pairs.some(([f])=>name(f)==='engine.cppm'));
    assert.ok(dependency,JSON.stringify(project.warnings));
    const [sdk,src]=dependency.pairs.find(([f])=>name(f)==='engine.cppm');
    const window=dependency.pairs.find(([f])=>name(f)==='window.cppm')[0];
    const impl=project.commands.filter(c=>name(c.file)==='window_impl.cpp');
    assert.equal(impl.length,1);
    assert.equal(key(impl[0].directory),key(dependency.directory));
    assert.equal(project.commands.filter(c=>name(c.file)==='engine.cppm').length,1);
    const mainFile=project.commands.find(c=>name(c.file)==='main.cpp' &&
        key(c.directory)===key(project.directory)).file;
    // Negative control with the same caller and installed interfaces, but
    // without any producer commands or shards from the successful run.
    if (consumerOnly) {
        project.commands=project.commands.filter(c=>key(c.directory)===key(project.directory));
        assert.ok(!project.commands.includes(impl[0]));
    }
    fs.mkdirSync(dir,{recursive:true});
    const report={root,target,consumer:project.directory,commands:project.commands.length,
        dependency:dependency.name,producer:dependency.directory,library:dependency.target,
        interfaces:dependency.pairs.length,added:consumerOnly ? 0 : dependency.added,results:[]};
    console.log(dir,JSON.stringify(report));
    const log=path.join(dir,'clangd.log');
    fs.writeFileSync(log,'');
    let idle;
    const finished=new Promise(resolve=>{idle=resolve;});
    let messages='';
    const server=new Clangd(exe,{...project,directory:dir},text=>{
        fs.appendFileSync(log,text);
        messages+=text;
        if (/Project index: restored [\s\S]*Background index idle/.test(messages)) idle();
    });
    report.pid=server.process.pid;
    let timer;
    const failed=new Promise((_,reject)=>{
        timer=setTimeout(()=>reject(new Error('background index timeout')),300000);
        server.exited.then(()=>reject(new Error('clangd exited')));
    });
    async function check(file,line,word,op,to,expectedLine) {
        const text=read(file);
        server.update(file,1,text);
        const column=text.split('\n')[line-1].indexOf(word);
        assert.ok(column>=0);
        const hits=await server.navigate(op,file,1,{line:line-1,character:column+1});
        const rows=hits.map(h=>({file:h.path,line:h.range.start.line+1}));
        console.log(name(file),line,op,rows.map(h=>name(h.file)+':'+h.line));
        report.results.push({file,line,op,word,hits});
        if (!to) return assert.deepEqual(hits,[]);
        assert.equal(hits.length,1);
        assert.equal(key(rows[0].file),key(to));
        assert.equal(rows[0].line,expectedLine);
        const start=read(to).split('\n')[expectedLine-1].indexOf(word);
        assert.deepEqual(hits[0].range,{start:{line:expectedLine-1,character:start},
            end:{line:expectedLine-1,character:start+word.length}});
    }
    try {
        await Promise.race([server.ready.then(()=>finished).then(()=>server.request('sync',null)),failed]);
        report.index=messages.match(/Project index: .*/)?.[0];
        report.incomplete=Array.from(messages.matchAll(/Failed to compile (.*), index/g),m=>m[1]);
        console.log(report.index,'incomplete:',report.incomplete.map(name));
        assert.deepEqual(report.incomplete,[]);
        assert.match(messages,/Background index worker limit: [1-4]\b/);
        assert.match(messages,/Project preamble worker limit: 1\b/);
        assert.doesNotMatch(messages,/Ambiguous source module|Indexing .* failed|Failed to write/);
        for (const file of [src,sdk]) {
            for (const line of [198,201]) {
                await check(file,line,'transition','definition',window,173);
                await check(file,line,'transition','implementation',consumerOnly ? null : impl[0].file,1569);
            }
            server.close(file);
        }
        const line=read(mainFile).split('\n').findIndex(l=>l.includes('engine().run()'))+1;
        if (target==='lesson00') assert.ok(line,'lesson00 engine().run() not found');
        if (line) await check(mainFile,line,'run','definition',sdk,82);
        report.ok=true;
        console.log('PASS',report.results.length);
    } finally {
        clearTimeout(timer);
        server.dispose();
        await server.exited;
        fs.writeFileSync(path.join(dir,'results.json'),JSON.stringify(report,null,2));
    }
}
main().catch(e=>{console.error(e);process.exitCode=1;});
