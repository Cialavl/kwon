'use strict';
// PCH serialization round-trip for inherited deduction guides and constraints.
const {spawnSync}=require('node:child_process');
const fs=require('node:fs');
const path=require('node:path');
const {base,dev}=require('./dev');
const failedProcess=require('./frontendProcess');
const exe=process.env.KWON_CLANGXX || path.join(dev,'native/clangd/bin/clang.exe');
const dir=fs.mkdtempSync(path.join(base,'p2582-serialization-'));
const header=path.join(dir,'guides.hpp'),pch=path.join(dir,'guides.pch');
const pos=path.join(dir,'positive.cpp'),neg=path.join(dir,'negative.cpp');
fs.writeFileSync(header,[
 'template<class T> concept Big = (sizeof(T) > 1);',
 'template<class T> struct A { A(T); };',
 'template<class T> struct B : A<T> { using A<T>::A; };',
 'template<class T> struct C { C(void*); };',
 'template<Big T> C(T*) -> C<T>;',
 'template<class T> struct D : C<T> { using C<T>::C; };',
 'template<class... Ts> struct E { E(); };',
 'template<class T, class... Ts> requires Big<T> struct E<T*, Ts...> { E(T*, Ts...); };',
 'template<class T, class... Ts> struct F : E<T*, Ts...> { using E<T*, Ts...>::E; };',
 // Materialize the guides before writing the PCH. Read them with new types below.
 'template<class T, class U> struct Parent { Parent(); Parent(T,U); };',
 'template<class T> struct Child : Parent<T*,int> { using Parent<T*,int>::Parent; };',
 'int *ip; Child first(ip,1);',
 'template<class T> struct Source { Source(T); };',
 'Source(int) -> Source<char>;',
 'template<class T> struct Dest : Source<T> { using Source<T>::Source; };',
 'Dest before(1); static_assert(__is_same(decltype(before), Dest<char>));',
 'template<class T> struct Root { template<class U> requires (sizeof(U)>sizeof(T)) Root(T,U); };',
 'template<class T> struct Mid : Root<T> { using Root<T>::Root; };',
 'template<class T> struct Leaf : Mid<T> { using Mid<T>::Mid; };',
 'Leaf start(1,2.); static_assert(__is_same(decltype(start),Leaf<int>));',
 'template<class... T> struct Series { template<class U> Series(U,T...); };',
 'template<class... T> struct Row : Series<T...> { using Series<T...>::Series; };',
 'template<class... T> struct Sheet : Row<T...> { using Row<T...>::Row; };',
 'Sheet firstSheet(1,2.); static_assert(__is_same(decltype(firstSheet),Sheet<double>));',
].join('\n')+'\n');
fs.writeFileSync(pos,[
 'int x = 1; B b{x}; static_assert(__is_same(decltype(b), B<int>));',
 'int* p = nullptr; D d{p}; static_assert(__is_same(decltype(d), D<int>));',
 'F f{p, 2, 3.0}; static_assert(__is_same(decltype(f), F<int,int,double>));',
 'long *lp; Child next(lp,2); static_assert(__is_same(decltype(next), Child<long>));',
 'Dest after(2); static_assert(__is_same(decltype(after), Dest<char>));',
 'Leaf step(char{},1); static_assert(__is_same(decltype(step),Leaf<char>));',
 'Sheet nextSheet(1.,char{},2); static_assert(__is_same(decltype(nextSheet),Sheet<char,int>));',
 'template<class T> Source(T*) -> Source<const T*>;',
 'Dest pointer(ip); static_assert(__is_same(decltype(pointer),Dest<const int*>));',
].join('\n')+'\n');
fs.writeFileSync(neg,'char* q = nullptr;\nD d{q};\nF f{q};\n');
const run=(args)=>{
  const result=spawnSync(exe,args,{encoding:'utf8',maxBuffer:16*1024*1024});
  if(failedProcess(result)) throw result.error || new Error(result.stderr || 'Clang process failed');
  return result;
};
let r=run(['-std=c++23','-x','c++-header',header,'-o',pch]);
if(r.status!==0){console.error('FAIL PCH build',r.stderr.slice(0,1200));process.exit(1);}
r=run(['-std=c++23','-include-pch',pch,'-fsyntax-only',pos]);
if(r.status!==0){console.error('FAIL PCH positive',r.stderr.slice(0,1600));process.exit(1);}
r=run(['-std=c++23','-include-pch',pch,'-fsyntax-only',neg]);
const out=(r.stdout||'')+(r.stderr||'');
if(r.status!==1 || !out.includes('constraints not satisfied')){console.error('FAIL PCH negative safety',r.status,out.slice(0,1600));process.exit(1);}
// Keep this diagnostic independent of the two pre-existing negative probes.
const rejected=path.join(dir,'rejected-chain.cpp');
fs.writeFileSync(rejected,'Leaf invalid(1,char{});\n');
r=run(['-std=c++23','-include-pch',pch,'-fsyntax-only',rejected]);
if(r.status!==1 || !r.stderr.includes('constraints not satisfied') || !r.stderr.includes('U = char')){
  console.error('FAIL PCH inherited constraint',r.status,r.stderr?.slice(0,1600));process.exit(1);
}
console.log('PASS PCH serialization: inherited guides, late template, constrained chains and packs');

// -ast-merge uses ASTImporter to copy declarations between ASTContexts.
// Test both a constructor and a user guide that beats that constructor.
// Deduce a different specialization after loading to exercise the guide again.
function compile(label, args) {
  const result = run(['-cc1', '-std=c++23', ...args]);
  if (result.status !== 0) {
    console.error('FAIL', label, result.error || result.stderr?.slice(0, 1600));
    process.exit(1);
  }
}
for (const userGuide of [false, true]) {
  const name = userGuide ? 'UserGuide' : 'CtorGuide';
  const file = suffix => path.join(dir, name + suffix);
  const cv = userGuide ? 'const ' : '';
  const source = `
template<class T> struct Parent { Parent(T); };
${userGuide ? 'template<class U> Parent(U) -> Parent<const U>;' : ''}
template<class T> struct Child : Parent<T> { using Parent<T>::Parent; };
Child first(1);
template<class T, class U> struct Pair : Parent<T> {
  using Parent<T>::Parent;
  Pair(T,U);
};
Pair both(1,2);
`;
  const use = `
static_assert(__is_same(decltype(first), Child<${cv}int>));
Child second(2.0);
static_assert(__is_same(decltype(second), Child<${cv}double>));
`;
  fs.writeFileSync(file('.hpp'), source);
  fs.writeFileSync(file('.cpp'), use);
  compile(name + ' AST', ['-emit-pch', '-x', 'c++-header', file('.hpp'), '-o', file('.pch')]);
  compile(name + ' merge', ['-ast-merge', file('.pch'), '-fsyntax-only', file('.cpp')]);
  fs.writeFileSync(file('.cppm'), `export module ${name};\nexport {\n${source}\n}\n`);
  fs.writeFileSync(file('-use.cpp'), `import ${name};\n${use}`);
  compile(name + ' interface', ['-emit-module-interface', file('.cppm'), '-o', file('.pcm')]);
  compile(name + ' import', ['-fmodule-file=' + name + '=' + file('.pcm'),
    '-fsyntax-only', file('-use.cpp')]);
  if (!userGuide) {
    // A missing U must still name both sources in Parent after import.
    for (const [kind, flags, prelude] of [
      ['merge', ['-ast-merge', file('.pch')], ''],
      ['import', ['-fmodule-file=' + name + '=' + file('.pcm')], `import ${name};\n`],
    ]) {
      const bad = file('-' + kind + '-bad.cpp');
      fs.writeFileSync(bad, prelude + 'Pair missing(1);\n');
      const failure = run(['-cc1', '-std=c++23', ...flags, '-fsyntax-only', bad]);
      const expected = ["couldn't infer template argument 'U'",
        'Parent(T) -> Parent<T>', 'Parent(Parent<T>) -> Parent<T>'];
      if (failure.status !== 1 || !expected.every(s => failure.stderr.includes(s))) {
        console.error('FAIL', kind, 'source notes', failure.stderr?.slice(0, 1600));
        process.exit(1);
      }
    }
  }
  console.log('PASS', name, 'AST merge and named module import');
}

require('./p2582Imports')(dir, run);
