'use strict';
// Partial P1467R9 <stdfloat>: aliases only for actually supported extended types.
const {spawnSync}=require('node:child_process');
const fs=require('node:fs');
const path=require('node:path');
const {base,dev}=require('./dev');
const failedProcess=require('./frontendProcess');
const clang=process.env.KWON_CLANGXX || path.join(dev,'native/clangd/bin/clang.exe');
if(!fs.existsSync(clang)) throw new Error('missing clang: '+clang);
const dir=path.join(base,'p1467-stdfloat'); fs.mkdirSync(dir,{recursive:true});
let failed=0;
function run(name,source,args,ok,expectText){
  const file=path.join(dir,name+'.cpp'); fs.writeFileSync(file,source);
  const r=spawnSync(clang,[...args,'-fsyntax-only',file],{encoding:'utf8'});
  const out=(r.stdout||'')+(r.stderr||'');
  if(failedProcess(r)||(r.status===0)!==ok||(expectText&&!out.includes(expectText))){
    console.error('FAIL',name,r.status,expectText||'',out.slice(0,1200));++failed;
  } else console.log('PASS',name);
}
run('stdfloat-supported-aliases',`#include <stdfloat>
static_assert(__is_same(std::float16_t, _Float16));
static_assert(__is_same(std::bfloat16_t, __bf16));
static_assert(__is_same(std::float32_t, _Float32));
static_assert(__is_same(std::float64_t, _Float64));
static_assert(__is_same(std::float128_t, _Float128));
static_assert(!__is_same(std::float32_t, float) && !__is_same(std::float64_t, double));
std::float32_t a32 = 1.0f32; std::float64_t a64 = 2.0f64; std::float128_t a128 = 3.0f128;
std::float16_t a = 1.0f16;
std::bfloat16_t b = 2.0bf16;
constexpr double widen = 1.0f16;
double widen2 = 1.0bf16;
`,['-std=c++23'],true);
run('stdfloat-cxx23-macros',`#if !defined(__STDCPP_FLOAT32_T__) || !defined(__STDCPP_FLOAT64_T__) || !defined(__STDCPP_FLOAT128_T__)
#error missing float32/64/128 macros
#endif
`,['-std=c++23'],true);
run('stdfloat-pre-cxx23',`#include <stdfloat>
`,['-std=c++20'],false,'<stdfloat> is only available in C++23 and later');
if(failed) process.exit(1);
console.log('PASS P1467 stdfloat partial header probes (3)');
