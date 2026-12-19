'use strict';
// Deterministic ordering of index publication, editor opens and delayed replies.
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path');
const {pathToFileURL}=require('node:url');
const {adapter,base,dev,exe}=require('./dev');
const {Clangd,key,projectCacheRoot}=require(path.join(adapter,'clangd'));
const root=fs.mkdtempSync(path.join(base,'navigation-lifecycle-'));
const file=path.join(root,'main.cpp'), header=path.join(root,'api.h'), body=path.join(root,'api.cpp');
const pos={line:0,character:4};
const range={start:pos,end:{line:0,character:7}};
const text='int x = api();\n';
fs.writeFileSync(body,'int api() { return 1; }\n');
const sent=[];
const client=Object.assign(Object.create(Clangd.prototype),{
    sequence:0,revision:0,pending:new Map(),documents:new Map(),send:m=>sent.push(m)
});
function reply(id,target) {
    const finish=client.pending.get(id);
    assert.ok(finish,'expected a fresh LSP request');
    finish(null,[{uri:pathToFileURL(target).href,range}]);
}
async function main() {
    const real={root:adapter,directory:adapter}, production=path.join(adapter,'native/bin/clangd.exe');
    const bucket=projectCacheRoot(exe,real);
    assert.ok(bucket.startsWith(dev+path.sep));
    assert.equal(projectCacheRoot(production,real),adapter);
    assert.equal(projectCacheRoot(exe,{root,directory:root}),root);
    assert.equal(projectCacheRoot(exe,real),bucket);
    assert.notEqual(projectCacheRoot(exe,{root:path.dirname(adapter),directory:adapter}),bucket);
    assert.notEqual(projectCacheRoot(exe,{...real,directory:root}),bucket);

    client.update(header,1,'int api();',false);
    client.update(file,1,text,false);
    const jump=()=>client.query('definition',file,1,pos);
    const first=jump();
    reply(client.sequence,header);
    assert.equal((await first)[0].path,header);
    client.release(file);
    client.update(file,1,text,false);
    const afterIndex=jump();
    reply(client.sequence,body);
    assert.equal((await afterIndex)[0].path,body);
    console.log('PASS dev buckets, clean reopen after cold declaration, warm definition');

    client.release(header);
    client.release(file);
    client.changed([{file:header,type:2}]);
    assert.ok(!client.documents.has(key(header)));
    assert.equal(sent.at(-2).method,'textDocument/didClose');
    assert.equal(sent.at(-1).method,'workspace/didChangeWatchedFiles');
    client.update(file,1,text,false);
    const afterChange=jump();
    assert.equal(sent.at(-2).method,'textDocument/didChange');
    assert.equal(sent.at(-2).params.forceRebuild,true);
    reply(client.sequence,body);
    await afterChange;
    client.update(header,1,'int updated();',false);
    client.changed([{file:header,type:2}]);
    assert.ok(client.documents.has(key(header)),'open draft must not be closed');
    client.release(file);
    client.update(file,1,text,false);
    const afterRelease=jump();
    assert.equal(sent.at(-2).params.forceRebuild,true);
    reply(client.sequence,body);
    await afterRelease;
    client.release(header);
    client.changed([{file:header,type:3}]);
    assert.ok(!client.documents.has(key(header)));
    console.log('PASS retained header change/delete and dependency invalidation before and after close');

    const refs=()=>client.queryAtDefinition('references',body,pos);
    const a=refs(), firstId=client.sequence;
    const b=refs(), secondId=client.sequence;
    reply(firstId,file);
    await a;
    assert.ok(client.documents.has(key(body)));
    reply(secondId,file);
    await b;
    assert.ok(!client.documents.has(key(body)));
    const concurrent=refs();
    client.update(body,1,fs.readFileSync(body,'utf8'),false);
    reply(client.sequence,file);
    await concurrent;
    assert.ok(client.documents.has(key(body)));
    client.close(body);
    const changing=refs(), last=client.sequence;
    client.update(body,2,'int api() { return 2; }',true);
    reply(last,file);
    await assert.rejects(changing,/stale document/);
    assert.equal(client.documents.get(key(body)).version,2);
    assert.equal(client.documents.get(key(body)).dirty,true);
    client.close(body);
    const aborted=refs();
    client.pending.get(client.sequence)(new Error('cancelled'));
    await assert.rejects(aborted,/cancelled/);
    assert.ok(!client.documents.has(key(body)));
    console.log('PASS concurrent references, editor takeover, edit and cancellation');
}
main().catch(e=>{console.error(e);process.exitCode=1;});
