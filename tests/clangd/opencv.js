'use strict';
// One real OpenCV TU. Keep its frozen input and original database read-only.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {adapter,exe,base}=require('./dev');
const {Clangd}=require(path.join(adapter,'clangd'));
const root=path.resolve('build/mkvoc_type_probe/functional/opencv-5.1.0/workspace');
const file=path.join(root,'modules/core/llvm/arithm.cpp');
const commands=JSON.parse(fs.readFileSync(path.join(root,'build/compile_commands.json'),'utf8'))
    .filter(c=>c.file===file);
assert.equal(commands.length,1);
const text=fs.readFileSync(file,'utf8');
const directory=path.join(base,'opencv');
fs.mkdirSync(directory,{recursive:true});
const client=new Clangd(exe,
    {root,directory,commands,variant:'',modules:false},s=>process.stderr.write(s));
async function main() {
    await client.ready;
    client.update(file,1,text);
    await client.request('sync',null);
    const lookup=async(row,word)=>{
        const character=text.split('\n')[row-1].indexOf(word);
        assert.ok(character>=0);
        const hits=await client.navigate('definition',file,1,{line:row-1,character:character+2});
        console.log(row,word,hits.map(h=>[path.relative(root,h.path),h.range.start.line+1]));
        return hits;
    };
    const precomp=await lookup(50,'precomp.hpp');
    const macro=await lookup(469,'CV_MAT_DEPTH');
    const opencl=await lookup(92,'CV_MAT_DEPTH');
    // The selected SDK's cvconfig.h enables HAVE_OPENCL on Windows.
    // Only the __APPLE__ branch is excluded at this point.
    const inactive=await lookup(336,'CV_16U');
    assert.equal(precomp[0]?.path,path.join(path.dirname(file),'precomp.hpp'));
    assert.equal(macro[0]?.path,path.join(root,'modules/core/include/opencv2/core/hal/interface.h'));
    assert.equal(macro[0].range.start.line,72);
    assert.deepEqual(opencl,macro);
    assert.deepEqual(inactive,[]);
}
main().catch(e=>{console.error(e);process.exitCode=1;}).finally(()=>client.dispose());
