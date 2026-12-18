'use strict';
const {spawnSync}=require('node:child_process');
const fs=require('node:fs'),path=require('node:path');
const {base,dev}=require('./dev');
const clang=process.env.KWON_CLANGXX || path.join(dev,'native/clangd/bin/clang.exe');
const dir=path.join(base,'p1467-ast-dump'); fs.mkdirSync(dir,{recursive:true});
const file=path.join(dir,'probe.cpp');
fs.writeFileSync(file, [
 'void take(_Float32 a, _Float64 b, _Float128 c, _Complex __bf16 cb);',
 'void probe(_Float32 a, _Float64 b, _Float128 c, _Complex __bf16 cb) {',
 '  auto x = 1.5f32; auto y = 2.5f64; auto z = 3.5f128;',
 '  auto w32 = a + a; auto w64 = w32 + b; auto mixed = a + 1.0f;',
 '  auto cplx = cb + (_Complex __bf16)1.0bf16;',
 '  take(x, y, z, cplx);',
 '}',
].join('\n'));
const r=spawnSync(clang,['-std=c++23','-Xclang','-ast-dump','-fsyntax-only',file],{encoding:'utf8'});
const out=(r.stdout||'')+(r.stderr||'');
if(r.status!==0||out.includes('error:')){console.error('AST dump failed',r.status,out.slice(0,2000));process.exit(1);}
const expect=[
 [/'take' 'void \(_Float32, _Float64, _Float128, _Complex __bf16\)'/, 'FunctionDecl signature'],
 [/ParmVarDecl.*a '_Float32'/, 'Float32 ParmVarDecl'],
 [/ParmVarDecl.*b '_Float64'/, 'Float64 ParmVarDecl'],
 [/ParmVarDecl.*c '_Float128'/, 'Float128 ParmVarDecl'],
 [/ParmVarDecl.*cb '_Complex __bf16'/, 'complex bf16 ParmVarDecl'],
 [/VarDecl.*x '_Float32'/, 'Float32 var'],
 [/VarDecl.*y '_Float64'/, 'Float64 var'],
 [/VarDecl.*z '_Float128'/, 'Float128 var'],
 [/FloatingLiteral.*'_Float32' 1\.500000e\+00/, 'F32 literal type'],
 [/FloatingLiteral.*'_Float64' 2\.500000e\+00/, 'F64 literal type'],
 [/FloatingLiteral.*'_Float128' 3\.500000e\+00/, 'F128 literal type'],
 [/BinaryOperator.*'_Float32' '\+'/, 'Float32 addition type'],
 [/BinaryOperator.*'_Float64' '\+'/, 'Float64 addition type'],
 [/ImplicitCastExpr.*'_Float64'.*<FloatingCast>/, 'Float32→Float64 implicit cast'],
 [/BinaryOperator.*'float' '\+'/, 'Float32+float common type float'],
 [/VarDecl.*cplx '_Complex __bf16'/, 'complex bf16 var'],
 [/BinaryOperator.*'_Complex __bf16' '\+'/, 'complex bf16 addition type'],
 [/CStyleCastExpr.*'_Complex __bf16'.*<NoOp>/, 'complex bf16 cast'],
 [/FloatingLiteral.*'__bf16' 1\.000000e\+00/, 'bf16 literal type'],
];
let failed=0; for(const [re,name] of expect){ if(!re.test(out)){console.error('FAIL AST',name);failed++;} else console.log('PASS AST',name); }
if(failed) process.exit(1);
console.log('PASS C++23 AST dump: Float32/64/128 literals, conversions, mixed arithmetic, complex bf16');