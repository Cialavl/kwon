'use strict';
// Compare PCH storage modes with the same dev binary, project, imports and drafts.
// node tests/clangd/editorMemory.js <voccode> <build> [rounds]
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),cp=require('node:child_process');
const {createHash}=require('node:crypto');
const {adapter,exe,base}=require('./dev');
const [root,buildDirectory]=process.argv.slice(2,4).map(p=>path.resolve(p));
const rounds=Number(process.argv[4]||1);
assert.ok(Number.isSafeInteger(rounds) && rounds>0);
const directory=fs.mkdtempSync(path.join(base,'memory-dev-'));
const manifest=path.join(directory,'memory.json');
const spawn=cp.spawn;
let mode;
// Restrict the A/B override to this script and the dev executable.
cp.spawn=(file,args,options)=>{
    assert.equal(file,exe);
    assert.ok(args.includes('--pch-storage=disk'));
    // Isolate foreground memory. Index restoration and stale-TU rebuilds
    // must not affect the measurements or compete with the editor.
    const flags=args.map(a=>a==='--background-index'?'--background-index=false':
        a.startsWith('--pch-storage=')?'--pch-storage='+mode:a);
    return spawn(file,flags,options);
};
const {Clangd,key}=require(path.join(adapter,'clangd'));
const {loadProject}=require(path.join(adapter,'project'));
cp.spawn=spawn;

async function measure(project,trial) {
    const start=Date.now(),logfile=path.join(directory,trial+'.log');
    let log='';
    const client=new Clangd(exe,{...project,directory},data=>{
        fs.appendFileSync(logfile,data);
        log+=data;
    });
    const timer=setTimeout(()=>client.dispose(new Error('profile timeout')),600000);
    try {
        await client.ready;
        await client.request('sync',null);
        assert.doesNotMatch(log,/Enqueueing \d+ commands|Project index:/);
        const samples=[];
        const sampler=spawn('pwsh.exe',['-NoLogo','-NoProfile','-NonInteractive','-Command',`
            while ($proc=Get-Process -Id ${client.process.pid} -ErrorAction SilentlyContinue) {
                $mem=Get-CimInstance -ClassName Win32_PerfFormattedData_PerfOS_Memory
                $size=(Get-ChildItem -LiteralPath $env:KWON_PROFILE_TEMP -File -Recurse -Force -ErrorAction SilentlyContinue |
                    Measure-Object -Property Length -Sum).Sum
                [PSCustomObject]@{ms=[DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()
                    privateBytes=$proc.PrivateMemorySize64;workingSet=$proc.WorkingSet64
                    available=$mem.AvailableBytes;commitFree=($mem.CommitLimit-$mem.CommittedBytes)
                    pchBytes=[long]$size}|ConvertTo-Json -Compress
                Start-Sleep -Milliseconds 1000
            }
        `],{windowsHide:true,env:{...process.env,KWON_PROFILE_TEMP:client.temp}});
        let ready;
        const started=new Promise((resolve,reject)=>{
            ready=resolve;
            sampler.once('error',reject);
            sampler.once('exit',()=>reject(Error('no memory samples')));
        });
        require('node:readline').createInterface({input:sampler.stdout}).on('line',line=>{
            const sample=JSON.parse(line);
            samples.push(sample);
            if (Math.min(sample.available,sample.commitFree)<4*1024**3)
                client.dispose(new Error('Stopping profile under memory pressure'));
            ready();
        });
        sampler.stderr.on('data',s=>process.stderr.write(s));
        await started;
        assert.ok(samples[0].available>=8*1024**3 && samples[0].commitFree>=8*1024**3,
            'Not enough memory for an isolated foreground comparison');
        const files=['backend/models/ctranslate2/whisper/native.cpp',
            'backend/models/torch/rvc/common/llvm/core/precision.cpp',
            'app/gui/pages/gsv/synthesis/pages_gsv.cpp'].map(f=>path.join(root,f));
        const token={isCancellationRequested:false,onCancellationRequested:()=>({dispose(){}})};
        const begin=Date.now();
        client.active(files.at(-1));
        const results=await Promise.all(files.map(async file=>{
            assert.ok(project.commands.some(c=>key(c.file)===key(file)));
            client.update(file,1,fs.readFileSync(file,'utf8'),false);
            const [outline,duplicate,colors]=await Promise.all([
                client.query('outline',file,1,null,token),
                client.query('outline',file,1,null,token),
                client.query('tokens',file,1,null,token)
            ]);
            assert.ok(outline.length && colors.length);
            assert.deepEqual(outline,duplicate);
            return {file,ms:Date.now()-begin,symbols:outline.length,tokens:colors.length/5};
        }));
        const elapsed=Date.now()-begin;
        await new Promise(resolve=>setTimeout(resolve,2400));
        assert.equal((log.match(/<-- textDocument\/documentSymbol\(/g)||[]).length,files.length);
        const peak=k=>Math.max(...samples.map(s=>s[k]));
        const summary={trial,mode,elapsed,peakPrivate:peak('privateBytes'),peakWorkingSet:peak('workingSet'),
            peakPchFiles:peak('pchBytes'),idlePrivate:samples.at(-1).privateBytes};
        console.log(JSON.stringify(summary));
        return {...summary,results,samples,start};
    }finally {
        clearTimeout(timer);
        client.dispose();
        await client.exited;
        assert.ok(!fs.existsSync(client.temp));
    }
}
async function main(){
    console.log(directory);
    const project=await loadProject(root,{buildDirectory});
    const report={root,buildDirectory,background:false,exe,binary:createHash('sha256').update(fs.readFileSync(exe)).digest('hex'),
        fingerprint:project.fingerprint,warnings:project.warnings,trials:[]};
    for (let i=0;i<rounds;++i) {
        for (mode of i%2 ? ['disk','memory'] : ['memory','disk']) {
            const trial=i+'-'+mode;
            report.trials.push(await measure(project,trial));
            fs.writeFileSync(manifest,JSON.stringify(report,null,2));
        }
    }
    assert.equal((await loadProject(root,{buildDirectory})).fingerprint,project.fingerprint);
}
main().catch(e=>{console.error(e);process.exitCode=1;});
