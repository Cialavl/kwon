'use strict';
// Missing commands, a module name colliding with a namespace and a header
// instantiated by two independent targets. Never use an installed server.
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path');
const {adapter,base,exe}=require('./dev');
const {Clangd,key}=require(path.join(adapter,'clangd'));
const {loadProject}=require(path.join(adapter,'project'));
const {indexErrors}=require('./auditChecks');
const root=fs.mkdtempSync(path.join(base,'context-dev-'));
function put(name,code) {
    const file=path.join(root,name);
    fs.writeFileSync(file,code);
    return file;
}
const api=put('api.cppm','export module sample.detail;\nexport namespace sample::detail { struct Item { int id; }; }\n'+
    'export struct Destination { int id; };\n');
const implementation=put('api.cpp','module sample.detail;\n');
const fragment=put('view.inc','inline void copy(sample::detail::Item x, Destination& y) { y.id = x.id; }\n');
const generic=put('shared.h','template<class T> int get(T t) { return t.value; }\n'+
    'template<class T> int unused(T t) { return t.value; }\n');
const types=put('types.h','namespace base { struct Record {}; using Count = int; }\n'+
    'namespace base { template<class T> class Box; template<class T> class Box {}; }\n');
const aliases=put('aliases.h','namespace demo { using Alias = lib::Record; void f(lib::Count count); }\n'+
    'void take(base::Box<int>);\n');
const main=put('main.cpp','import sample.detail;\n#include "view.inc"\n#include "shared.h"\n'+
    'struct Left { int value; };\nint one() { return get(Left{}); }\n'+
    '#include "types.h"\nnamespace lib { using namespace base; }\n#include "aliases.h"\n');
const extra=put('extra.cpp','#include "shared.h"\n#ifdef RIGHT\nstruct Right { int value; };\n'+
    'int two() { return get(Right{}); }\n#else\n#error wrong command\n#endif\n'+
    '#include "types.h"\nnamespace lib { using base::Record; using base::Count; }\n#include "aliases.h"\n');
const decoy=put('decoy.cpp','struct Other { int value; };\n');
function build(name,files,mode='Release') {
    const directory=path.join(root,name);
    fs.mkdirSync(directory);
    put(name+'/CMakeCache.txt','CMAKE_HOME_DIRECTORY:INTERNAL='+root+'\n'+
        'CMAKE_GENERATOR:INTERNAL=Ninja\nCMAKE_BUILD_TYPE:STRING='+mode+'\nCMAKE_CXX_COMPILER:FILEPATH=clang++\n');
    put(name+'/compile_commands.json',JSON.stringify(files.map(([file,target,...flags])=>({
        directory,file,target,arguments:['clang++','-std=c++23',...flags,'-c',file]
    }))));
    return directory;
}
const primary=build('primary',[[api,'first'],[main,'first'],[implementation,'first']]);
const add=build('optional',[[main,'duplicate','-DUNWANTED'],[extra,'second','-DRIGHT']]);
const rejected=build('incompatible',[[decoy,'other']],'Debug');
async function check(phase,project) {
    let log='';
    const c=new Clangd(exe,project,s=>{log+=s;});
    function point(file,line,word,offset=0) {
        const text=fs.readFileSync(file,'utf8');
        const character=text.split('\n')[line].indexOf(word);
        assert(character>=0);
        return [key(file),line,character+offset];
    }
    async function query(file,line,word,offset=0) {
        const character=point(file,line,word,offset)[2];
        c.update(file,1,fs.readFileSync(file,'utf8'),false);
        const hits=await c.query('definition',file,1,{line,character});
        c.close(file);
        return hits.map(x=>[key(x.path),x.range.start.line,x.range.start.character]).sort();
    }
    try {
        await c.ready;
        await c.request('sync',null);
        assert.deepEqual(await query(generic,0,'value'),[[key(extra),2,19],[key(main),3,18]].sort());
        assert.deepEqual(await query(generic,1,'value'),[]);
        assert.deepEqual(await query(fragment,0,'y.id',2),[point(api,2,'id')]);
        assert.deepEqual(await query(fragment,0,'x.id',2),[point(api,1,'id')]);
        assert.deepEqual(await query(aliases,0,'Record'),[point(types,0,'Record')]);
        assert.deepEqual(await query(aliases,0,'Count'),[point(types,0,'Count')]);
        assert.deepEqual(await query(aliases,0,'Alias'),[point(aliases,0,'Alias')]);
        assert.deepEqual(await query(aliases,0,'lib'),[point(extra,8,'lib')]);
        assert.deepEqual(await query(aliases,1,'Box'),[point(types,1,'Box {}')]);
        assert.deepEqual(await query(api,0,'sample'),[]);
        assert.deepEqual(await query(api,0,'detail'),[]);
        assert.deepEqual(await query(main,0,'detail'),[[key(api),0,14]]);
        assert.deepEqual(await query(implementation,0,'detail'),[[key(api),0,14]]);
        c.update(main,2,'void f() { Unknown variable; }',true);
        assert.deepEqual(await c.query('definition',main,2,{line:0,character:11}),[]);
        c.close(main);
        assert.deepEqual(indexErrors(log),[]);
    } finally {
        c.dispose();
        await c.exited;
        fs.writeFileSync(path.join(root,phase+'.log'),log);
    }
}
(async()=>{
    const settings={buildDirectory:primary,additionalBuildDirectories:[rejected,add]};
    const project=await loadProject(root,settings);
    assert.deepEqual(project.commands.map(c=>c.file),[api,main,implementation,extra]);
    assert(!project.commands[1].arguments.includes('-DUNWANTED'));
    assert(project.commands[3].arguments.includes('-DRIGHT'));
    assert.equal(project.warnings.length,1);
    assert.equal((await loadProject(root,{buildDirectory:primary})).commands.length,3);
    await check('cold',project);
    await check('warm',project);
    console.log('PASS context navigation',root);
})().catch(e=>{console.error(root,e);process.exitCode=1;});
