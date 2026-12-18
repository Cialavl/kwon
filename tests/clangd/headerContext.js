'use strict';
// Start with a header, before opening any of the TUs. Repeat with restored shards.
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path');
const {adapter,exe,base}=require('./dev');
const {Clangd,key}=require(path.join(adapter,'clangd'));
const root=fs.mkdtempSync(path.join(base,'headers-dev-'));
const put=(name,code)=>{const file=path.join(root,name);fs.writeFileSync(file,code);return file;};
const forward=put('fwd.h','namespace api { struct Record; }\n');
const full=put('types.hpp','#include "fwd.h"\nnamespace api {\nstruct Record { int count() const; };\ninline int Record::count() const { return 1; }\n}\n');
const uses=put('view.hpp','#include "types.hpp"\nusing api::Record;\ninline int show(Record x) { return x.count(); }\n');
const nested=put('nested.hpp','#if OWNER == 42\nstruct Actual {};\ninline Actual value;\n#else\nstruct Decoy {};\ninline Decoy value;\n#endif\n');
const fragment=put('fragment.hpp','inline int call() { return localFunction(); }\n'+
    'inline int total() { EACH_ITEM(i) { if (i) return i; } return 0; }\n');
// Use the actual Windows disk spelling with a client that sends LF.
fs.writeFileSync(fragment,fs.readFileSync(fragment,'utf8').replaceAll('\n','\r\n'));
const read=file=>fs.readFileSync(file,'utf8').replaceAll('\r\n','\n');
const layer=put('layer.hpp','#include "nested.hpp"\nnamespace detail {\nint localFunction();\n'+
    '#define EACH_ITEM(x) for (int x=0; x<5; ++x)\n#include "fragment.hpp"\n}\n');
const sdk=put('sdk.h','int sdkCall();\n');
const sdkImpl=put('sdk.inl','#include "sdk.h"\ninline int sdkCall() { return 2; }\n');
const owner=put('producer.cpp','#include "view.hpp"\n#include "layer.hpp"\nint run(api::Record x) { return x.count(); }\n'+
    '#include "sdk.inl"\nint sdkUser() { return sdkCall(); }\n');
const decoy=put('nested.cpp','int other();\n');
const commands=[decoy,owner].map(file=>({file,directory:root,
    arguments:['clang++','-std=c++23',file===owner?'-DOWNER=42':'-DOWNER=1','-c',file]}));
const project={root,directory:root,commands,targets:{targets:[
    {files:[owner,uses,full,forward],dependencies:[]},{files:[decoy],dependencies:[]}
]}};
const failures=[];
async function run(pass){
    const client=new Clangd(exe,project,s=>fs.appendFileSync(path.join(root,pass+'.log'),s));
    try {
        await client.ready;
        await client.request('sync',null);
        async function check(file,line,word,dest,row,op='definition',additional=[]){
            const text=read(file);
            const character=text.split('\n')[line-1].indexOf(word)+1;
            assert.ok(character>0);
            client.update(file,1,text,false);
            const hits=await client.query(op,file,1,{line:line-1,character});
            const positions=hits.map(h=>key(h.path)+':'+(h.range.start.line+1)).sort();
            const expected=[[dest,row],...additional].map(([f,r])=>key(f)+':'+r).sort();
            const ok=positions.length===expected.length && positions.every((p,i)=>p===expected[i]);
            console.log(pass,ok?'PASS':'FAIL',path.basename(file),line,word,op,
                hits.map(h=>[path.basename(h.path),h.range.start.line+1]));
            if (!ok) failures.push([pass,path.basename(file),line,word,op]);
            client.close(file);
        }
        await check(nested,3,'Actual',nested,2);
        await check(fragment,1,'localFunction',layer,3);
        const body=read(fragment);
        const loop=body.split('\n')[1];
        const pos={line:1,character:loop.indexOf('return i')+7};
        client.update(fragment,1,body,false);
        const hits=await client.query('definition',fragment,1,pos);
        const ok=hits.length===1 && key(hits[0].path)===key(fragment) &&
            hits[0].range.start.line===1 && hits[0].range.start.character===loop.indexOf('(i)')+1;
        console.log(pass,ok?'PASS':'FAIL','fragment local in parent macro',hits.map(h=>h.range.start));
        if (!ok) failures.push([pass,'fragment local in parent macro']);
        client.update(fragment,2,body.replace('return i','return q'),true);
        assert.deepEqual(await client.query('definition',fragment,2,pos),[],'stale fragment');
        client.close(fragment);
        // Native clangd offers both the introducing using-declaration and
        // the type definition. A qualified reference below has just one hit.
        await check(uses,3,'Record',full,3,'definition',[[uses,2]]);
        await check(uses,3,'count',full,4);
        await check(uses,3,'count',full,3,'declaration');
        await check(owner,3,'Record',full,3);
        await check(owner,3,'Record',forward,1,'declaration');
        await check(owner,3,'count',full,4);
        await check(owner,3,'count',full,3,'declaration');
        await check(owner,5,'sdkCall',sdkImpl,2);
        await check(owner,5,'sdkCall',sdk,1,'declaration');
        await check(owner,5,'sdkCall',sdkImpl,2,'implementation');
        await check(full,3,'count',full,4);
        await check(full,4,'count',full,3);
        await check(uses,3,'count',full,4,'implementation');
    } finally {client.dispose();await client.exited;}
}
console.log(root);
run('cold').then(()=>run('warm')).then(()=>assert.deepEqual(failures,[]))
    .catch(e=>{console.error(e.message);process.exitCode=1;});
