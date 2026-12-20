'use strict';
// Stable definition targets for active build flags and token boundaries.
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path');
const {pathToFileURL}=require('node:url');
const {adapter,base,exe}=require('./dev');
const {Clangd,key}=require(path.join(adapter,'clangd'));
const root=fs.mkdtempSync(path.join(base,'navigation-boundaries-dev-'));
const source=path.join(root,'sample.cpp');
const cdb=path.join(root,'compile_commands.json');
const clean=`#ifndef MODE
#error missing flag
#endif
#if MODE == 10
int mode = MODE;
#endif
namespace feature {}
#define IMPL(id) int tag_##id; const char *text_##id = #id
#define TAG(id) IMPL(id)
TAG(feature);
enum class Choice { selected };
#define PICK(id) constexpr auto id##_saved = Choice::id
PICK(selected);
#define FORWARD(x) (x)
int original;
int copied = FORWARD(original);
struct Pair { int a, b; };
void consume(int);
void use() {
  auto [first, second] = Pair{};
  auto local = first;
  consume(first);
  consume(local);
}
`;
const broken=clean.replace('Pair{}','absent()');
fs.writeFileSync(source,clean);
const entries=[1,10,1].map((value,i)=>({
    file:source,directory:root,output:path.join(root,'variant'+i+'.o'),
    command:'clang++ -std=c++23 -DMODE='+value+' -c "'+source+'"'
}));
const database=JSON.stringify(entries,null,2);
fs.writeFileSync(cdb,database);
const fileUri=pathToFileURL(source).href;
function at(text,fragment,word,from=0) {
    const lines=text.split('\n'),line=lines.findIndex((s,i)=>i>=from&&s.includes(fragment));
    assert(line>=0,fragment);
    const character=lines[line].indexOf(word);
    assert(character>=0,word);
    return {line,character};
}
async function run(active) {
    // The on-disk order is fixed. Two targets even have the same -D value.
    const selected={...entries[active??0]};
    if(active===null)delete selected.output;
    const project={root,directory:root,commands:[selected],modules:false};
    const c=new Clangd(exe,project,()=>{});
    async function expect(version,fragment,word,target,file=source) {
        const pos=at(version===2?broken:clean,fragment,word);
        for(const offset of [0,word.length-1]){
            const hits=await c.query('definition',source,version,{line:pos.line,character:pos.character+offset});
            const expected=target?[[key(file),target.line,target.character,target.character+word.length]]:[];
            assert.deepEqual(hits.map(h=>[key(h.path),h.range.start.line,h.range.start.character,h.range.end.character]),
                expected,fragment+' at '+offset+' (variant '+active+')');
        }
    }
    try {
        await c.ready;
        c.update(source,1,clean,false);
        await c.request('sync',null);
        const command=active===null?null:
            at(database,'-DMODE=','MODE',at(database,'variant'+active+'.o','variant').line);
        await expect(1,'#ifndef MODE','MODE',command,cdb);
        await expect(1,'#if MODE','MODE',command,cdb);
        if(active!==1)return;
        await expect(1,'int mode','MODE',command,cdb);
        await expect(1,'TAG(feature)','feature',null);
        await expect(1,'TAG(feature)','TAG',at(clean,'#define TAG','TAG'));
        await expect(1,'PICK(selected)','selected',at(clean,'enum class Choice','selected'));
        await expect(1,'FORWARD(original)','original',at(clean,'int original','original'));
        c.update(source,2,broken,true);
        await expect(2,'consume(first)','first',null);
        await expect(2,'consume(local)','local',null);
        await expect(2,'consume(first)','consume',at(clean,'void consume','consume'));
        await c.request('sync',null);
        const d=c.diagnostics.get(fileUri);
        assert.equal(Number(d?.version),2);
        assert(d.diagnostics.some(x=>x.severity===1&&x.message.includes('absent')));
        c.update(source,3,clean,false);
        await expect(3,'consume(first)','first',at(clean,'auto [first','first'));
        await expect(3,'consume(local)','local',at(clean,'auto local','local'));
    } finally {
        c.dispose();
        await c.exited;
    }
}
(async()=>{
    for(const active of [1,2,0,null])await run(active);
    console.log('PASS active target, macro expansion, invalid arguments and recovery',root);
})().catch(e=>{console.error(e);process.exitCode=1;});
