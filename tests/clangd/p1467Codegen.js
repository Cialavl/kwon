'use strict';
// Backend lowering smoke test for the already-supported extended float subset.
const {spawnSync}=require('node:child_process');
const fs=require('node:fs'), path=require('node:path');
const {base,dev}=require('./dev');
const failedProcess=require('./frontendProcess');
const clang=process.env.KWON_CLANGXX || path.join(dev,'native/clangd/bin/clang.exe');
const dir=path.join(base,'p1467-codegen'); fs.mkdirSync(dir,{recursive:true});
const file=path.join(dir,'probe.cpp'), obj=path.join(dir,'probe.obj');
fs.writeFileSync(file,[
  '#include <cstdarg>',
  '_Float32 f32_add(_Float32 a,_Float32 b){return a+b;}',
  '_Float64 f64_widen(_Float32 a){return a;}',
  '_Float128 f128_add(_Float128 a,_Float128 b){return a+b;}',
  '_Float32 f32_lit(){return 1.0f32;}',
  '_Complex _Float32 cf32_add(_Complex _Float32 a,_Complex _Float32 b){return a+b;}',
  '_Complex _Float64 cf64_add(_Complex _Float64 a,_Complex _Float64 b){return a+b;}',
  '_Complex _Float128 cf128_add(_Complex _Float128 a,_Complex _Float128 b){return a+b;}',
  '_Complex _Float16 cadd(_Complex _Float16 a, _Complex _Float16 b) { return a + b; }',
  '_Complex __bf16 cbf_add(_Complex __bf16 a, _Complex __bf16 b) { return a + b; }',
  '__bf16 bf_add(__bf16 a, __bf16 b) { return a + b; }',
  '_Float16 h_add(_Float16 a, _Float16 b) { return a + b; }',
  'double widen(__bf16 a) { return a; }',
  '__bf16 bf_vararg(int n, ...) { va_list ap; va_start(ap,n); __bf16 r=__bf16(va_arg(ap,double)); va_end(ap); return r; }',
  '_Complex __bf16 cbf_vararg(int n, ...) { va_list ap; va_start(ap,n); _Complex __bf16 r=va_arg(ap,_Complex __bf16); va_end(ap); return r; }',
].join('\n'));
const r=spawnSync(clang,['-std=c++23','-c',file,'-o',obj],{encoding:'utf8'});
const out=(r.stdout||'')+(r.stderr||'');
if(failedProcess(r)||r.status!==0||!fs.existsSync(obj)||out.includes('error:')){
  console.error('FAIL P1467 codegen lowering',r.status,out.slice(0,1200));process.exit(1);
}
console.log('PASS P1467 codegen lowering: _Float32/_Float64/_Float128 and complex 16/32/64/128/bf16 arithmetic/varargs, widening');
