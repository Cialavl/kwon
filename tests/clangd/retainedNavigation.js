'use strict';
// Exercise real didOpen/didClose/FileEvent ordering with a retained AST.
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path');
const {adapter,base,exe}=require('./dev');
const {Clangd,key}=require(path.join(adapter,'clangd'));
const {indexErrors}=require('./auditChecks');
const root=fs.mkdtempSync(path.join(base,'retained-'));
const header=path.join(root,'api.hpp'), file=path.join(root,'consumer.cpp');
const initial='inline int answer() { return 42; }\n';
const text='#include "api.hpp"\nint use() { return answer(); }\n';
fs.writeFileSync(header,initial);
fs.writeFileSync(file,text);
const directory=path.join(root,'out/build/default');
fs.mkdirSync(directory,{recursive:true});
const commands=[{file,directory:root,arguments:['clang++','-std=c++23',file]}];
fs.writeFileSync(path.join(directory,'compile_commands.json'),JSON.stringify(commands));
async function main() {
    let log='';
    const client=new Clangd(exe,{root,directory,commands},s=>{log+=s;});
    try {
        await client.ready;
        const jump=async line=>{
            client.update(file,1,text,false);
            const pos={line:1,character:text.split('\n')[1].indexOf('answer')};
            const hits=await client.query('definition',file,1,pos);
            assert.deepEqual(hits.map(h=>[key(h.path),h.range.start.line,h.range.start.character]),
                [[key(header),line,11]]);
            client.release(file);
        };
        client.update(header,1,initial,false);
        await jump(0);
        client.release(header);
        fs.writeFileSync(header,'// external edit\n\n'+initial);
        client.changed([{file:header,type:2}]);
        await jump(2);
        client.update(header,1,'// unsaved\n'+initial,true);
        await jump(1);
        client.release(header,true);
        await jump(2);
        await client.request('sync',null);
        assert.deepEqual(indexErrors(log),[]);
        console.log('PASS real dev F12 after external change, dirty overlay and discard',root);
    } finally {
        client.dispose();
        await client.exited;
        fs.writeFileSync(path.join(root,'provider.log'),log);
    }
}
main().catch(e=>{console.error(e);process.exitCode=1;});
