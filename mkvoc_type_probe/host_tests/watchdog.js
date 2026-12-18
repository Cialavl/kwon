'use strict';
// Deterministic timing test for the real extension Session class. No editor or
// child processes are launched. The host tests exercise the real transport.
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const assert=require('node:assert/strict');
const {EventEmitter}=require('node:events');
const {PassThrough}=require('node:stream');
const test=require('node:test');
const file=path.join(__dirname,'../vscode/extension.js');
const source=fs.readFileSync(file,'utf8');
const begin=source.indexOf('class Session {'),end=source.indexOf('\nconst range =',begin);
assert.ok(begin>0 && end>begin);
test('one progress timer for concurrent F12 and hover requests',async()=>{
    let now=0,visible=0;
    const times=new Set();
    function advance(ms){
        const target=now+ms;
        for(;;){
            const timer=[...times].sort((a,b)=>a.time-b.time)[0];
            if(!timer || timer.time>target) break;
            times.delete(timer);
            now=timer.time;
            timer.callback();
        }
        now=target;
    }
    const child=Object.assign(new EventEmitter(),{
        stdin:new PassThrough(),stdout:new PassThrough(),stderr:new PassThrough(),exitCode:0
    });
    const sandbox={
        spawn:()=>child,python:'python',backend:'backend',path,readline:require('node:readline'),
        sessions:new Map(),log:{appendLine(){}},
        vscode:{
            workspace:{textDocuments:[],getConfiguration:()=>({get:()=>''})},
            window:{setStatusBarMessage(){visible++;return {dispose(){visible--;}};}}
        },
        setTimeout(callback,delay){
            const timer={callback,time:now+delay,unref(){}};
            times.add(timer);
            return timer;
        },
        clearTimeout(timer){times.delete(timer);}
    };
    const session=vm.runInNewContext(source.slice(begin,end)+'\nnew Session("test")',sandbox);
    const doc={uri:{fsPath:file},fileName:file,version:1};
    const req=op=>session.request(op,doc,{line:0,character:0},{});
    const f12=req('definition');
    const hover=req('hover');
    advance(45000);
    assert.equal(visible,1);
    assert.ok(!session.stopped);
    child.stdout.write('{"id":1,"value":"header"}\n');
    assert.equal(await f12,'header');
    assert.equal(visible,0);
    advance(90000);
    assert.ok(!session.stopped);
    child.stdout.write('{"id":2,"value":"type"}\n');
    assert.equal(await hover,'type');
    assert.equal(times.size,0);
    const stalled=req('definition');
    advance(120001);
    assert.equal(session.stopped,true);
    assert.equal(await stalled,undefined);
    assert.equal(visible,0);
    assert.equal(session.pending.size,0);
    child.stdout.end();
});