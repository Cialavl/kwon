'use strict';
// Exercise native definition requests, including the exact candidate set.
// Use two consumers of the same interface and a third, unrelated member.
const assert=require('node:assert/strict');
const {pathToFileURL}=require('node:url');
const fs=require('node:fs'),path=require('node:path');
const {adapter,base,exe}=require('./dev');
const {Clangd,key}=require(path.join(adapter,'clangd'));
const {indexErrors}=require('./auditChecks');
const root=fs.mkdtempSync(path.join(base,'member-navigation-'));
function write(name,text) {
    const file=path.join(root,name);
    fs.writeFileSync(file,text);
    return file;
}
const api=write('model.cppm',`export module sample.model;
export struct Left { int value; };
export struct Right { int value; };
export struct Unrelated { int value; };
export template<class T> int read(T t) { return t.value; }
`);
const consume=(fn,type)=>`import sample.model;
namespace { using Local = ${type}; }
int ${fn}() { return read(Local{}); }
`;
const left=write('left.cpp',consume('one','Left'));
const right=write('right.cpp',consume('two','Right'));
const local=write('local.cpp',`struct Data { template<int> int item() { return 3; } };
int use() {
    auto get = [](auto t) { return t.template item<1>(); };
    return get(Data{});
}
int version = APP_VERSION;
enum class Option { selected };
#define PICK(key) constexpr auto key##_saved = Option::key
PICK(selected);
using Handler = void (*)(Data *, Option);
`);
const files=[api,left,right,local];
const commands=files.map(file=>({file,directory:root,arguments:[
    'clang++','-std=c++23',...(file===local?['-DAPP_VERSION=2']:[]),'-c',file
]}));
const cdb=write('compile_commands.json',JSON.stringify(commands.map(({file,directory,arguments:args})=>
    ({file,directory,command:args.slice(0,-1).join(' ')+' "'+file+'"'})),null,2));
const project={root,directory:root,commands,modules:true,targets:{
    targets:[{id:'app',files,dependencies:[]}],
    imports:[left,right].map(file=>[file,'sample.model',api])
}};
function position(file,fragment,word) {
    const lines=fs.readFileSync(file,'utf8').split('\n');
    const line=lines.findIndex(l=>l.includes(fragment));
    assert.ok(line>=0 && line===lines.findLastIndex(l=>l.includes(fragment)),fragment);
    const character=lines[line].indexOf(word);
    assert.ok(character>=0,word);
    return {line,character};
}
async function run(phase,expected) {
    let log='';
    const client=new Clangd(exe,project,s=>{log+=s;});
    const check=async(file,fragment,word,targets)=>{
        client.update(file,1,fs.readFileSync(file,'utf8'),false);
        const hits=await client.query('definition',file,1,position(file,fragment,word));
        const location=(f,p)=>[key(f),p.line,p.character].join(':');
        assert.deepEqual(hits.map(h=>location(h.path,h.range.start)).sort(),
            targets.map(([f,s])=>location(f,position(f,s,word))).sort(),phase+' '+fragment);
        for (const {path:file,range:{start,end}} of hits) {
            assert.equal(start.line,end.line);
            assert.equal(end.character-start.character,word.length);
        }
    };
    const members=types=>check(api,'return t.value','value',types.map(t=>[api,'struct '+t]));
    try {
        await client.ready;
        await client.request('sync',null);
        // The client can have cached tokens and request symbolInfo first.
        client.update(local,1,fs.readFileSync(local,'utf8'),false);
        const symbols=await client.request('textDocument/symbolInfo',{
            textDocument:{uri:pathToFileURL(local).href},
            position:position(local,'int version','version')
        });
        assert.ok(symbols.some(s=>s.name==='version'));
        await members(expected);
        await check(left,'import sample','sample.model',[[api,'export module']]);
        await check(left,'return read','Local',[[left,'using Local']]);
        await check(right,'return read','Local',[[right,'using Local']]);
        await check(local,'t.template','item',[[local,'struct Data']]);
        await check(local,'int version','APP_VERSION',[[cdb,'-DAPP_VERSION']]);
        await check(local,'PICK(selected)','selected',[[local,'enum class Option']]);
        await check(local,'using Handler','Data',[[local,'struct Data']]);
        if (phase==='warm') {
            assert.doesNotMatch(log,/ Indexed .+ symbols/);
            client.close(right);
            write('right.cpp',consume('two','Left'));
            client.changed([{file:right,type:2}]);
            await client.request('sync',null);
            await members(['Left']);
        }
        assert.deepEqual(indexErrors(log),[]);
    } finally {
        client.dispose();
        await client.exited;
        fs.writeFileSync(path.join(root,phase+'.log'),log);
    }
}
async function main() {
    await run('cold',['Left','Right']);
    await run('warm',['Left','Right']);
    await run('restart',['Left']);
    console.log('PASS member navigation, module, aliases and command-line macro',root);
}
main().catch(e=>{console.error(e);process.exitCode=1;});
