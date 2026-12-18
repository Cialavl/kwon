'use strict';
// Direct F12 in the physical SDK, including headers shadowed by Clang builtins.
const assert=require('node:assert/strict');
const fs=require('node:fs'), path=require('node:path');
const {adapter,base,exe}=require('./dev');
const {Clangd,key}=require(path.join(adapter,'clangd'));
const snapshot=path.resolve('build/mkvoc_type_probe/stdlib-f12/native');
const manifest=JSON.parse(fs.readFileSync(path.join(snapshot,'manifest.json')));
const files=new Map(manifest.files.map(f=>[path.basename(f.path),f.path]));
const read=f=>fs.readFileSync(f,'utf8').replace(/^\uFEFF/,'').replace(/\r\n/g,'\n');
const root=fs.mkdtempSync(path.join(base,'dev-stl-context-'));
const main=path.join(root,'main.cpp');
const cl=path.resolve(manifest.vc,'../bin/Hostx64/x64/cl.exe');
const commands=[{file:main,directory:root,arguments:[cl,'/nologo','/TP','/std:c++23','/MT','/EHsc','/utf-8','/permissive-','/c',main]}];
fs.writeFileSync(main,'#include <intrin.h>\n#include <safeint.h>\n');
const log=fs.createWriteStream(path.join(root,'clangd.log'));
const client=new Clangd(exe,{root,directory:root,commands},chunk=>log.write(chunk));
const result=[];
async function check(file,text,version,needle,word,expected,dirty=false){
    const start=text.indexOf(needle);
    assert.ok(start>=0 && needle.includes(word),needle);
    const offset=start+needle.indexOf(word);
    const line=text.slice(0,offset).split('\n').length-1;
    const character=offset-text.lastIndexOf('\n',offset-1)-1;
    client.update(file,version,text,dirty);
    const hits=await client.query('definition',file,version,{line,character});
    const targets=hits.map(h=>{
        const {start:s,end:e}=h.range;
        const targetText=key(h.path)===key(file)?text:read(h.path);
        return [path.basename(h.path),s.line+1,targetText.split('\n')[s.line].slice(s.character,e.character)];
    });
    console.log(path.basename(file),line+1,word,JSON.stringify(targets).slice(0,260));
    const ok=hits.length===1 && key(hits[0].path)===key(expected) && targets[0][2]===word;
    result.push({file,line:line+1,word,expected,targets,ok});
}
async function run(){
    console.log(root);
    try{
        await client.ready;
        await client.request('sync',null);
        for(const [name,needle,word,decl] of [
            ['zmmintrin.h','__m256  __cdecl _mm512_castps512_ps256','__m256','immintrin.h'],
            ['zmmintrin.h','_mm512_broadcast_i32x2(__m128i)','__m128i','emmintrin.h'],
            ['zmmintrin.h','#ifndef _INCLUDED_IMM','_INCLUDED_IMM','immintrin.h'],
            ['zmmintrin.h','(v2), _MM_FROUND_CUR_DIRECTION)','_MM_FROUND_CUR_DIRECTION','smmintrin.h'],
            ['zmmintrin.h','(v2), _CMP_EQ_OS)','_CMP_EQ_OS','immintrin.h'],
            ['immintrin.h','_bnd_set_ptr_bounds(const void *, size_t)','size_t','vcruntime.h'],
            ['ammintrin.h','__m128 _mm_macc_ps','__m128','xmmintrin.h'],
            ['safeint_internal.h','return SafeIntNoError;','SafeIntNoError','safeint.h'],
            ['safeint_internal.h','#if _SAFEINT_USE_ANSI_CONVERSIONS','_SAFEINT_USE_ANSI_CONVERSIONS','safeint.h'],
            ['safeint_internal.h','_SAFEINT_UNSIGNED_NEGATION_BEHAVIOR();','_SAFEINT_UNSIGNED_NEGATION_BEHAVIOR','safeint.h'],
        ]){
            const f=files.get(name);
            await check(f,read(f),1,needle,word,files.get(decl));
        }
        // A new unsaved snapshot must not reuse bindings at the old coordinates.
        const header=files.get('zmmintrin.h');
        const edited=read(header).replace('_mm512_broadcast_i32x2(__m128i)','_mm512_broadcast_i32x2(__m256i)');
        await check(header,edited,2,'_mm512_broadcast_i32x2(__m256i)','__m256i',files.get('immintrin.h'),true);
        for(const f of [header,files.get('immintrin.h'),files.get('ammintrin.h'),files.get('safeint_internal.h')])client.close(f);
        const local=path.join(root,'zmmintrin.h');
        const text='struct LocalVector {};\nLocalVector example;\n';
        fs.writeFileSync(local,text);
        await check(local,text,1,'LocalVector example','LocalVector',local);
        client.close(local);
    }finally{
        client.dispose();
        await client.exited;
        log.end();
        fs.writeFileSync(path.join(root,'results.json'),JSON.stringify(result,null,2));
    }
    assert.ok(result.length===12 && result.every(r=>r.ok),'see '+root);
    console.log('PASS dev STL context',result.length);
}
run().catch(e=>{console.error(e);process.exitCode=1;});
