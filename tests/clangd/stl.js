'use strict';
// Focused native navigation against the recorded MSVC STL headers.
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path');
const {adapter,exe,base}=require('./dev');
const {Clangd,key}=require(path.join(adapter,'clangd'));
const manifest=JSON.parse(fs.readFileSync('build/mkvoc_type_probe/stdlib-f12/native/manifest.json','utf8'));
const files=new Map(manifest.files.map(f=>[path.basename(f.path),f]));
const forwards={array:'utility',span:'span',basic_string_view:'__msvc_formatter.hpp'};
const types=[
    ['vector','<int>','vector'],['array','<int,2>','array'],['span','<int>','span'],
    ['optional','<int>','optional'],['expected','<int,int>','expected'],
    ['basic_string_view','<char>','__msvc_string_view.hpp']
];
async function run(){
    const root=fs.mkdtempSync(path.join(base,'stl-'));
    const source=types.map(([name])=>'#include <'+(name==='basic_string_view'?'string_view':name)+'>')
        .concat(types.map(([name,args],i)=>'std::'+name+args+' item'+i+';')).join('\n')+'\n';
    const file=path.join(root,'stl.cpp');
    fs.writeFileSync(file,source);
    const include=path.dirname(files.get('vector').path);
    const cl=path.resolve(include,'../bin/Hostx64/x64/cl.exe');
    const commands=[{directory:root,file,arguments:[cl,'/std:c++23','/EHsc','/I'+include,'/c',file]}];
    const log=path.join(root,'clangd.log');
    console.log(root,include);
    const client=new Clangd(exe,{root,commands,directory:root},data=>fs.appendFileSync(log,data));
    const report=[];
    try {
        await client.ready;
        client.update(file,1,source);
        await client.request('sync',null);
        for (const [i,[word,,header]] of types.entries()){
            const expected=files.get(header);
            assert.equal(fs.statSync(expected.path).size,expected.size,header);
            const position={line:types.length+i,character:6};
            const hits=await client.navigate('declaration',file,1,position);
            const defs=await client.navigate('definition',file,1,position);
            const check=(h,header,forward)=>{
                if (!h) return false;
                const target=h.path, pinned=files.get(header);
                if (key(target)!==key(pinned.path) || fs.statSync(target).size!==pinned.size) return false;
                const line=fs.readFileSync(target,'utf8').split('\n')[h.range.start.line];
                return line.slice(h.range.start.character,h.range.end.character)===word &&
                    (forward ? line.trimEnd().endsWith(';') : !line.trimEnd().endsWith(';'));
            };
            const declOK=hits.length===1 && check(hits[0],forwards[word] || header,!!forwards[word]);
            const defOK=defs.length===1 && check(defs[0],header,false);
            report.push({word,header,hits,defs,declOK,defOK,ok:declOK && defOK});
            console.log(word,'declaration',declOK,'definition',defOK,defs[0]?.range.start.line+1);
        }
    } finally {
        client.dispose();
        await client.exited;
        fs.writeFileSync(path.join(root,'results.json'),JSON.stringify(report,null,2));
    }
    assert.doesNotMatch(fs.readFileSync(log,'utf8'),/Failed to compile|Indexing .* failed|Failed to write/);
    assert.ok(report.every(r=>r.ok));
    console.log('PASS MSVC C++23 STL',report.length);
}
run().catch(e=>{console.error(e);process.exitCode=1;});
