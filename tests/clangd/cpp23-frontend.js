'use strict';
// C++23 frontend conformance probes for Kwon's pinned Clang build.
// Run: node tests/clangd/cpp23-frontend.js
const {spawnSync}=require('node:child_process');
const fs=require('node:fs');
const path=require('node:path');
const {base,dev}=require('./dev');
const failedProcess=require('./frontendProcess');
const clang=process.env.KWON_CLANGXX || path.join(dev,'native/clangd/bin/clang.exe');
if(!fs.existsSync(clang)) throw new Error('missing clang++: '+clang);
const dir=path.join(base,'cpp23-frontend');
fs.mkdirSync(dir,{recursive:true});
function run(name,source,expectOk,expectText,forbidText,standard='c++23',expectedErrors){
  const file=path.join(dir,name+'.cpp');
  fs.writeFileSync(file,source);
  const r=spawnSync(clang,['-std='+standard,'-fsyntax-only',file],{encoding:'utf8'});
  const out=(r.stdout||'')+(r.stderr||'');
  const ok=r.status===0;
  const errors=(out.match(/\berror: /g)||[]).length;
  if(failedProcess(r) || ok!==expectOk || (expectText && !out.includes(expectText)) ||
      (forbidText && out.includes(forbidText)) || (expectedErrors!==undefined && errors!==expectedErrors)){
    console.error('FAIL',name,'status',r.status,'expected',expectOk,expectText||'');
    if(expectedErrors!==undefined) console.error('errors',errors,'expected',expectedErrors);
    console.error(out.slice(0,1500));
    process.exitCode=1;
  } else console.log('PASS',name);
}
function runAst(name,source,expects){
  const file=path.join(dir,name+'.cpp');
  fs.writeFileSync(file,source);
  const r=spawnSync(clang,['-std=c++23','-Xclang','-ast-dump','-fsyntax-only',file],
    {encoding:'utf8',maxBuffer:16*1024*1024});
  const out=r.stdout||'';
  const missing=expects.filter(x=>x instanceof RegExp ? !x.test(out) : !out.includes(x));
  if(failedProcess(r) || r.status!==0 || missing.length){
    console.error('FAIL',name,'status',r.status,'missing',missing);
    console.error((r.stderr||'').slice(0,1500),out.slice(0,1800));
    process.exitCode=1;
  } else console.log('PASS',name);
}
run('p2582-simple',`template<class T> struct A { A(T); };
template<class T> struct B : A<T> { using A<T>::A; };
B b{42};
static_assert(__is_same(decltype(b), B<int>));`,true);
run('p2582-multi',`template<class T> struct A { A(T); A(T,T); };
template<class T> struct B : A<T> { using A<T>::A; };
B b1{1}; B b2{1,2};
static_assert(__is_same(decltype(b1), B<int>));
static_assert(__is_same(decltype(b2), B<int>));`,true);
run('p2582-two-params',`template<class T,class U> struct PB { PB(T,U); };
template<class T,class U> struct PD : PB<T,U> { using PB<T,U>::PB; };
PD p{1,2.0};
static_assert(__is_same(decltype(p), PD<int,double>));`,true);
run('p2582-own-and-inherited',`template<class T> struct A { A(T); };\ntemplate<class T> struct B : A<T> { B(int); using A<T>::A; };\nB b{42};\nstatic_assert(__is_same(decltype(b), B<int>));`,true);
run('p2582-extra-default-derived-param',`template<class T> struct A { A(T); };\ntemplate<class T,class U=double> struct D : A<T> { using A<T>::A; };\nD d{1};\nstatic_assert(__is_same(decltype(d), D<int,double>));`,true);
run('p2582-multi-base-default-args',`template<class T> struct A { A(T); A()=default; };\ntemplate<class T> struct C { C(T,T); C()=default; };\ntemplate<class T> struct D : A<T>, C<T> { using A<T>::A; using C<T>::C; };\nD d1{1}; D d2{1,2};\nstatic_assert(__is_same(decltype(d1), D<int>));\nstatic_assert(__is_same(decltype(d2), D<int>));\ntemplate<class T> struct E { E(T,int=0); };\ntemplate<class T> struct F : E<T> { using E<T>::E; };\nF f{7};\nstatic_assert(__is_same(decltype(f), F<int>));`,true);
run('p2582-alias-base',`template<class T> struct A { A(T); };\ntemplate<class T> struct B : A<T> { using Base=A<T>; using Base::Base; };\nB b{42};\nstatic_assert(__is_same(decltype(b), B<int>));`,true);
run('p2582-constraint-remap',`template<class T> concept HasX = requires { typename T::x; };\nstruct X { using x = int; };\ntemplate<class T> struct A { A(T) requires HasX<T>; };\ntemplate<class U, class T=void> struct B : A<U> { using A<U>::A; };\nB b{X{}};\nstatic_assert(__is_same(decltype(b), B<X,void>));`,true);
run('p2582-explicit-base-guide',`template<class T> struct A { A(int); };\ntemplate<class T> A(T) -> A<T>;\ntemplate<class T> struct B : A<T> { using A<T>::A; };\nB b{42};\nstatic_assert(__is_same(decltype(b), B<int>));`,true);
run('p2582-explicit-constraint',`template<class T> concept HasX = requires { typename T::x; };\nstruct X { using x = int; };\ntemplate<class T> struct A { A(X); };\ntemplate<class T> A(T) -> A<T> requires HasX<T>;\ntemplate<class U, class T=void> struct B : A<U> { using A<U>::A; };\nB b{X{}};\nstatic_assert(__is_same(decltype(b), B<X,void>));`,true);
run('p2582-explicit-permuted',`template<class T,class U> struct A { A(T,U); };\ntemplate<class T,class U> A(T,U) -> A<T,U>;\ntemplate<class T,class U> struct B : A<U,T> { using A<U,T>::A; };\nB b{1,2.0};\nstatic_assert(__is_same(decltype(b), B<double,int>));`,true);
run('p2582-explicit-default-param',`template<class T,class U=void> struct A { A(int); };\ntemplate<class T,class U=void> A(T) -> A<T,U>;\ntemplate<class T,class U=void> struct B : A<T> { using A<T>::A; };\nB b{42};\nstatic_assert(__is_same(decltype(b), B<int,void>));`,true);
run('p2582-nested-dependent-base',`template<class T> struct Outer { template<class U> struct Base { Base(U); }; };\ntemplate<class T> struct B : Outer<T>::template Base<T> { using Outer<T>::template Base<T>::Base; };\nB b{42};\nstatic_assert(__is_same(decltype(b), B<int>));`,true);
run('p2582-nested-permuted',`template<class T,class U> struct Outer { template<class A,class B> struct Base { Base(A,B); }; };\ntemplate<class T,class U> struct D : Outer<U,T>::template Base<U,T> { using Outer<U,T>::template Base<U,T>::Base; };\nD d{1,2.0};\nstatic_assert(__is_same(decltype(d), D<double,int>));`,true);
run('p2582-non-type-param',`template<class T,int N> struct A { A(T); };\ntemplate<class T,int N=0> struct B : A<T,N> { using A<T,N>::A; };\nB b{42};\nstatic_assert(__is_same(decltype(b), B<int,0>));`,true);
run('p2582-explicit-non-type-param',`template<class T,int N> struct A { A(int); };\ntemplate<class T,int N=0> A(T) -> A<T,N>;\ntemplate<class T,int N=0> struct B : A<T,N> { using A<T,N>::A; };\nB b{42};\nstatic_assert(__is_same(decltype(b), B<int,0>));`,true);
run('p2582-non-type-permuted',`template<class T,int N> struct A { A(T); };\ntemplate<int N=0,class T=void> struct B : A<T,N> { using A<T,N>::A; };\nB b{42};\nstatic_assert(__is_same(decltype(b), B<0,int>));`,true);
run('p2582-parameter-pack',`template<class... Ts> struct A { A(Ts...); };\ntemplate<class... Ts> struct B : A<Ts...> { using A<Ts...>::A; };\nB b{1,2};\nstatic_assert(__is_same(decltype(b), B<int,int>));`,true);
run('p2582-template-template-param',`template<class> struct X {};\ntemplate<template<class> class TT, class T> struct A { A(T); };\ntemplate<template<class> class TT=X, class T=void> struct B : A<TT,T> { using A<TT,T>::A; };\nB b{42};\nstatic_assert(__is_same(decltype(b), B<X,int>));`,true);
run('p2582-explicit-template-template-param',`template<class> struct X {};\ntemplate<template<class> class TT, class T> struct A { A(int); };\ntemplate<template<class> class TT=X, class T=void> A(int) -> A<TT,T>;\ntemplate<template<class> class TT=X, class T=void> struct B : A<TT,T> { using A<TT,T>::A; };\nB b{42};\nstatic_assert(__is_same(decltype(b), B<X,void>));`,true);
run('p2582-template-template-permuted',`template<class> struct X {};\ntemplate<class> struct Y {};\ntemplate<template<class> class TT, class T> struct A { A(T); };\ntemplate<class T=void, template<class> class TT=Y> struct B : A<TT,T> { using A<TT,T>::A; };\nB b{42};\nstatic_assert(__is_same(decltype(b), B<int,Y>));`,true);
run('p2582-explicit-tt-permuted',`template<class> struct X {};\ntemplate<class> struct Y {};\ntemplate<template<class> class TT, class T> struct A { A(int); };\ntemplate<template<class> class TT=Y, class T=void> A(int) -> A<TT,T>;\ntemplate<class T=void, template<class> class TT=Y> struct B : A<TT,T> { using A<TT,T>::A; };\nB b{42};\nstatic_assert(__is_same(decltype(b), B<void,Y>));`,true);
run('p2582-combined-template-mappings',`template<class> struct X {};\ntemplate<template<class> class TT, int N, class T> struct A { A(T); };\ntemplate<int N=0, template<class> class TT=X, class T=void> struct B : A<TT,N,T> { using A<TT,N,T>::A; };\nB b{42};\nstatic_assert(__is_same(decltype(b), B<0,X,int>));`,true);
run('p2582-explicit-combined-mappings',`template<class> struct X {};\ntemplate<template<class> class TT, int N, class T> struct A { A(int); };\ntemplate<int N=0, template<class> class TT=X, class T=void> A(int) -> A<TT,N,T>;\ntemplate<int N=0, template<class> class TT=X, class T=void> struct B : A<TT,N,T> { using A<TT,N,T>::A; };\nB b{42};\nstatic_assert(__is_same(decltype(b), B<0,X,void>));`,true);
run('p2582-dependent-base-default',`template<class T,class U=T*> struct A { A(T,U); };\ntemplate<class T> struct B : A<T> { using A<T>::A; };\nint* p = nullptr;\nB b{1,p};\nstatic_assert(__is_same(decltype(b), B<int>));`,true);
run('p2582-dependent-default-permuted',`template<class T,class U=T*> struct A { A(T,U); };\ntemplate<int N=0,class T=void> struct B : A<T> { using A<T>::A; };\nint* p = nullptr;\nB b{1,p};\nstatic_assert(__is_same(decltype(b), B<0,int>));`,true);
run('p2582-pack-mixed-params',`template<class T,class... Ts> struct A { A(T,Ts...); };\ntemplate<class T,class... Ts> struct B : A<T,Ts...> { using A<T,Ts...>::A; };\nB b{1,2.0,'c'};\nstatic_assert(__is_same(decltype(b), B<int,double,char>));`,true);
run('p2582-template-template-pack',`template<class> struct X {};\ntemplate<template<class> class TT,class... Ts> struct A { A(Ts...); };\ntemplate<template<class> class TT=X,class... Ts> struct B : A<TT,Ts...> { using A<TT,Ts...>::A; };\nB b{1,2.0};\nstatic_assert(__is_same(decltype(b), B<X,int,double>));`,true);
run('p2582-ctor-template-permuted',`template<class T,class U> struct A { template<class V> A(T,U,V); };\ntemplate<class U,class T> struct B : A<T,U> { using A<T,U>::A; };\nB b{1,2.0,'c'};\nstatic_assert(__is_same(decltype(b), B<double,int>));`,true);
run('p2582-non-type-constraint-remap',`template<class T,int N> struct A { A(T) requires (N > 0); };\ntemplate<int N=1,class T=void> struct B : A<T,N> { using A<T,N>::A; };\nB b{42};\nstatic_assert(__is_same(decltype(b), B<1,int>));`,true);
run('p2582-non-type-constraint-negative',`template<class T,int N> struct A { A(T) requires (N > 0); };\ntemplate<int N=0,class T=void> struct B : A<T,N> { using A<T,N>::A; };\nB b{42};`,false,'constraints not satisfied');
run('p2582-template-template-constraint-remap',`template<class> struct X { using type = int; };\ntemplate<template<class> class TT> concept HasXType = requires { typename TT<int>::type; };\ntemplate<template<class> class TT, class T> struct A { A(T) requires HasXType<TT>; };\ntemplate<class T=void, template<class> class TT=X> struct B : A<TT,T> { using A<TT,T>::A; };\nB b{42};\nstatic_assert(__is_same(decltype(b), B<int,X>));`,true);
run('p2582-non-type-pack',`#include <type_traits>\ntemplate<int... Ns> struct A { A(std::integral_constant<int,Ns>...); };\ntemplate<int... Ns> struct B : A<Ns...> { using A<Ns...>::A; };\nB b{std::integral_constant<int,1>{}, std::integral_constant<int,2>{}};\nstatic_assert(__is_same(decltype(b), B<1,2>));`,true);
run('p2582-template-template-parameter-pack',`template<class T> struct X {};\ntemplate<class T> struct Y {};\ntemplate<template<class> class... TTs> struct A { A(TTs<int>...); };\ntemplate<template<class> class... TTs> struct B : A<TTs...> { using A<TTs...>::A; };\nB b{X<int>{}, Y<int>{}};\nstatic_assert(__is_same(decltype(b), B<X,Y>));`,true);
run('p2582-non-type-dependent-default',`#include <type_traits>\ntemplate<class T, int N=sizeof(T)> struct A { A(T, std::integral_constant<int,N>); };\ntemplate<class T> struct B : A<T> { using A<T>::A; };\nB b{1, std::integral_constant<int,4>{}};\nstatic_assert(__is_same(decltype(b), B<int>));`,true);
run('p2582-non-type-dependent-default-permuted',`#include <type_traits>\ntemplate<class T, int N=sizeof(T)> struct A { A(T, std::integral_constant<int,N>); };\ntemplate<int M=0,class T=void> struct B : A<T> { using A<T>::A; };\nB b{1, std::integral_constant<int,4>{}};\nstatic_assert(__is_same(decltype(b), B<0,int>));`,true);
run('p2582-template-template-dependent-default',`template<class T> struct X { using type = int; };\ntemplate<class T, template<class> class TT = X> struct A { A(T, TT<T>); };\ntemplate<class T> struct B : A<T> { using A<T>::A; };\nB b{1, X<int>{}};\nstatic_assert(__is_same(decltype(b), B<int>));`,true);
run('p2582-template-template-dependent-default-permuted',`template<class T> struct X { using type = int; };\ntemplate<class T, template<class> class TT = X> struct A { A(T, TT<T>); };\ntemplate<int M=0,class T=void> struct B : A<T> { using A<T>::A; };\nB b{1, X<int>{}};\nstatic_assert(__is_same(decltype(b), B<0,int>));`,true);
run('p2582-non-type-mixed-pack',`#include <type_traits>\ntemplate<int A, int... Ns> struct Base { Base(std::integral_constant<int,A>, std::integral_constant<int,Ns>...); };\ntemplate<int A, int... Ns> struct Derived : Base<A,Ns...> { using Base<A,Ns...>::Base; };\nDerived d{std::integral_constant<int,7>{}, std::integral_constant<int,1>{}, std::integral_constant<int,2>{}};\nstatic_assert(__is_same(decltype(d), Derived<7,1,2>));`,true);
run('p2582-template-template-mixed-pack',`template<class T> struct X {};\ntemplate<class T> struct Y {};\ntemplate<class T> struct Z {};\ntemplate<template<class> class T0, template<class> class... TTs> struct A { A(T0<int>, TTs<int>...); };\ntemplate<template<class> class T0, template<class> class... TTs> struct B : A<T0,TTs...> { using A<T0,TTs...>::A; };\nB b{X<int>{}, Y<int>{}, Z<int>{}};\nstatic_assert(__is_same(decltype(b), B<X,Y,Z>));`,true);
run('p2582-explicit-tt-dependent-default',`template<class T> struct X { using type = int; };\ntemplate<class T, template<class> class TT = X> struct A { A(int, X<int>); };\ntemplate<class T, template<class> class TT = X> A(T, TT<T>) -> A<T,TT>;\ntemplate<class T> struct B : A<T> { using A<T>::A; };\nB b{1, X<int>{}};\nstatic_assert(__is_same(decltype(b), B<int>));`,true);
run('p2582-explicit-nontype-dependent-default',`#include <type_traits>\ntemplate<class T, int N=sizeof(T)> struct A { A(int, std::integral_constant<int,N>); };\ntemplate<class T, int N=sizeof(T)> A(T, std::integral_constant<int,N>) -> A<T,N>;\ntemplate<class T> struct B : A<T> { using A<T>::A; };\nB b{1, std::integral_constant<int,4>{}};\nstatic_assert(__is_same(decltype(b), B<int>));`,true);
run('p2582-explicit-nt-default-permuted',`#include <type_traits>\ntemplate<class T, int N=sizeof(T)> struct A { A(int, std::integral_constant<int,N>); };\ntemplate<class T, int N=sizeof(T)> A(T, std::integral_constant<int,N>) -> A<T,N>;\ntemplate<int M=0,class T=void> struct B : A<T> { using A<T>::A; };\nB b{1, std::integral_constant<int,4>{}};\nstatic_assert(__is_same(decltype(b), B<0,int>));`,true);
run('p2582-explicit-return-reordered',`template<class T,class U> struct A { A(int,double); };\ntemplate<class T,class U> A(T,U) -> A<U,T>;\ntemplate<class T,class U> struct B : A<T,U> { using A<T,U>::A; };\nB b{1,2.0};\nstatic_assert(__is_same(decltype(b), B<double,int>));`,true);
run('p2582-explicit-return-reordered-permuted',`template<class T,class U> struct A { A(int,double); };\ntemplate<class T,class U> A(T,U) -> A<U,T>;\ntemplate<class U,class T> struct B : A<T,U> { using A<T,U>::A; };\nB b{1,2.0};\nstatic_assert(__is_same(decltype(b), B<int,double>));`,true);
run('p2582-explicit-return-transformed-pointer',`template<class T> struct A { A(int*); };\ntemplate<class T> A(T*) -> A<T*>;\ntemplate<class T> struct B : A<T> { using A<T>::A; };\nint* p = nullptr;\nB b{p};\nstatic_assert(__is_same(decltype(b), B<int*>));`,true);
run('p2582-explicit-return-transformed-nontype-expr',`template<int N> struct A { A(int); };\ntemplate<int N=0> A(double) -> A<N+1>;\ntemplate<int N=0> struct B : A<N> { using A<N>::A; };\nB b(1.0);\nstatic_assert(__is_same(decltype(b), B<1>));`,true);
runAst('p2582-explicit-return-nontype-pack',`template<int... Ns> struct A { A(int); };\ntemplate<int... Ns> A(double) -> A<Ns...>;\ntemplate<int... Ns> struct B : A<Ns...> { using A<Ns...>::A; };\nB b(1.0);\nstatic_assert(__is_same(decltype(b), B<>));`,['auto (double) -> B<Ns...>','auto (double) -> B<>']);
runAst('p2582-explicit-return-template-template-pack',`template<template<class> class... TTs> struct A { A(int); };\ntemplate<template<class> class... TTs> A(double) -> A<TTs...>;\ntemplate<template<class> class... TTs> struct B : A<TTs...> { using A<TTs...>::A; };\nB b(1.0);\nstatic_assert(__is_same(decltype(b), B<>));`,['auto (double) -> B<TTs...>','auto (double) -> B<>']);
run('p2582-explicit-return-pack',`template<class... Ts> struct A { A(int); };\ntemplate<class... Ts> A(double) -> A<Ts...>;\ntemplate<class... Ts> struct B : A<Ts...> { using A<Ts...>::A; };\nB b(1.0);\nstatic_assert(__is_same(decltype(b), B<>));`,true);
run('p2582-explicit-return-nested-template',`template<class> struct X {};\ntemplate<class T> struct A { A(int*); };\ntemplate<class T> A(T*) -> A<X<T>>;\ntemplate<class T> struct B : A<T> { using A<T>::A; };\nint* p = nullptr;\nB b{p};\nstatic_assert(__is_same(decltype(b), B<X<int>>));`,true);
run('p2582-partial-nested-template',`template<class> struct Wrap {};\ntemplate<class T> struct A { A(T); };\ntemplate<class T> struct A<Wrap<T>> { A(T); };\ntemplate<class T> struct B : A<Wrap<T>> { using A<Wrap<T>>::A; };\nB b{42};\nstatic_assert(__is_same(decltype(b), B<int>));`,true);
run('p2582-partial-const-mismatch',`template<class T> struct A { A(int); };\ntemplate<class T> struct A<const T*> { A(const T*); };\ntemplate<class T> struct B : A<T*> { using A<T*>::A; };\nint* p = nullptr;\nB b{p};`,false,'no viable constructor or deduction guide');
run('p2582-partial-nested-mismatch',`template<class> struct Wrap {};\ntemplate<class> struct Other {};\ntemplate<class T> struct A { A(int); };\ntemplate<class T> struct A<Wrap<T>> { A(T); };\ntemplate<class T> struct B : A<Other<T>> { using A<Other<T>>::A; };\nB b{42};`,false,'no viable constructor or deduction guide');
run('p2582-partial-const-pointer',`template<class T> struct A { A(T); };\ntemplate<class T> struct A<const T*> { A(const T*); };\ntemplate<class T> struct B : A<const T*> { using A<const T*>::A; };\nconst int* p = nullptr;\nB b{p};\nstatic_assert(__is_same(decltype(b), B<int>));`,true);
run('p2582-partial-nontype-constrained',`template<int N> struct A { A(); };\ntemplate<int N> requires (N > 0) struct A<N> { A(int); };\ntemplate<int N=1> struct B : A<N> { using A<N>::A; };\nB b{42};\nstatic_assert(__is_same(decltype(b), B<1>));`,true);
run('p2582-partial-nontype-constrained-negative',`template<int N> struct A { A(); };\ntemplate<int N> requires (N > 0) struct A<N> { A(int); };\ntemplate<int N=-1> struct B : A<N> { using A<N>::A; };\nB b{42};`,false,'constraints not satisfied');
run('p2582-partial-constrained-parameter',`template<class T> concept Big = (sizeof(T) > 1);\ntemplate<class T> struct A { A(); };\ntemplate<Big T> struct A<T*> { A(T*); };\ntemplate<class T> struct B : A<T*> { using A<T*>::A; };\nint* p = nullptr;\nB b{p};\nstatic_assert(__is_same(decltype(b), B<int>));`,true);
run('p2582-partial-constrained-parameter-negative',`template<class T> concept Big = (sizeof(T) > 1);\ntemplate<class T> struct A { A(void*); };\ntemplate<Big T> struct A<T*> { A(T*); };\ntemplate<class T> struct B : A<T*> { using A<T*>::A; };\nchar* q = nullptr;\nB b{q};`,false,'constraints not satisfied');
run('p2582-partial-offset-constrained',`template<int N,int M> struct A { A(); };\ntemplate<int N> requires (N > 2) struct A<N,N+1> { A(int); };\ntemplate<int N=3,int M=4> struct B : A<N,N+1> { using A<N,N+1>::A; };\nB b{42};\nstatic_assert(__is_same(decltype(b), B<3,4>));`,true);
run('p2582-partial-offset-constrained-negative',`template<int N,int M> struct A { A(); };\ntemplate<int N> requires (N > 2) struct A<N,N+1> { A(int); };\ntemplate<int N=1,int M=2> struct B : A<N,N+1> { using A<N,N+1>::A; };\nB b{42};`,false,'candidate template ignored: constraints not satisfied [with N = 1, M = 2]');
run('p2582-partial-offset-default',`template<int N,int M> struct A { A(); };\ntemplate<int N> struct A<N,N+1> { A(int); };\ntemplate<int N=1,int M=2> struct B : A<N,N+1> { using A<N,N+1>::A; };\nB b{42};\nstatic_assert(__is_same(decltype(b), B<1,2>));`,true);
run('p2582-partial-offset-deduce',`template<int N> struct IC {};\ntemplate<int N,int M> struct A { A(); };\ntemplate<int N> struct A<N,N+1> { A(IC<N>); };\ntemplate<int N=1,int M=2> struct B : A<N,N+1> { using A<N,N+1>::A; };\nB b{IC<3>{}};\nstatic_assert(__is_same(decltype(b), B<3,2>));`,true);
run('p2582-partial-offset-mismatch',`template<int N,int M> struct A { A(); };\ntemplate<int N> struct A<N,N+1> { A(int); };\ntemplate<int N=1,int M=3> struct B : A<N,N+2> { using A<N,N+2>::A; };\nB b{42};`,false,'no viable constructor or deduction guide');
run('p2582-partial-nontype-pack',`template<int N> struct IC {};\ntemplate<int... Ns> struct A { A(); };\ntemplate<int N, int... Ns> struct A<N, Ns...> { A(IC<N>, IC<Ns>...); };\ntemplate<int N=1, int... Ns> struct B : A<N, Ns...> { using A<N, Ns...>::A; };\nB b{IC<3>{}, IC<4>{}, IC<5>{}};\nstatic_assert(__is_same(decltype(b), B<3,4,5>));`,true);
run('p2582-partial-nontype-pack-empty-tail',`template<int N> struct IC {};\ntemplate<int... Ns> struct A { A(); };\ntemplate<int N, int... Ns> struct A<N, Ns...> { A(IC<N>, IC<Ns>...); };\ntemplate<int N=1, int... Ns> struct B : A<N, Ns...> { using A<N, Ns...>::A; };\nB b{IC<3>{}};\nstatic_assert(__is_same(decltype(b), B<3>));`,true);
run('p2582-partial-ttp-pack-constrained',`template<class> struct X { using type = int; };\ntemplate<class> struct Y { using type = int; };\ntemplate<template<class> class TT> concept HasType = requires { typename TT<int>::type; };\ntemplate<template<class> class... TTs> struct A { A(); };\ntemplate<template<class> class TT, template<class> class... TTs> requires HasType<TT> struct A<TT, TTs...> { A(TT<int>, TTs<int>...); };\ntemplate<template<class> class TT = X, template<class> class... TTs> struct B : A<TT, TTs...> { using A<TT, TTs...>::A; };\nB b{X<int>{}, Y<int>{}};\nstatic_assert(__is_same(decltype(b), B<X,Y>));`,true);
run('p2582-partial-ttp-pack-constrained-negative',`template<class> struct Bad {};\ntemplate<class> struct Y { using type = int; };\ntemplate<template<class> class TT> concept HasType = requires { typename TT<int>::type; };\ntemplate<template<class> class... TTs> struct A { A(); };\ntemplate<template<class> class TT, template<class> class... TTs> requires HasType<TT> struct A<TT, TTs...> { A(TT<int>, TTs<int>...); };\ntemplate<template<class> class TT = Bad, template<class> class... TTs> struct B : A<TT, TTs...> { using A<TT, TTs...>::A; };\nB b{Bad<int>{}, Y<int>{}};`,false,'candidate template ignored: constraints not satisfied [with TT = Bad, TTs = <Y>]');
run('p2582-partial-nontype-pack-constrained',`template<int N> struct IC {};\ntemplate<int N> concept Pos = (N > 0);\ntemplate<int... Ns> struct A { A(); };\ntemplate<int N, int... Ns> requires Pos<N> struct A<N, Ns...> { A(IC<N>, IC<Ns>...); };\ntemplate<int N=1,int... Ns> struct B : A<N, Ns...> { using A<N, Ns...>::A; };\nB b{IC<3>{}, IC<4>{}};\nstatic_assert(__is_same(decltype(b), B<3,4>));`,true);
run('p2582-partial-nontype-pack-constrained-negative',`template<int N> struct IC {};\ntemplate<int N> concept Pos = (N > 0);\ntemplate<int... Ns> struct A { A(); };\ntemplate<int N, int... Ns> requires Pos<N> struct A<N, Ns...> { A(IC<N>, IC<Ns>...); };\ntemplate<int N=-1,int... Ns> struct B : A<N, Ns...> { using A<N, Ns...>::A; };\nB b{IC<-1>{}, IC<4>{}};`,false,'candidate template ignored: constraints not satisfied [with N = -1, Ns = <4>]');
run('p2582-partial-ttp-pack',`template<class> struct X {};\ntemplate<template<class> class... TTs> struct A { A(); };\ntemplate<template<class> class TT, template<class> class... TTs> struct A<TT, TTs...> { A(int); };\ntemplate<template<class> class TT = X, template<class> class... TTs> struct B : A<TT, TTs...> { using A<TT, TTs...>::A; };\nB b{42};\nstatic_assert(__is_same(decltype(b), B<X>));`,true);
run('p2582-partial-ttp-pack-tail',`template<class> struct X {};\ntemplate<class> struct Y {};\ntemplate<template<class> class... TTs> struct A { A(); };\ntemplate<template<class> class TT, template<class> class... TTs> struct A<TT, TTs...> { A(TT<int>, TTs<int>...); };\ntemplate<template<class> class TT = X, template<class> class... TTs> struct B : A<TT, TTs...> { using A<TT, TTs...>::A; };\nB b{X<int>{}, Y<int>{}};\nstatic_assert(__is_same(decltype(b), B<X,Y>));`,true);
run('p2582-partial-pack-constrained',`template<class T> concept Big = (sizeof(T) > 1);\ntemplate<class... Ts> struct A { A(); };\ntemplate<class T, class... Ts> requires Big<T> struct A<T*, Ts...> { A(T*, Ts...); };\ntemplate<class T, class... Ts> struct B : A<T*, Ts...> { using A<T*, Ts...>::A; };\nint* p = nullptr;\nB b{p};\nstatic_assert(__is_same(decltype(b), B<int>));`,true);
run('p2582-partial-pack-constrained-negative',`template<class T> concept Big = (sizeof(T) > 1);\ntemplate<class... Ts> struct A { A(); };\ntemplate<class T, class... Ts> requires Big<T> struct A<T*, Ts...> { A(T*, Ts...); };\ntemplate<class T, class... Ts> struct B : A<T*, Ts...> { using A<T*, Ts...>::A; };\nchar* q = nullptr;\nB b{q};`,false,'constraints not satisfied');
run('p2582-partial-pack-base',`template<class... Ts> struct A { A(Ts...); };\ntemplate<class T, class... Ts> struct A<T*, Ts...> { A(T*, Ts...); };\ntemplate<class T, class... Ts> struct B : A<T*, Ts...> { using A<T*, Ts...>::A; };\nint* p = nullptr;\nB b{p};\nstatic_assert(__is_same(decltype(b), B<int>));`,true);
run('p2582-partial-pack-tail',`template<class... Ts> struct A { A(Ts...); };\ntemplate<class T, class... Ts> struct A<T*, Ts...> { A(T*, Ts...); };\ntemplate<class T, class... Ts> struct B : A<T*, Ts...> { using A<T*, Ts...>::A; };\nint* p = nullptr;\nB b{p, 2, 3.0};\nstatic_assert(__is_same(decltype(b), B<int,int,double>));`,true);
run('p2582-primary-constrained-tt',`template<class> struct X { using type = int; };\ntemplate<template<class> class TT> concept HasType = requires { typename TT<int>::type; };\ntemplate<template<class> class TT> requires HasType<TT> struct A { A(TT<int>); };\ntemplate<template<class> class TT> struct B : A<TT> { using A<TT>::A; };\nB b{X<int>{}};\nstatic_assert(__is_same(decltype(b), B<X>));`,true);
run('p2582-primary-constrained-tt-negative',`template<class> struct Bad {};\ntemplate<template<class> class TT> concept HasType = requires { typename TT<int>::type; };\ntemplate<template<class> class TT> requires HasType<TT> struct A { A(TT<int>); };\ntemplate<template<class> class TT> struct B : A<TT> { using A<TT>::A; };\nB b{Bad<int>{}};`,false,'constraints not satisfied');
run('p2582-primary-constrained-parameter',`template<class T> concept Big = (sizeof(T) > 1);\ntemplate<Big T> struct A { A(T); };\ntemplate<class T> struct B : A<T> { using A<T>::A; };\nint x = 1;\nB b{x};\nstatic_assert(__is_same(decltype(b), B<int>));`,true);
run('p2582-primary-constrained-parameter-negative',`template<class T> concept Big = (sizeof(T) > 1);\ntemplate<Big T> struct A { A(T); };\ntemplate<class T> struct B : A<T> { using A<T>::A; };\nchar c = 1;\nB b{c};`,false,'constraints not satisfied');
run('p2582-guide-reordered-constrained',`template<class A,class B> concept Order = (sizeof(A) >= sizeof(B));\ntemplate<class T,class U> struct Base { Base(void*, void*); };\ntemplate<class T,class U> requires Order<T,U> Base(T*, U*) -> Base<U,T>;\ntemplate<class X,class Y> struct D : Base<Y,X> { using Base<Y,X>::Base; };\nlong* lp = nullptr; char* cp = nullptr;\nD d{lp, cp};\nstatic_assert(__is_same(decltype(d), D<long,char>));`,true);
// Base<U,T> matches Base<Y,X>, so the call (char*,long*) binds X=char, Y=long.
run('p2582-guide-reordered-constrained-negative',`template<class A,class B> concept Order = (sizeof(A) >= sizeof(B));\ntemplate<class T,class U> struct Base { Base(void*, void*); };\ntemplate<class T,class U> requires Order<T,U> Base(T*, U*) -> Base<U,T>;\ntemplate<class X,class Y> struct D : Base<Y,X> { using Base<Y,X>::Base; };\nchar* cp = nullptr; long* lp = nullptr;\nD d{cp, lp};`,false,'candidate template ignored: constraints not satisfied [with X = char, Y = long]');
run('p2582-guide-head-requires-constrained',`template<class T> concept Big = (sizeof(T) > 1);\ntemplate<class T> struct A { A(void*); };\ntemplate<class T> requires Big<T> A(T*) -> A<T>;\ntemplate<class T> struct B : A<T> { using A<T>::A; };\nint* p = nullptr;\nB b{p};\nstatic_assert(__is_same(decltype(b), B<int>));`,true);
run('p2582-guide-head-requires-constrained-negative',`template<class T> concept Big = (sizeof(T) > 1);\ntemplate<class T> struct A { A(void*); };\ntemplate<class T> requires Big<T> A(T*) -> A<T>;\ntemplate<class T> struct B : A<T> { using A<T>::A; };\nchar* q = nullptr;\nB b{q};`,false,'candidate template ignored: constraints not satisfied [with T = char]');
run('p2582-guide-template-constrained',`template<class T> concept Big = (sizeof(T) > 1);\ntemplate<class T> struct A { A(void*); };\ntemplate<Big T> A(T*) -> A<T>;\ntemplate<class T> struct B : A<T> { using A<T>::A; };\nint* p = nullptr;\nB b{p};\nstatic_assert(__is_same(decltype(b), B<int>));`,true);
run('p2582-guide-template-constrained-negative',`template<class T> concept Big = (sizeof(T) > 1);\ntemplate<class T> struct A { A(void*); };\ntemplate<Big T> A(T*) -> A<T>;\ntemplate<class T> struct B : A<T> { using A<T>::A; };\nchar* q = nullptr;\nB b{q};`,false,'candidate template ignored: constraints not satisfied [with T = char]');
run('p2582-derived-constrained-parameter-explicit',`template<class T> concept Small = (sizeof(T) == 1);\ntemplate<class T> struct A { A(int); };\ntemplate<class T = int> A(double) -> A<T>;\ntemplate<Small T = char> struct B : A<T> { using A<T>::A; };\nB b(1.0);\nstatic_assert(__is_same(decltype(b), B<char>));`,true);
run('p2582-derived-constrained-parameter-explicit-negative',`template<class T> concept Small = (sizeof(T) == 1);\ntemplate<class T> struct A { A(int); };\ntemplate<class T = int> A(double) -> A<T>;\ntemplate<Small T = long> struct B : A<T> { using A<T>::A; };\nB b(1.0);`,false,'candidate template ignored: constraints not satisfied [with T = long]');
run('p2582-derived-constraint-explicit',`template<class T> concept Small = (sizeof(T) == 1);\ntemplate<class T> struct A { A(int); };\ntemplate<class T = int> A(double) -> A<T>;\ntemplate<class T = char> requires Small<T> struct B : A<T> { using A<T>::A; };\nB b(1.0);\nstatic_assert(__is_same(decltype(b), B<char>));`,true);
run('p2582-derived-constraint-explicit-negative',`template<class T> concept Small = (sizeof(T) == 1);\ntemplate<class T> struct A { A(int); };\ntemplate<class T = int> A(double) -> A<T>;\ntemplate<class T = long> requires Small<T> struct B : A<T> { using A<T>::A; };\nB b(1.0);`,false,'candidate template ignored: constraints not satisfied [with T = long]');
run('p2582-primary-explicit-constrained',`template<class T> concept Big = (sizeof(T) > 1);\ntemplate<class T> requires Big<T> struct A { A(int); };\ntemplate<class T = int> A(double) -> A<T>;\ntemplate<class T = int> struct B : A<T> { using A<T>::A; };\nB b(1.0);\nstatic_assert(__is_same(decltype(b), B<int>));`,true);
run('p2582-primary-explicit-constrained-negative',`template<class T> concept Big = (sizeof(T) > 1);\ntemplate<class T> requires Big<T> struct A { A(); };\ntemplate<class T = char> A(double) -> A<T>;\ntemplate<class T = char> struct B : A<T> { using A<T>::A; };\nB b(1.0);`,false,'constraints not satisfied');
run('p2582-primary-constrained-base',`template<class T> concept Big = (sizeof(T) > 1);\ntemplate<class T> requires Big<T> struct A { A(T); };\ntemplate<class T> struct B : A<T> { using A<T>::A; };\nint x = 1;\nB b{x};\nstatic_assert(__is_same(decltype(b), B<int>));`,true);
run('p2582-primary-constrained-base-negative',`template<class T> concept Big = (sizeof(T) > 1);\ntemplate<class T> requires Big<T> struct A { A(T); };\ntemplate<class T> struct B : A<T> { using A<T>::A; };\nchar c = 1;\nB b{c};`,false,'constraints not satisfied');
run('p2582-partial-constrained-base',`template<class T> concept Big = (sizeof(T) > 1);\ntemplate<class T> struct A { A(); };\ntemplate<class T> requires Big<T> struct A<T*> { A(T*); };\ntemplate<class T> struct B : A<T*> { using A<T*>::A; };\nint* p = nullptr;\nB b{p};\nstatic_assert(__is_same(decltype(b), B<int>));`,true);
run('p2582-partial-constrained-base-negative',`template<class T> concept Big = (sizeof(T) > 1);\ntemplate<class T> struct A { A(void*); };\ntemplate<class T> requires Big<T> struct A<T*> { A(T*); };\ntemplate<class T> struct B : A<T*> { using A<T*>::A; };\nchar* q = nullptr;\nB b{q};`,false,'constraints not satisfied');
run('p2582-partial-specialization-base',`template<class T> struct A { A(T); };\ntemplate<class T> struct A<T*> { A(T*); };\ntemplate<class T> struct B : A<T*> { using A<T*>::A; };\nint* p = nullptr;\nB b{p};\nstatic_assert(__is_same(decltype(b), B<int>));`,true);
run('p2582-explicit-copy-negative',`struct E { explicit E(int); };
template<class T> struct ED : E { using E::E; };
ED e = 5;`,false,'explicit constructor is not a candidate');
run('p2582-swapped-params',`template<class T,class U> struct PB { PB(T,U); };
template<class T,class U> struct SD : PB<U,T> { using PB<U,T>::PB; };
SD s{1,2.0};
static_assert(__is_same(decltype(s), SD<double,int>));`,true);
run('p2582-base-default-param',`template<class T,class U=double> struct PB { PB(T,U); };\ntemplate<class T> struct PD : PB<T> { using PB<T>::PB; };\nPD p{1,2.0};\nstatic_assert(__is_same(decltype(p), PD<int>));`,true);
run('p1949-nfc',`int a\u0301 = 1;`,false,'identifier is not in Unicode normalization form C (NFC)');
run('p2071-named-ucn',`int \\N{GREEK SMALL LETTER ALPHA} = 1;`,true);

// Keep the actual deduction sites and assert the chosen specialization.
const fixedBase = `template<class T, class U, class V> struct F { F(T,U,V); };
template<class T, class U> struct G : F<U,T,int> { using F<U,T,int>::F; };`;
runAst('p2582-fixed-reordered', fixedBase + `
G g(true,'a',1);
static_assert(__is_same(decltype(g), G<char,bool>));`,
['auto (U, T, int) -> G<T, U>', 'auto (bool, char, int) -> G<char, bool>']);
run('p2582-fixed-reordered-invalid',fixedBase + `G g(true,'a',"");`,false,'no viable');
run('p2582-fixed-reordered-cxx20',fixedBase + `G g(true,'a',1);`,false,'no viable',null,'c++20');
const repeatBase = `template<class X, class Y> struct A { A(X,Y); };
template<class T> struct B : A<T,T> { using A<T,T>::A; };`;
run('p2582-repeated-type',repeatBase+`B b(1,2); static_assert(__is_same(decltype(b), B<int>));`,true);
run('p2582-repeated-type-conflict',repeatBase+`B b(1,2.0);`,false,'deduced conflicting types');
const arrayBase = `template<class T,int N> struct A { A(T (&)[N]); };
template<class T> struct B : A<T,3> { using A<T,3>::A; };`;
runAst('p2582-fixed-size',arrayBase+`int a[3]; B b(a);`,['auto (int (&)[3]) -> B<int>']);
run('p2582-fixed-size-conflict',arrayBase+`int a[4]; B b(a);`,false,'no viable');
run('p2582-base-pointer-constraints',`
template<class T> requires __is_pointer(T) struct A { A(T) requires __is_pointer(T); };
template<class T> struct B : A<T*> { using A<T*>::A; };
int *p; B b(p); static_assert(__is_same(decltype(b), B<int>));`,true);
run('p2582-base-pointer-rejected',`
template<class T> struct A { A(T) requires (!__is_pointer(T)); };
template<class T> struct B : A<T*> { using A<T*>::A; };
int *p; B b(p);`,false,'constraints not satisfied');
run('p2582-base-ctor-requires',`
template<class T,class U> struct A { template<class V> requires __is_same(T,V*) A(T,U,V); };
template<class T> struct B : A<T*,int> { using A<T*,int>::A; };
int *p; B b(p,2,3); static_assert(__is_same(decltype(b), B<int>));`,true);
run('p2582-base-nested-template-id',`
template<class T> struct W {};
template<class T> struct A { A(T); };
template<class T> struct B : A<W<T>> { using A<W<T>>::A; };
B b(W<int>{}); static_assert(__is_same(decltype(b), B<int>));`,true);
run('p2582-nested-derived-outer-args',`
template<class X,class Y> struct A { A(X,Y); };
template<class Outer> struct Q {
  template<class T> struct B : A<Outer,T> { using A<Outer,T>::A; };
};
Q<char>::B b('a',2.0); static_assert(__is_same(decltype(b), Q<char>::B<double>));`,true);
run('p2582-two-specializations',`
template<class X,class Y> struct A { A(); A(X,Y); };
template<class T> struct D : A<T,const T*>, A<const T*,T> {
  using A<T,const T*>::A;
  using A<const T*,T>::A;
};
D a('a',""); D b("",'b');
static_assert(__is_same(decltype(a), D<char>));
static_assert(__is_same(decltype(b), D<char>));`,true);

// [over.match.class.deduct] An injected name refers to a unique direct base.
run('p2582-injected-base',`
template<class T,class U,class V> struct F { F(T,U,V); };
template<class T,class U> struct G : F<U,T,int> { using G::F::F; };
G g(true,'a',1); static_assert(__is_same(decltype(g),G<char,bool>));`,true);
run('p2582-injected-ambiguous',`
template<class T> struct A { A(T); A(); };
template<class T> struct B : A<T>, A<T*> { using B::A::A; };
B b(1);`,false,'no viable');
run('p2582-unrelated-qualified-base',`
template<class T> struct A { A(T); };
template<class T> struct Other : A<T> {};
template<class T> struct B : A<T> { using Other<T>::A::A; };
B b(1);`,false,'no viable');
run('p2582-no-using',`
template<class T> struct A { A(T); };
template<class T> struct B : A<T> {};
B b(42);`,false,'no viable');
run('p2582-fixed-base-no-deduction',`
template<class T> struct A { A(T); };
template<class T> struct B : A<int> { using A<int>::A; };
B b(42);`,false,'no viable');

const concrete = `template<class T> struct A { A(T); };
template<class T> struct B : A<T> { using A<T>::A; };`;
run('p2582-late-guide',concrete+`
B first(1); static_assert(__is_same(decltype(first), B<int>));
A(int) -> A<char>;
B next(2); B again(3);
static_assert(__is_same(decltype(next), B<char>));
static_assert(__is_same(decltype(again), B<char>));`,true);
run('p2582-concrete-reordered',`
template<class T,class U> struct A { A(T,U); };
A(int,int) -> A<short,long>;
template<class T,class U> struct B : A<U,T> { using A<U,T>::A; };
B b(1,2); static_assert(__is_same(decltype(b),B<long,short>));`,true);
run('p2582-concrete-constraint',`
template<class T> struct A { A(T); };
A(int) -> A<char>;
template<class T> requires (sizeof(T)>1) struct B : A<T> { using A<T>::A; };
B b(1); static_assert(__is_same(decltype(b), B<int>));`,true);
run('p2582-concrete-pointer',`
template<class T> struct A { A(int); };
A(int) -> A<char*>;
template<class T> struct B : A<T*> { using A<T*>::A; };
B b(1); static_assert(__is_same(decltype(b), B<char>));`,true);
run('p2582-concrete-mismatch',`
template<class T> struct A { A(int); };
A(int) -> A<char>;
template<class T> struct B : A<T*> { using A<T*>::A; };
B b(1);`,false,'no viable');
run('p2582-concrete-explicit',`
template<class T> struct A { A(int); };
explicit A(int) -> A<char>;
template<class T> struct B : A<T> { using A<T>::A; };
B b = 1;`,false,'explicit constructor is not a candidate');
run('p2582-concrete-alias-control',`
template<class T> struct A { A(T); };
A(int) -> A<char>;
template<class T> using Alias = A<T>;
Alias a(1); static_assert(__is_same(decltype(a), A<char>));`,true);

run('p2582-own-with-defaulted-base-param',`
template<class T> struct A { A(); A(T,int=0); };
template<class T> struct B : A<T> { B(T); using A<T>::A; };
B b(1); static_assert(__is_same(decltype(b),B<int>));`,true);
run('p2582-two-base-defaults',`
template<class T,class U> struct A { A(); A(T,U); };
template<class T,class U> struct C { C(); C(T,U); };
template<class T=int,class U=int> struct B : A<T,U*>, C<U*,T> {
  using A<T,U*>::A; using C<U*,T>::C;
};
B a(1,""); B c("",1); B d;
static_assert(__is_same(decltype(a), B<int,const char>));
static_assert(__is_same(decltype(c), B<int,const char>));
static_assert(__is_same(decltype(d), B<int,int>));`,true);
run('p2582-sibling-ambiguity',`
template<class T> struct A { A(T); };
template<class T> struct C { C(T); };
template<class T> struct B : A<T>, C<T> { using A<T>::A; using C<T>::C; };
B b(1);`,false,'ambiguous deduction');
const chain = `template<class T> requires (sizeof(T)>1) struct A { A(T); };
template<class T> struct B : A<T> { using A<T>::A; };
template<class T> struct C : B<T> { using B<T>::B; };`;
run('p2582-chain',chain+`C c(1); static_assert(__is_same(decltype(c),C<int>));`,true);
run('p2582-chain-constraint',chain+`C c('a');`,false,'constraints not satisfied');
run('p2582-chain-pointer',`
template<class T> struct A { A(T); };
template<class T> struct B : A<T*> { using A<T*>::A; };
template<class T> struct C : B<T*> { using B<T*>::B; };
int **p; C c(p); static_assert(__is_same(decltype(c),C<int>));`,true);
require('./p2582Inherited')(run,runAst);
require('./p2582Guides')(run,runAst);
require('./p2582Dependent')(run,runAst);
