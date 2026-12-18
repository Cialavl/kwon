'use strict';
// Run only via --extensionTestsPath in an isolated, disposable fixture.
const assert=require('node:assert/strict');
const path=require('node:path');
const fs=require('node:fs');
const vscode=require('vscode');
async function until(predicate) {
    const limit=Date.now()+25000;
    while (!predicate()) {
        assert.ok(Date.now()<limit,'timed out waiting for project index');
        await new Promise(resolve=>setTimeout(resolve,120));
    }
}
exports.run=async function() {
    const root=vscode.workspace.workspaceFolders[0].uri.fsPath;
    assert.ok(fs.existsSync(path.join(root,'.p3-fixture')));
    const ext=vscode.extensions.getExtension('kwon-local.kwon-cpp-ifc');
    const report={version:ext.packageJSON.version,code:vscode.version,results:[]};
    try {
        await ext.activate();
        const shards=path.join(root,'.kwon/index');
        const find=()=>fs.existsSync(shards) && fs.readdirSync(shards).find(f=>f.startsWith('other.cpp.'));
        await until(find);
        report.results.push('unopened TU');
        const doc=await vscode.workspace.openTextDocument(path.join(root,'caller.cpp'));
        const query=async(op,document,pos,expected,line)=>{
            const hits=await vscode.commands.executeCommand('vscode.execute'+op+'Provider',
                document.uri,pos);
            const result=hits.map(hit=>[path.basename((hit.uri || hit.targetUri).fsPath),
                (hit.range || hit.targetSelectionRange).start.line]);
            report.results.push([op,result]);
            assert.deepEqual(result,[[expected,line]]);
        };
        const position=new vscode.Position(1,21);
        const modulePath=path.join(ext.extensionPath,'clangd.js').toLowerCase();
        const loaded=Object.keys(require.cache).find(k=>k.toLowerCase()===modulePath);
        assert.ok(loaded,'expected a live clangd client');
        const proto=require.cache[loaded].exports.Clangd.prototype;
        const original=proto.query;
        const local=await vscode.workspace.openTextDocument(path.join(root,'local.cpp'));
        let injected=0;
        try {
            let active;
            proto.query=function(...args) {active=this;return original.apply(this,args);};
            await query('Declaration',doc,position,'api.hpp',0);
            // Writing one shard precedes publication of the full symbol index.
            await active.request('sync',null);
            await query('Definition',doc,position,'body.cpp',1);
            await query('Implementation',doc,position,'body.cpp',1);
            const shard=path.join(shards,find());
            const old=fs.readFileSync(shard);
            fs.writeFileSync(path.join(root,'other.cpp'),'int afterSave(){return 2;}\n');
            await until(()=>fs.existsSync(shard) && !fs.readFileSync(shard).equals(old));
            report.results.push('watcher');
            const fallbackClient=active;
            const db=path.join(root,'compile_commands.json');
            const rows=['caller.cpp','body.cpp','other.cpp','local.cpp'].map(file=>({
                directory:root,file,arguments:['clang++','-std=c++23',file]
            }));
            rows.push({...rows[2],arguments:['clang++','-DSECOND','other.cpp']});
            fs.writeFileSync(db,JSON.stringify(rows));
            await until(()=>fallbackClient.stopped);
            await query('Declaration',doc,position,'api.hpp',0);
            assert.notEqual(active,fallbackClient);
            const pid=active.process.pid;
            fs.writeFileSync(db,JSON.stringify(rows,null,2));
            await new Promise(resolve=>setTimeout(resolve,2400));
            await query('Declaration',doc,position,'api.hpp',0);
            assert.equal(active.process.pid,pid);
            report.results.push(['same PID after CDB regeneration',pid]);
            // A missing native result must not silently switch engines.
            for (const failure of ['empty','error']) {
                proto.query=async function(op,...args){
                    if(op!=='definition') return original.call(this,op,...args);
                    ++injected;
                    if(failure==='error') throw new Error('test unavailable');
                    return [];
                };
                const hits=await vscode.commands.executeCommand('vscode.executeDefinitionProvider',
                    local.uri,new vscode.Position(1,20));
                assert.equal(hits?.length??0,0);
            }
            assert.equal(injected,2);
            report.results.push('no fallback on empty/error');
        } finally {proto.query=original;}
        report.ok=true;
    } catch(error) {
        report.error=String(error);
        throw error;
    } finally {
        fs.writeFileSync(path.join(root,'host-results.json'),JSON.stringify(report,null,2));
    }
};
