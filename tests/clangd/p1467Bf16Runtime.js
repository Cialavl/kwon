'use strict';
// Runtime smoke: bf16/complex varargs using test-local truncation helpers.
const {spawnSync}=require('node:child_process');
const fs=require('node:fs'),path=require('node:path');
const {base,dev}=require('./dev');
const clang=process.env.KWON_CLANGXX || path.join(dev,'native/clangd/bin/clang.exe');
const dir=path.join(base,'p1467-bf16-runtime'); fs.mkdirSync(dir,{recursive:true});
const src=path.join(dir,'probe.cpp'), exe=path.join(dir,'probe.exe');
fs.writeFileSync(src, "#include <cstdarg>\n#include <cstdio>\nextern \"C\" __bf16 __truncsfbf2(float x) {\n  unsigned int bits; __builtin_memcpy(&bits, &x, 4);\n  unsigned int lsb = (bits >> 16) & 1u;\n  bits += 0x7fffu + lsb;\n  unsigned short b = static_cast<unsigned short>(bits >> 16);\n  __bf16 r; __builtin_memcpy(&r, &b, 2); return r;\n}\nextern \"C\" __bf16 __truncdfbf2(double x) { return __truncsfbf2(static_cast<float>(x)); }\n__bf16 sum(int n, ...) { va_list ap; va_start(ap,n); __bf16 r=0.0bf16; for(int i=0;i<n;++i) r=__bf16(r+va_arg(ap,double)); va_end(ap); return r; }\n_Complex __bf16 make(__bf16 re,__bf16 im){_Complex __bf16 z=re; __imag__ z=im; return z;}\n_Complex __bf16 csum(int n,...){va_list ap;va_start(ap,n);_Complex __bf16 r=0.0bf16;for(int i=0;i<n;++i)r=r+va_arg(ap,_Complex __bf16);va_end(ap);return r;}\nint main(){__bf16 s=sum(2,1.0,2.0);_Complex __bf16 c=csum(2,make(1.0bf16,2.0bf16),make(3.0bf16,4.0bf16));std::printf(\"sum=%.2f complex=(%.2f,%.2f)\\n\",(double)s,(double)__real__ c,(double)__imag__ c);return 0;}");
const r=spawnSync(clang,['-std=c++23',src,'-o',exe],{encoding:'utf8'});
const out=(r.stdout||'')+(r.stderr||'');
if(r.status!==0||!fs.existsSync(exe)){console.error('FAIL bf16 runtime link',r.status,out.slice(0,1600));process.exit(1);}
const run=spawnSync(exe,[],{encoding:'utf8'});
const text=(run.stdout||'')+(run.stderr||'');
if(run.status!==0||!text.includes('sum=3.00 complex=(4.00,6.00)')){console.error('FAIL bf16 runtime output',run.status,text.slice(0,800));process.exit(1);}
console.log('PASS bf16/complex varargs runtime with test-local __truncsfbf2/__truncdfbf2 helpers');