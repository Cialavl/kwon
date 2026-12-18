'use strict';
// P1467R9 frontend subset checks (GCC/P1467 reference): existing _Float16 and
// __bf16 types, literal suffixes f16/F16/bf16/BF16, and rejection of integer suffix.
const {spawnSync}=require('node:child_process');
const fs=require('node:fs');
const path=require('node:path');
const {base,dev}=require('./dev');
const failedProcess=require('./frontendProcess');
const clang=process.env.KWON_CLANGXX || path.join(dev,'native/clangd/bin/clang.exe');
if(!fs.existsSync(clang)) throw new Error('missing clang: '+clang);
const dir=path.join(base,'p1467');
fs.mkdirSync(dir,{recursive:true});
let failed=0;
function run(name,source,expectOk,expectText){
  const file=path.join(dir,name+'.cpp');
  fs.writeFileSync(file,source);
  const r=spawnSync(clang,['-std=c++23','-fsyntax-only',file],{encoding:'utf8'});
  const out=(r.stdout||'')+(r.stderr||'');
  const ok=r.status===0;
  if(failedProcess(r)||ok!==expectOk||(expectText&&!out.includes(expectText))){
    console.error('FAIL',name,r.status,expectText||'',out.slice(0,1200));++failed;
  } else console.log('PASS',name);
}
run('p1467-f16-bf16-suffixes',`constexpr _Float16 a = 1.0f16;
constexpr _Float16 b = 2.0F16;
constexpr __bf16 c = 3.0bf16;
constexpr __bf16 d = 4.0BF16;
static_assert(__is_same(decltype(a), const _Float16));
static_assert(__is_same(decltype(c), const __bf16));
__bf16 add(__bf16 x, __bf16 y) { return x + y; }
`,true);
run('p1467-bf16-ast',`constexpr __bf16 c = 3.0bf16;
`,true);
run('p1467-integer-bf16-negative',`int x = 1bf16;
`,false,"invalid digit 'b' in decimal constant");
run('p1467-bf16-to-double',`double x = 1.0bf16;
static_assert(sizeof(x) == 8);
`,true);
if(failed) process.exit(1);
console.log('PASS P1467 frontend subset probes (4)');
