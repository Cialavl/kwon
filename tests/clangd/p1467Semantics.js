'use strict';
// C++23 P1467R9 conversion, usual arithmetic conversion and overload probes for
// the two extended floating types already present on this target.
const {spawnSync}=require('node:child_process');
const fs=require('node:fs');
const path=require('node:path');
const {base,dev}=require('./dev');
const failedProcess=require('./frontendProcess');
const clang=process.env.KWON_CLANGXX || path.join(dev,'native/clangd/bin/clang.exe');
if(!fs.existsSync(clang)) throw new Error('missing clang: '+clang);
const dir=path.join(base,'p1467-semantics');
fs.mkdirSync(dir,{recursive:true});
let failed=0;
function test(name,source,ok,expectText,expectedErrors){
  const file=path.join(dir,name+'.cpp');fs.writeFileSync(file,source);
  const r=spawnSync(clang,['-std=c++23','-fsyntax-only',file],{encoding:'utf8'});
  const out=(r.stdout||'')+(r.stderr||'');
  const errors=(out.match(/\berror: /g)||[]).length;
  if(failedProcess(r)||(r.status===0)!==ok||(expectText&&!out.includes(expectText))||
     (expectedErrors!==undefined&&errors!==expectedErrors)){
    console.error('FAIL',name,'status',r.status,'errors',errors,expectText||'',out.slice(0,1600));++failed;
  } else console.log('PASS',name);
}
// Implicit conversions: standard -> extended are narrowing and ill-formed.
for(const [name,type,init] of [
  ['f16-from-float','_Float16','1.0f'],['f16-from-double','_Float16','1.0'],
  ['f16-from-long-double','_Float16','1.0l'],['bf16-from-float','__bf16','1.0f'],
  ['bf16-from-double','__bf16','1.0'],['bf16-from-long-double','__bf16','1.0l'],
]) test(name,`${type} x = ${init};
`,false,'cannot initialize a variable',1);
// Unordered extended ranks cannot implicitly convert in either direction.
test('f16-from-bf16',`_Float16 x = 1.0bf16;
`,false,'cannot initialize a variable',1);
test('bf16-from-f16',`__bf16 x = 1.0f16;
`,false,'cannot initialize a variable',1);
// Extended -> standard is widening and remains implicit.
test('widening-ext-to-standard',`float a = 1.0f16;
float b = 2.0bf16;
double c = 3.0f16;
long double d = 4.0bf16;
float e = static_cast<float>(1.0bf16);
double f = static_cast<double>(1.0f16);
`,true);
// Explicit casts from standard to extended remain available.
test('explicit-standard-to-ext',`_Float16 a = static_cast<_Float16>(1.0f);
_Float16 b = static_cast<_Float16>(1.0);
__bf16 c = static_cast<__bf16>(1.0f);
__bf16 d = static_cast<__bf16>(1.0f16);
_Float16 e = static_cast<_Float16>(1.0bf16);
`,true);
test('implicit-argument-narrowing',`void g(_Float16);
void h() { g(1.0f); }
`,false,"no known conversion from 'float' to '_Float16'",1);
test('implicit-return-narrowing',`_Float16 g() { return 1.0; }
`,false,"cannot initialize return object",1);
// Usual arithmetic conversions with standard floats and integers.
test('usual-conversions',`template<class,class> inline constexpr bool same=false;
template<class T> inline constexpr bool same<T,T> = true;
static_assert(same<decltype(1.0f16 + 1.0f), float>);
static_assert(same<decltype(1.0f16 + 1.0), double>);
static_assert(same<decltype(1.0f16 + 1), _Float16>);
static_assert(same<decltype(1.0bf16 + 1.0f), float>);
static_assert(same<decltype(1.0bf16 + 1.0), double>);
static_assert(same<decltype(1.0bf16 + 1), __bf16>);
`,true);
// Unordered extended arithmetic is ill-formed in both operand orders.
test('unordered-add-f16-bf16',`auto x = 1.0f16 + 1.0bf16;
`,false,'invalid operands',1);
test('unordered-add-bf16-f16',`auto x = 1.0bf16 + 1.0f16;
`,false,'invalid operands',1);
test('unordered-compare',`bool x = 1.0f16 < 1.0bf16;
`,false,'invalid operands',1);
test('p1467-predefined-macros',`#if !defined(__STDCPP_FLOAT16_T__) || !defined(__STDCPP_BFLOAT16_T__)
#error missing supported extended float macros
#endif
#if !defined(__STDCPP_FLOAT32_T__) || !defined(__STDCPP_FLOAT64_T__) || !defined(__STDCPP_FLOAT128_T__)
#error missing true extended float macros
#endif
static_assert(__STDCPP_FLOAT16_T__ == 1 && __STDCPP_BFLOAT16_T__ == 1 && __STDCPP_FLOAT32_T__ == 1 && __STDCPP_FLOAT64_T__ == 1 && __STDCPP_FLOAT128_T__ == 1);
`,true);
test('float32-64-128-core',`_Float32 a = 1.0f32;
_Float64 b = 2.0f64;
_Float128 c = 3.0f128;
_Float64 widened = a;
_Float128 widened128 = b;
static_assert(!__is_same(_Float32,float) && !__is_same(_Float64,double));
static_assert(sizeof(_Float32)==4 && sizeof(_Float64)==8 && sizeof(_Float128)==16);
_Float32 explicit32 = static_cast<_Float32>(2.0);
_Float64 explicit64 = static_cast<_Float64>(2.0);`,true);
test('float32-64-narrowing-neg',`_Float32 x = 2.0;`,false);
test('float64-from-float128-neg',`_Float64 x = 1.0f128;`,false);
test('float32-from-float-narrow-neg',`_Float32 x = 1.0f;`,false);
test('float32-64-128-overload-constexpr',`constexpr int pick(float){return 1;} constexpr int pick(_Float32){return 2;} constexpr int pick(_Float64){return 3;} constexpr int pick(_Float128){return 4;} constexpr int pick(double){return 5;}
static_assert(pick(1.0f)==1 && pick(1.0f32)==2 && pick(1.0)==5 && pick(1.0f64)==3 && pick(1.0f128)==4);
constexpr _Float64 cf(_Float32 a,_Float32 b){return a+b;}
static_assert(__is_same(decltype(cf(1.0f32,2.0f32)),_Float64));
constexpr _Float32 c32 = 1.5f32 + 2.5f32;
static_assert(c32 == 4.0f32);
`,true);
test('float32-64-128-mixed',`template<class,class> inline constexpr bool same=false;
template<class T> inline constexpr bool same<T,T> = true;
float mixed32(_Float32 a, float b){ return a + b; }
_Float64 mixed64(_Float64 a, float b){ return a + b; }
_Float64 mixed32_64(_Float32 a,_Float64 b){ return a + b; }
_Float32 cond32(bool c,_Float32 a,_Float32 b){ return c ? a : b; }
_Float32 compound(_Float32 a,_Float32 b){ a += b; return a; }
float widen_to_float(_Float32 a){ return a; }
static_assert(same<decltype(_Float32{}+_Float32{}),_Float32>);
static_assert(same<decltype(_Float64{}+_Float64{}),_Float64>);
`,true);
function testPrint(name,source,expected){
  const file=path.join(dir,name+'.cpp');fs.writeFileSync(file,source);
  const r=spawnSync(clang,['-std=c++23','-Xclang','-ast-print','-fsyntax-only',file],{encoding:'utf8'});
  const out=(r.stdout||'')+(r.stderr||'');
  if(failedProcess(r)||r.status!==0||!out.includes(expected)){
    console.error('FAIL',name,'status',r.status,'expected',expected,out.slice(0,1200));++failed;
  } else console.log('PASS',name);
}
testPrint('p1467-pretty-print-bf16',`constexpr __bf16 a = 3.0bf16;
`,'3.BF16');
function testMode(name,standard,source,ok){
  const file=path.join(dir,name+'.cpp');fs.writeFileSync(file,source);
  const r=spawnSync(clang,['-std='+standard,'-fsyntax-only',file],{encoding:'utf8'});
  const out=(r.stdout||'')+(r.stderr||'');
  if(failedProcess(r)||(r.status===0)!==ok){console.error('FAIL',name,r.status,out.slice(0,1000));++failed;}
  else console.log('PASS',name);
}
// P1467 narrowing/rank rules are C++23-only; C++20 keeps the older permissive conversions.
testMode('p1467-pre23-implicit-permissive','c++20',`_Float16 x = 1.0f;\nauto z = 1.0f16 + 1.0bf16;\n`,true);
test('conditional-ext-standard-results',`static_assert(__is_same(decltype(true ? 1.0f : 1.0f16), float));
static_assert(__is_same(decltype(true ? 1.0f16 : 1.0f), float));
static_assert(__is_same(decltype(true ? 1.0bf16 : 1.0f), float));`,true);
test('list-narrowing-f16-float',`_Float16 x{1.0f};`,false,'cannot initialize a variable of type',1);
test('list-narrowing-bf16-double',`__bf16 x{1.0};`,false,'cannot initialize a variable of type',1);
test('list-widening-f16-double',`double x{1.0f16};`,true);
test('user-defined-conversion-selection',`struct S {
  constexpr operator _Float16() const { return 1.0f16; }
  constexpr operator float() const { return 2.0f; }
};
constexpr _Float16 h = S{};
constexpr float f = S{};
static_assert(h == 1.0f16);
static_assert(f == 2.0f);`,true);
test('constexpr-extended-arithmetic',`constexpr _Float16 h = 1.0f16 + 2.0f16;
static_assert(h == 3.0f16);
constexpr double d = 1.0f16 + 2.0f;
static_assert(d == 3.0);`,true);
test('compound-assignment-widening',`void g() { double d = 0; d += 1.0f16; _Float16 h = 0; h += 1; }`,true);
test('long-double-widening-and-arithmetic',`static_assert(__is_same(decltype(1.0f16 + 1.0L), long double));\nstatic_assert(__is_same(decltype(1.0bf16 + 1.0L), long double));\nlong double a = 1.0f16;\nlong double b = 1.0bf16;`,true);
test('conditional-unordered-f16-bf16',`bool b = true ? 1.0f16 : 1.0bf16;`,false,'incompatible operand types',1);
test('complex-bf16-arithmetic',`_Complex __bf16 z = 1.0bf16;
_Complex __bf16 g(_Complex __bf16 a, _Complex __bf16 b) { return a + b; }
static_assert(sizeof(_Complex __bf16) == 4);`,true);
test('complex-f16-arithmetic',`_Complex _Float16 f = 1.0f16;
_Complex _Float16 g(_Complex _Float16 a, _Complex _Float16 b) { return a + b; }`,true);
test('extended-type-identity-and-traits',`static_assert(!__is_same(_Float16, float));
static_assert(!__is_same(__bf16, float));
static_assert(!__is_same(_Float16, __bf16));
static_assert(__is_floating_point(_Float16));
static_assert(__is_floating_point(__bf16));
static_assert(!__is_floating_point(int));`,true);
// Both conversions have conversion rank for their source extended type; the
// P1467 [over.ics.rank] preference applies to equal source/target ranks, not
// to picking float over double for an extended source.
test('overload-ext-to-float-double-ambiguous',`int f(float);
int f(double);
int x = f(1.0f16);
`,false,"call to 'f' is ambiguous",1);
if(failed) process.exit(1);
console.log('PASS P1467 extended floating conversion/overload probes');
