'use strict';
const fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto');
// node tests/clangd/voccode.js <source root> <CMake build> <new dev report directory> <plan.json> [warm dev index directory [--pages]]
// The default is a fresh index with the existing commands. Keep the historical
// declaration and implementation coordinates and check native F12 separately.
const assert=require('node:assert/strict');
const {adapter,exe,dev,nativeChecks}=require('./dev');
const {loadProject}=require(path.join(adapter,'project'));
const {key,Clangd}=require(path.join(adapter,'clangd'));
const {responses}=require(path.join(adapter,'cmake'));
const [root,build,out]=process.argv.slice(2,5).map(p=>path.resolve(p));
const cache=process.argv[6] ? path.resolve(process.argv[6]) : out;
const read=f=>fs.readFileSync(f,'utf8').replace(/^\uFEFF/,'');
const hash=buf=>crypto.createHash('sha256').update(buf).digest('hex');
const json=(n,x)=>fs.writeFileSync(path.join(out,n+'.json'),JSON.stringify(x,null,2));
const logfile=path.join(out,'clangd.log');
async function main(){
    for (const dir of [cache,out])
        assert.ok(key(dir).startsWith(key(dev)+path.sep),'use an isolated directory under build/dev');
    fs.mkdirSync(out);
    const p=await loadProject(root,{buildDirectory:build});
    const files=[...new Set(p.commands.map(c=>c.file))], rootKey=key(root)+path.sep;
    const local=files.filter(f=>key(f).startsWith(rootKey));
    const sources=fs.readdirSync(root,{recursive:true,withFileTypes:true})
        .filter(d=>d.isFile()&&/\.(cpp|ixx|hpp|h|inc|cmake)$|^CMake(Lists\.txt|Presets\.json)$/i.test(d.name))
        .map(d=>path.join(d.parentPath,d.name)).sort();
    const snapshot=()=>Object.fromEntries(sources.map(f=>[path.relative(root,f),hash(fs.readFileSync(f))]));
    const before=snapshot();json('inputs',before);
    const included=new Set(local.map(key)), missing=files.filter(f=>!fs.existsSync(f));
    const modmaps=p.commands.flatMap(c=>responses(c)).filter(f=>/\.modmap$/i.test(f));
    const report={root,build,exe,
        version:require(path.join(adapter,'package.json')).version,clangd:hash(fs.readFileSync(exe)),fingerprint:p.fingerprint,
        commands:p.commands.length,files:files.length,local:local.length,scopes:p.targets?.targets.length,imports:p.targets?.imports.length,
        modmaps:modmaps.length,missingMaps:modmaps.filter(f=>!fs.existsSync(f)),missing,
        unlisted:sources.filter(f=>/\.(cpp|ixx)$/i.test(f)&&!included.has(key(f))).map(f=>path.relative(root,f)),
        warnings:p.warnings,dependencies:p.dependencies.map(d=>[d.name,d.target,d.added,d.pairs.length]),started:new Date()};
    json('graph',p.targets);json('commands',p.commands);
    console.log(JSON.stringify({...report,unlisted:report.unlisted.length}));
    if (missing.length||p.fallback||!report.imports||!report.local) throw Error('invalid input');
    let idle,log='',done=false;
    const drained=new Promise(r=>{idle=r});
    fs.writeFileSync(logfile,'');
    report.cache=cache;
    const server=new Clangd(exe,{...p,directory:cache},chunk=>{
        fs.appendFileSync(logfile,chunk);
        if (done) return;
        log+=chunk;
        if (log.includes('Project index: restored')&&log.includes('Background index idle')) {done=true;idle()}
    });
    report.pid=server.process.pid;
    const save=()=>json('run',report);
    save();
    let timer;
    try{
        const ended=server.exited.then(code=>{throw Error('clangd prematurely exited '+code)});
        await Promise.race([server.ready.then(()=>drained).then(()=>server.request('sync',null)),
            ended,new Promise((_,err)=>{timer=setTimeout(()=>err(Error('index timeout')),3*3600*1000)})]);
        clearTimeout(timer);
        report.idle=new Date();
        report.index=log.match(/Project index: .*/)?.[0];
        report.indexed=Array.from(log.matchAll(/ Indexed (.+) \(\d+ symbols, /g),m=>m[1]);
        report.issues=log.split(/\r?\n/).filter(s=>/Ambiguous source module|Failed to compile|Indexing .* failed|Failed to write|unresolved module|Index may be incomplete/i.test(s));
        console.log('index idle',report.index,report.indexed.length,report.issues.length);
        save();
        report.indexMs=report.idle-report.started;
        report.workers=Number(log.match(/Background index worker limit: (\d+)/)?.[1]);
        save();
        assert.ok(report.workers>0 && report.workers<=4);
        assert.match(log,/Project preamble worker limit: 1\b/);
        if (cache===out) {
            assert.ok(report.index.includes('restored 0 shards, scheduling '+p.commands.length+' TUs '));
            assert.deepEqual(report.indexed.map(key).sort(),p.commands.map(c=>key(c.file)).sort());
        } else {
            assert.match(report.index,/restored [1-9]\d* shards, scheduling 0 TUs /);
            assert.deepEqual(report.indexed,[]);
        }
        assert.doesNotMatch(log,/Ambiguous source module|Indexing .* failed|Failed to write|unresolved module/i);
        if (process.argv[7]==='--pages') {
            report.pages=await require('./pages').pages(server,root);
            console.log('editor',JSON.stringify(report.pages));
            save();
        }
        const list=process.argv[5];
        if (list) {
            const plan=JSON.parse(read(list));
            report.plan=hash(fs.readFileSync(list));
            const group=new Map();
            report.originalQueries=plan.length;
            for(const q of nativeChecks(plan)){
                const file=path.resolve(root,q.file);
                if(!group.has(file)) group.set(file,[]);
                group.get(file).push(q);
            }
            report.tested=0; report.passed=0;report.checkedFiles=0;
            for(const [file,queries] of group){
                const src=read(file);
                server.update(file,1,src);
                try{
                    for(const q of queries){
                        const entry={...q};
                        const begin=Date.now();
                        try {
                            const row=src.split('\n')[q.at.line];
                            if(row.slice(q.at.character,q.at.character+q.word.length)!==q.word) throw Error('source drift');
                            const hits=await server.navigate(q.op,file,1,q.at);
                            entry.hits=hits;
                            const h=hits[0],e=q.expected;
                            entry.ok=hits.length===1&&key(h.path)===key(path.resolve(root,e.file))&&
                                h.range.start.line===e.line&&h.range.start.character===e.character&&
                                h.range.end.line===e.line&&h.range.end.character===e.character+q.word.length;
                            if(!entry.ok) entry.error=hits.length===0?'empty':hits.length>1?'multiple':'wrong location';
                        } catch(e) {entry.error=e.message;entry.ok=false;}
                        entry.ms=Date.now()-begin;
                        fs.appendFileSync(path.join(out,'checks.jsonl'),JSON.stringify(entry)+'\n');
                        report.tested++; if(entry.ok)report.passed++;
                    }
                } finally {server.close(file)}
                report.checkedFiles++;save();
                if(server.stopped)throw Error('unexpected stop during navigation');
            }
        }
        report.unchanged=JSON.stringify(before)===JSON.stringify(snapshot())&&
            (await loadProject(root,{buildDirectory:build})).fingerprint===p.fingerprint;
        console.log('done',report.tested,report.passed,report.unchanged);
        assert.ok(report.unchanged);
        assert.deepEqual(report.issues, [], 'incomplete project index');
        assert.equal(report.passed,report.tested);
    } catch(e) {report.fatal=e.message;throw e}
    finally {clearTimeout(timer);server.dispose(); await server.exited;report.finished=new Date();save()}
}
main().catch(e=>{console.error(e);process.exitCode=1});
