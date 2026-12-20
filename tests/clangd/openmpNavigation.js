'use strict';
// Keep OpenMP enabled. Ignoring the pragmas would hide selection failures.
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path');
const {adapter,base,exe}=require('./dev');
const {Clangd,key}=require(path.join(adapter,'clangd'));
const {indexErrors}=require('./auditChecks');

const text=`#ifdef _OPENMP
using Index = int;
int twice(int x) { return 2 * x; }
void run(int* out, int workers, int value) {
    #pragma omp parallel num_threads(workers)
    {
        int value = 7;
        #pragma omp for
        for (Index i = 0; i < 16; ++i)
            out[i] = twice(value);
        #pragma omp barrier
    }
    #pragma omp parallel for
    for (int i = 0; i < 16; ++i)
        out[i] += value;
    out[0] = value;
}
#endif
`;
const lines=text.split('\n');
function at(fragment,word) {
    const line=lines.findIndex(s=>s.includes(fragment));
    assert.ok(line>=0 && lines.findLastIndex(s=>s.includes(fragment))===line,fragment);
    // The first occurrence on a for line is the loop variable declaration.
    const character=lines[line].search(new RegExp('\\b'+word+'\\b'));
    assert.notEqual(character,-1,word);
    return {line,character};
}

async function main() {
    const root=fs.mkdtempSync(path.join(base,'openmp-navigation-'));
    const file=path.join(root,'parallel.cpp');
    fs.writeFileSync(file,text);
    const commands=[{file,directory:root,arguments:['cl.exe','/TP','/std:c++latest','/openmp','/c',file]}];
    let log='';
    const client=new Clangd(exe,{root,directory:root,commands},s=>{log+=s;});
    try {
        await client.ready;
        client.update(file,1,text,false);
        const checks=[
            ['workers','num_threads','void run'],
            ['Index','for (Index','using Index'],
            ['i','out[i] =','for (Index'],
            ['i','out[i] +=','for (int'],
            ['twice','out[i] =','int twice'],
            ['out','out[i] =','void run'],
            ['value','out[i] =','int value = 7'],
            ['value','out[i] +=','void run'],
            ['value','out[0]','void run'],
        ];
        for(const [word,use,decl] of checks) {
            const hits=await client.query('definition',file,1,at(use,word));
            assert.deepEqual(hits.map(h=>[key(h.path),h.range.start]),
                [[key(file),at(decl,word)]],use+' -> '+word);
        }
        await client.request('sync',null);
        assert.deepEqual(indexErrors(log),[]);
        console.log('PASS OpenMP F12',checks.length,root);
    } finally {
        client.dispose();
        await client.exited;
        fs.writeFileSync(path.join(root,'provider.log'),log);
    }
}
main().catch(e=>{console.error(e);process.exitCode=1;});
