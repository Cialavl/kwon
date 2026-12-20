'use strict';
// Definition targets are the exact token ranges marked below. In particular,
// neither the enclosing scope nor a same-named symbol is a valid substitute.
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path');
const {adapter,base,exe}=require('./dev');
const {Clangd,key}=require(path.join(adapter,'clangd'));
const {indexErrors}=require('./auditChecks');
const root=fs.mkdtempSync(path.join(base,'qualified-navigation-'));
const marks=new Map();
function source(name,text) {
    const file=path.join(root,name);
    let code='';
    for (const part of text.split(/(\[\w+:\w+\])/)) {
        const match=/^\[(\w+):(\w+)\]$/.exec(part);
        if (!match) { code+=part;continue; }
        const [,id,word]=match,lines=code.split('\n');
        const line=lines.length-1,character=lines[line].length;
        assert.ok(!marks.has(id),id);
        marks.set(id,{file,word,line,character});
        code+=word;
    }
    fs.writeFileSync(file,code);
    return file;
}
const local=source('local.cpp',`
namespace outer { namespace [original:real] { struct Entry {}; } }
namespace [alias:local] = outer::[rhs:real];
namespace also = [chain:local];
namespace real = outer::[same:real];
[use:local]::Entry entry;
struct [arg:Param] {};
using [type:Word] = unsigned long;
#define CALL __stdcall
namespace {
using Proc = void (CALL *)([first:Param] *, const [second:Word] **);
struct Wrapper { using Invoker = void (CALL *)([nested:Word]); };
}
struct Item { int [member:value]; };
struct Container { union { Item [field:payload]; }; };
#define OFFSET(T,F) __builtin_offsetof(T,F)
auto n = OFFSET(Container, [offset:payload].[tail:value]);
struct _GUID {};
struct __declspec(uuid("00000000-0000-0000-0000-000000000001")) [object:Object] {};
void [consume:consume](const _GUID &);
void test() { [call:consume]([op:__uuidof]([operand:Object])); }
template<class [param:T]> auto ptr() { return &[qual:T]::[addr:value]; }
auto pointer = ptr<Item>();
struct Other { int value; };
auto never = [](auto &item) { return item.[unknown:value]; };
template<class T> auto unused() { return &T::[missing:value]; }
template<class T> auto unknown(T &t) { return t.[unknownRef:value]; }
template<class T> auto unknownPtr(T *t) { return t->[unknownPtr:value]; }
template<class T> auto known(Item t) { return t.[known:value]; }
template<class T> auto inner() { return sizeof(typename T::[innerRef:Inner]); }
struct Nested { struct [tag:Inner] {}; };
auto size = inner<Nested>();
`);
const api=source('api.cppm',`export module sample;
export template<class T> struct Access {
    using Type = typename T::[typeRef:Type];
    using Kind = typename T::Kind;
    static int get() { return T::[function:read](Kind::[enumRef:chosen]); }
};
export template<class T> int call() {
    using Type = typename T::[localRef:Type];
    return T::[constant:id] + Access<T>::get();
}
export struct Home {
    using [HomeType:Type] = int;
    enum class Kind { [HomeEnum:chosen] };
    static constexpr int [HomeId:id] = 3;
    static int [HomeFunc:read](Kind) { return 1; }
};
export int inProducer() { return call<Home>(); }
`);
function consumer(id) {
    return source(id+'.cpp',`import sample;
struct ${id} {
    using [${id}Type:Type] = int;
    enum class Kind { [${id}Enum:chosen] };
    static constexpr int [${id}Id:id] = 1;
    static int [${id}Func:read](Kind) { return 0; }
};
int use${id}() { return call<${id}>(); }
`);
}
const left=consumer('Left'),right=consumer('Right');
const files=[local,api,left,right];
const commands=files.map(file=>({file,directory:root,
    arguments:['clang++','-std=c++23','-fms-extensions','-c',file]}));
const project={root,directory:root,commands,modules:true,targets:{
    targets:[{id:'app',files,dependencies:[]}],
    imports:[left,right].map(file=>[file,'sample',api])
}};
const checks={
    rhs:['original'],chain:['alias'],same:['original'],use:['alias'],
    first:['arg'],second:['type'],nested:['type'],offset:['field'],tail:['member'],
    call:['consume'],op:[],operand:['object'],qual:['param'],addr:['member'],unknown:[],missing:[],
    unknownRef:[],unknownPtr:[],known:['member'],innerRef:['tag'],
    typeRef:['LeftType','RightType','HomeType'],localRef:['LeftType','RightType','HomeType'],
    constant:['LeftId','RightId','HomeId'],function:['LeftFunc','RightFunc','HomeFunc'],
    enumRef:['LeftEnum','RightEnum','HomeEnum']
};
const loc=(f,l,c,endLine,endColumn)=>[key(f),l,c,endLine,endColumn].join(':');
async function run(phase) {
    let log='';
    const client=new Clangd(exe,project,s=>{log+=s;});
    const failures=[];
    try {
        await client.ready;
        await client.request('sync',null);
        for (const file of [local,api]) {
            client.update(file,1,fs.readFileSync(file,'utf8'),false);
            await client.query('tokens',file,1,null);
        }
        for (const [id,expected] of Object.entries(checks)) {
            const {file,word,line,character}=marks.get(id);
            const targets=expected.map(name=>{
                const t=marks.get(name);
                assert.equal(t.word,word);
                return loc(t.file,t.line,t.character,t.line,t.character+t.word.length);
            }).sort();
            for (const delta of new Set([0,Math.floor(word.length/2)])) {
                const hits=await client.query('definition',file,1,{line,character:character+delta});
                const actual=hits.map(({path:p,range:{start:s,end:e}})=>
                    loc(p,s.line,s.character,e.line,e.character)).sort();
                if (JSON.stringify(actual)!==JSON.stringify(targets))
                    failures.push({id,delta,actual,targets});
            }
        }
        assert.deepEqual(indexErrors(log),[]);
        assert.deepEqual(failures,[],phase+' definition mismatch');
    } finally {
        client.dispose();
        await client.exited;
        fs.writeFileSync(path.join(root,phase+'.log'),log);
    }
}
(async()=>{
    await run('cold');
    await run('warm');
    console.log('PASS qualified navigation, cold and warm',root);
})().catch(e=>{console.error(root,e);process.exitCode=1;});
