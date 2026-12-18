'use strict';
// One clangd per configured OpenCV tree. Never load answers or an installed extension.
const fs=require('node:fs');
const path=require('node:path');
const assert=require('node:assert/strict');
const crypto=require('node:crypto');
const {adapter,exe,base}=require('./dev');
const {Clangd,key}=require(path.join(adapter,'clangd'));
const {loadProject}=require(path.join(adapter,'project'));
const tag=process.argv[2];
assert.match(tag,/^dev-[a-z0-9_-]+$/);
const dir=path.join(base,'opencv',tag);
const root=path.resolve(__dirname,'../../codebuild');
const build=path.resolve(__dirname,'../../build/opencv-5.1.0/release');
const hash=f=>crypto.createHash('sha256').update(fs.readFileSync(f)).digest('hex');

async function main(){
    fs.mkdirSync(dir,{recursive:true});
    const project=await loadProject(root,{buildDirectory:build});
    assert.ok(!project.fallback && project.commands.length);
    const start=Date.now();
    const session=path.join(dir,'session-'+start);
    fs.mkdirSync(session);
    const log=fs.createWriteStream(path.join(session,'clangd.log'));
    const report={tag,session,root,build,exe,clangd:hash(exe),version:require(path.join(adapter,'package.json')).version,
        commands:project.commands.length,files:new Set(project.commands.map(c=>key(c.file))).size,
        fingerprint:project.fingerprint,warnings:project.warnings,started:new Date(),issues:[]};
    const save=()=>fs.writeFileSync(path.join(session,'index.json'),JSON.stringify(report,null,2));
    const identity=path.join(dir,'project.json');
    const signature={fingerprint:project.fingerprint,clangd:report.clangd,version:report.version};
    if(fs.existsSync(identity)) assert.deepEqual(JSON.parse(fs.readFileSync(identity)),signature);
    else fs.writeFileSync(identity,JSON.stringify(signature));
    let rest='',ready,active=true;
    const drained=new Promise(resolve=>ready=resolve);
    report.indexed=0;
    const client=new Clangd(exe,{...project,directory:dir},chunk=>{
        const lines=(rest+chunk).split('\n');
        rest=lines.pop();
        for(const line of lines){
            // Omit per-request protocol chatter. Keep diagnostics and index events.
            if(!/^\w\[.*?\] (?:<--|-->) /.test(line) || line.includes('error:')) log.write(line+'\n');
            if(!active) continue;
            if(/Index may be incomplete|Indexing .* failed|Failed to write|Failed to compile|unresolved module/i.test(line))
                report.issues.push(line.slice(0,800));
            if(line.includes('Project index:')) {report.index=line;console.log(line);save();}
            if(line.includes(' Indexed ') && ++report.indexed%50===0){
                console.log('indexed',report.indexed,'issues',report.issues.length,'seconds',Math.round((Date.now()-start)/1000));
                save();
            }
            if(report.index && line.includes('Background index idle')) {active=false;ready();}
        }
    });
    report.pid=client.process.pid;
    console.log('session',session,'pid',report.pid,'files',report.files,'commands',report.commands);
    save();
    let timer;
    try{
        await Promise.race([client.ready.then(()=>drained).then(()=>client.request('sync',null)),
            client.exited.then(code=>{throw Error('unexpected clangd exit '+code)}),
            new Promise((_,reject)=>{timer=setTimeout(()=>reject(Error('index timeout')),3*3600000);})]);
        clearTimeout(timer);
        report.idle=new Date();
        report.indexMs=Date.now()-start;
        save();
        console.log('idle',report.indexed,'issues',report.issues.length,'ms',report.indexMs);
        if(process.argv[3]!=='--index-only')
            await require('./opencvQueries').run({client,root,build,dir,tag,focus:process.argv[3]==='--focus'});
        assert.equal((await loadProject(root,{buildDirectory:build})).fingerprint,project.fingerprint);
    }catch(e){report.fatal=e.message;throw e;}
    finally{
        clearTimeout(timer);
        client.dispose();
        await client.exited;
        log.end(rest);
        report.finished=new Date();
        save();
    }
}
main().catch(e=>{console.error(e);process.exitCode=1;});
