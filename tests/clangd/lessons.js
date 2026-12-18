'use strict';
// node tests/clangd/lessons.js <mkui_learn root> [build directory relative to root] [--cold]
// Direct LSP on the extension's real command list, without an extension host or Python.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {createHash}=require('node:crypto');
const {adapter,exe,base:devBase}=require('./dev');
const {Clangd,key}=require(path.join(adapter,'clangd'));
const {loadProject}=require(path.join(adapter,'project'));
const {context}=require(path.join(adapter,'cmake'));
const root=path.resolve(process.argv[2]);
const cold=process.argv.includes('--cold');
assert.ok(process.argv.slice(3).every(a=>!a.startsWith('--') || a==='--cold'),
    'only the current sources are checked, historical plans are not supported');
const buildDirectory=process.argv.slice(3).find(a=>!a.startsWith('--'));
const read=f=>fs.readFileSync(f,'utf8').replace(/^\uFEFF/,'');

async function main() {
    const project=await loadProject(root,{buildDirectory});
    const tag=createHash('sha256').update(key(root)+'\0'+key(project.directory)).digest('hex').slice(0,12);
    const base=path.join(devBase,'lessons-'+tag);
    fs.mkdirSync(base,{recursive:true});
    const dir=cold ? fs.mkdtempSync(path.join(base,'cold-')) : base;
    const reportDir=cold ? dir : fs.mkdtempSync(path.join(base,'run-'));
    const log=path.join(reportDir,'clangd.log');
    const results=path.join(reportDir,'results.json');
    const folders=fs.readdirSync(path.join(root,'samples'),{withFileTypes:true})
        .filter(e=>e.isDirectory() && /^lesson\d+_/.test(e.name)).map(e=>e.name).sort();
    assert.ok(folders.length>0,'no current lessons found');
    const commands=JSON.parse(read(path.join(project.directory,'compile_commands.json')))
        .map(row=>context(row,project.directory));
    const inputs=new Set(project.commands.map(c=>key(c.file)));
    const lessons=folders.map(folder=>{
        const target=folder.split('_')[0];
        const files=commands.filter(c=>c.target===target).map(c=>c.command.file);
        assert.equal(files.filter(f=>path.basename(f)==='main.cpp').length,1,folder);
        for (const f of files) {
            assert.ok(inputs.has(key(f)) && fs.existsSync(f),f);
            assert.ok(key(f).startsWith(key(path.join(root,'samples',folder))+path.sep),f);
        }
        return {folder,target,files,checks:[]};
    });
    const dep=project.dependencies.find(d=>d.pairs.some(([f])=>path.basename(f)==='engine.cppm'));
    assert.ok(dep,JSON.stringify(project.warnings));
    const {targets,imports}=project.targets;
    for (const {target,folder,files} of lessons) {
        const node=targets.find(g=>g.files.some(f=>key(f)===key(files[0])));
        assert.ok(node && files.every(f=>node.files.includes(f)),folder);
        assert.ok(node.files.every(f=>!f.includes(path.sep+'samples'+path.sep) ||
            f.includes(path.sep+folder+path.sep)),target+' contains another lesson');
    }
    const workbenches=imports.filter(([,name])=>name==='workbench');
    for (const [from,,to] of workbenches) {
        const lesson=lessons.find(l=>l.files.includes(from));
        assert.ok(lesson?.files.includes(to),'incorrect module mapping for '+from);
    }
    const report={root,consumer:project.directory,producer:dep.directory,added:dep.added,
        executable:exe,commands:project.commands.length,scopes:targets.length,imports:imports.length,
        sampleFiles:lessons.reduce((n,l)=>n+l.files.length,0),
        cold,started:new Date().toISOString(),warnings:project.warnings,
        lessons};
    console.log(reportDir,lessons.length,'lessons',report.sampleFiles,'inputs',report.commands,'commands');
    fs.writeFileSync(log,'');
    let idle,logText='';
    const completed=new Promise(resolve=>{idle=resolve;});
    const server=new Clangd(exe,{...project,directory:dir},chunk=>{
        fs.appendFileSync(log,chunk);
        logText+=chunk;
        if (logText.includes('Project index: restored') && logText.includes('Background index idle')) idle();
    });
    report.pid=server.process.pid;
    const save=()=>fs.writeFileSync(results,JSON.stringify(report,null,2));
    save();
    let timer;
    const timeout=new Promise((_,reject)=>{
        timer=setTimeout(()=>reject(new Error('index timeout')),30*60*1000);
        server.exited.then(()=>reject(new Error('clangd exited during indexing')));
    });
    try {
        await Promise.race([server.ready.then(()=>completed).then(()=>server.request('sync',null)),timeout]);
        clearTimeout(timer);
        report.idle=new Date().toISOString();
        report.indexMs=Date.parse(report.idle)-Date.parse(report.started);
        report.workers=Number(logText.match(/Background index worker limit: (\d+)/)?.[1]);
        report.indexed=Array.from(logText.matchAll(/ Indexed (.+) \(\d+ symbols, /g),m=>m[1]);
        report.index=logText.match(/Project index: .*/)?.[0];
        report.issues=logText.split(/\r?\n/).filter(s=>/Failed to build module|Scanning modules dependencies .* failed|Failed to compile|Indexing .* failed|Failed to write/.test(s));
        console.log(report.index,report.issues.length,'index issues');
        assert.ok(report.workers>=1 && report.workers<=4);
        assert.match(logText,/Project preamble worker limit: 1\b/);
        if (cold) {
            assert.ok(report.index.includes('restored 0 shards, scheduling '+project.commands.length+' TUs '));
            assert.deepEqual(report.indexed.map(key).sort(),project.commands.map(c=>key(c.file)).sort());
        }
        assert.ok(logText.includes('CMake navigation scopes: '+targets.length));
        save();
        const {casesFor}=require('./lessonCases');
        for (const lesson of report.lessons) {
            const planned=casesFor(lesson,project,dep);
            for (const file of lesson.files) {
                const cases=planned.filter(q=>q.file===file);
                if (!cases.length) {
                    lesson.checks.push({file,error:'no navigation case',ok:false});
                    continue;
                }
                server.update(file,1,read(file));
                try {
                    for (const q of cases) {
                        try {
                            const locations=await server.navigate(q.op,file,1,q.at);
                            q.hits=locations.map(h=>({file:h.path,range:h.range}));
                            assert.equal(locations.length,1,'expected one result');
                            assert.equal(key(locations[0].path),key(q.expected.file),'wrong source');
                            assert.deepEqual(locations[0].range,q.expected.range,'wrong token');
                            q.ok=true;
                        } catch (e) {
                            q.ok=false;
                            q.error=e.message;
                        }
                        lesson.checks.push(q);
                    }
                } finally {server.close(file);}
            }
            lesson.ok=lesson.checks.length>0 && lesson.checks.every(q=>q.ok);
            const bad=lesson.checks.filter(q=>!q.ok);
            console.log(lesson.target,lesson.checks.length,'checks',bad.length?'FAIL '+bad.map(q=>path.basename(q.file)+'/'+q.word+'/'+q.op).join(','):'PASS');
            save();
        }
        const checks=report.lessons.flatMap(l=>l.checks);
        report.summary={lessons:report.lessons.length,passed:report.lessons.filter(l=>l.ok).length,
            testedFiles:new Set(checks.filter(q=>q.at).map(q=>key(q.file))).size,
            checks:checks.length,successes:checks.filter(q=>q.ok).length};
        report.ok=report.lessons.every(l=>l.ok) && !report.issues.length && !project.warnings.length;
        console.log(JSON.stringify(report.summary),results);
        if (!report.ok) process.exitCode=1;
    } finally {
        clearTimeout(timer);
        server.dispose();
        await server.exited;
        report.finished=new Date().toISOString();
        save();
    }
}
main().catch(e=>{console.error(e);process.exitCode=1;});
