'use strict';

// Separate translation units, no library headers. A dependent result can hide
// a failing static_assert, so check the selected specialization in the AST too.
module.exports = function inheritedGuideProbes(run, runAst) {
  const same = `template<class,class> inline constexpr bool same = false;
template<class T> inline constexpr bool same<T,T> = true;
`;
  const ctor = 'template<class T> struct A { A(T); };\n';
  const erased = 'template<class T> struct A { A(void*); };\n';
  const derived = 'template<class T> struct B : A<T> { using A<T>::A; };\n';
  const leaf = 'template<class T> struct C : B<T> { using B<T>::B; };\n';
  const ptr = 'int *p = nullptr; ';
  const byPointer = 'template<class U> A(U*) -> A<U>;\n';
  const toConstPointer = 'template<class U> A(U*) -> A<const U*>;\n';
  const noGuide = 'no viable constructor or deduction guide';
  const constraint = 'constraints not satisfied';

  function check(id, declarations, call, expected, ast, mode) {
    const name = 'p2582-guide-' + id;
    const positive = /^[A-Z]</.test(expected);
    const assertion = positive ? ` static_assert(same<decltype(z),${expected}>);` : '';
    const source = same + declarations + '\n' + call + assertion + '\n';
    if (ast) runAst(name, source, [ast]);
    else run(name, source, positive, positive ? null : expected, null, mode);
  }

  // Guides inherited across multiple using-declarations, including later declarations.
  check('chain-guide',
    erased + byPointer + derived + leaf,
    ptr + 'C z(p);', 'C<int>',
    "implicit used <deduction guide for C> 'auto (int *) -> C<int>'");
  check('chain-late',
    erased + derived + leaf + 'C<int> y(nullptr);\n' + byPointer,
    ptr + 'C z(p);', 'C<int>');
  check('chain-revisit',
    ctor + derived + leaf + 'C y(1);\n' + toConstPointer,
    ptr + 'C z(p);', 'C<const int*>');
  check('chain-concrete',
    ctor + derived + leaf + 'C y(1);\nA(int)->A<char>;\n',
    'C z(1);', 'C<char>');
  check('chain-pointer',
    erased + byPointer + derived + 'template<class T>struct C:B<T*>{using B<T*>::B;};',
    'int**pp;C z(pp);', 'C<int>');

  // Match the result of the guide against the entire base pattern.
  check('wrapped-explicit',
    erased + byPointer + 'template<class T>struct B:A<T*>{using A<T*>::A;};',
    'int**pp;B z(pp);', 'B<int>');
  check('wrapped-mismatch',
    erased + byPointer + 'template<class T>struct B:A<T*>{using A<T*>::A;};',
    ptr + ' B z(p);', noGuide);
  check('extra-guide',
    'template<class T>struct A{A(int,double);};template<class X,class Y>A(X,Y)->A<Y>;' + derived,
    'B z(1,2.);', 'B<double>');
  check('extra-constraint',
    'template<class T>struct A{A(int,double);};template<class X,class Y> requires (sizeof(X)>1) A(X,Y)->A<Y>;' + derived,
    'B z(1,2.);', 'B<double>',
    "implicit used <deduction guide for B> 'auto (int, double) -> B<double>'");
  check('extra-bad',
    'template<class T>struct A{A(int,double);};template<class X,class Y> requires (sizeof(X)>1) A(X,Y)->A<Y>;' + derived,
    "B z('x',2.);", constraint);
  check('guide-vs-ctor',
    ctor + 'template<class U>A(U)->A<const U>;\n' + derived,
    'B z(1);', 'B<const int>');
  check('same-guide',
    ctor + 'template<class U>A(U)->A<U>;\n' + derived,
    'B z(1);', 'B<int>');
  check('named-swap',
    'template<class T,class U>struct A{A(int,double);}; template<class U,class T> A(U,T)->A<U,T>;template<class T,class U>struct B:A<T,U>{using A<T,U>::A;};',
    'B z(1,2.);', 'B<int,double>');

  // A fixed parameter list wins over a variadic guide. Check construction separately.
  check('dg-pack',
    'template<class... T>struct A{A(int,double);};template<class... U>A(U...)->A<U...>;template<class... T> struct B:A<T...>{using A<T...>::A;};',
    'B z(1,2.);', 'B<>',
    "implicit used <deduction guide for B> 'auto (int, double) -> B<>'");
  check('late-pack',
    'template<class... T>struct A{A(T...);};template<class... T>struct B:A<T...>{using A<T...>::A;}; B first(1);template<class... T>A(T*...)->A<T...>;',
    ptr + 'B z(p);', "no matching constructor for initialization of 'B<int>'");
  check('late-pack-real',
    'template<class... T>struct A{A(T...);A(void*);};template<class... T>struct B:A<T...>{using A<T...>::A;}; B first(1);template<class... T>A(T*...)->A<T...>;',
    ptr + 'B z(p);', 'B<int>',
    "implicit used <deduction guide for B> 'auto (int *) -> B<int>'");
  check('late-concrete-pack',
    'template<class... T>struct A{A(T...);};template<class... T>struct B:A<T...>{using A<T...>::A;}; B first(1);A(int)->A<char>;',
    'B z(1);', 'B<char>',
    "implicit used <deduction guide for B> 'auto (int) -> B<char>'");

  // Kwon also inspects constructors from a matching partial specialization.
  check('partial-ctor',
    'template<class T>struct A;template<class T>struct A<T*>{template<class U> A(T,U);};template<class T> struct B:A<T*>{using A<T*>::A;};' + leaf,
    'C z(1,2.);', 'C<int>');
  check('partial-explicit',
    'template<class T>struct A;template<class T>struct A<T*>{A(void*);};template<class U>A(U*)->A<U*>;template<class T>struct B:A<T*>{using A<T*>::A;};',
    ptr + 'B z(p);', 'B<int>');
  check('partial-fixed',
    'template<class T,class U>struct A;template<class T>struct A<T*,int>{A(T);};template<class T>struct B:A<T*,int>{using A<T*,int>::A;};',
    'B z(1);', 'B<int>');
  check('partial-array',
    'template<class T>struct A;template<class T,int N>struct A<T[N]>{A(T(&)[N]);};template<class T,int N>struct B:A<T[N]>{using A<T[N]>::A;};',
    'int a[3]; B z(a);', 'B<int,3>');
  check('partial-extra',
    'template<class T>struct A;template<class T>struct A<T*>{A(T);};template<class T>struct B:A<T**>{using A<T**>::A;};',
    ptr + 'B z(p);', 'B<int>');
  check('partial-amb',
    'template<class T,class U>struct A;template<class T,class U>struct A<T*,U>{A(T,U);};template<class T,class U>struct A<T,U*>{A(T,U);};template<class X,class Y>struct B:A<X*,Y*>{using A<X*,Y*>::A;};',
    'B z(1,2.);', noGuide);
  check('partial-order',
    'template<class T>struct A;template<class T>struct A<T*>{A(int);};template<class T>struct A<T**>{A(T);};template<class T>struct B:A<T**>{using A<T**>::A;};',
    'B z(1);', 'B<int>');

  // Supply missing template arguments in the correct context.
  check('late-default',
    'template<class T,class U=T*>struct A{A(T); A(void*);};' + derived + 'B first(1);template<class X>A(X*)->A<X>;',
    ptr + 'B z(p);', 'B<int>');
  check('concrete-default',
    'template<class T,class U=T*>struct A{A(T);};A(int)->A<char>;' + derived,
    'B z(1);', 'B<char>');
  check('derived-default',
    ctor + 'A(int)->A<char>;template<class T,class U=T*>struct B:A<T>{using A<T>::A;};',
    'B z(1);', 'B<char,char*>');
  check('derived-nt',
    ctor + 'A(int)->A<char>;template<class T,int N=sizeof(T)>struct B:A<T>{using A<T>::A;};',
    'B z(1);', 'B<char,1>');
  check('derived-tt',
    ctor + 'A(int)->A<char>;template<class T,template<class>class U=A>struct B:A<T>{using A<T>::A;};',
    'B z(1);', 'B<char,A>');
  check('derived-missing',
    ctor + 'A(int)->A<char>;template<class T,class U>struct B:A<T>{using A<T>::A;};',
    'B z(1);', noGuide);

  // Alias templates, copy initialization and language mode controls.
  check('alias-base',
    ctor + 'template<class X>using L=A<X*>;template<class T>struct B:L<T>{using L<T>::L;};',
    ptr + 'B z(p);', 'B<int>');
  check('alias-chain',
    ctor + 'template<class X>using L=A<X>;template<class X>using M=L<X*>;template<class T>struct B:M<T>{using M<T>::M;};',
    ptr + 'B z(p);', 'B<int>');
  check('guide-using-alias',
    erased + byPointer + 'template<class X>using L=A<X>;template<class T>struct B:L<T>{using L<T>::L;};',
    ptr + 'B z(p);', 'B<int>');
  check('class-alias',
    ctor + derived + 'template<class T>using L=B<T>;',
    'L z(1);', 'B<int>');
  check('copy-base',
    ctor + derived,
    'A a(1); B z(a);', "no matching constructor for initialization of 'B<int>'");
  check('default-derived',
    ctor + 'template<class T=int>struct B:A<T>{using A<T>::A;};',
    'B z(1);', 'B<int>');
  check('template-default',
    'template<class T, int N=sizeof(T)>struct A{A(T);};' + derived + leaf,
    'C z(1);', 'C<int>');
  check('pack-indirect',
    'template<class... T>struct A{A(T...);};template<class... T>struct B:A<T...>{using A<T...>::A;};template<class... T>struct C:B<T...>{using B<T...>::B;};',
    'C z(1,2.);', 'C<int,double>');
  check('concrete-chain',
    ctor + 'A(int)->A<char>;\n' + derived + leaf,
    'C z(1);', 'C<char>');
  check('no-inheritance',
    ctor + 'template<class T>struct B:A<T>{};',
    'B z(1);', noGuide);
  check('mode20',
    erased + byPointer + derived,
    ptr + 'B z(p);', noGuide, null, 'c++20');
  check('negative-fixed',
    ctor + 'template<class T>struct B:A<int>{using A<T>::A;};',
    'B z(1);', noGuide);
  check('partial-cv',
    'template<class T>struct A;template<class U>struct A<const U*>{A(U);};template<class T>struct B:A<T*>{using A<T*>::A;};',
    'B z(3);', noGuide);
  check('fixed-concrete',
    'template<class T,class U>struct A{A(T,U);};A(int,int)->A<char,int>;template<class T>struct B:A<T,int>{using A<T,int>::A;};',
    'B z(1,2);', 'B<char>');
  check('fixed-template',
    'template<class T,class U>struct A{A(void*,U);};template<class V>A(V*,int)->A<V,int>;template<class T>struct B:A<T,int>{using A<T,int>::A;};',
    ptr + 'B z(p,2);', 'B<int>');

  // Deducibility, constraints, repeated lookup and recursion.
  check('fixed-invalid',
    erased + 'template<class U>A(U*)->A<U>;' + 'template<class T> struct B:A<T**>{using A<T**>::A;};',
    ptr + 'B z(p);', noGuide);
  check('nt-skip',
    'template<class T, int N=sizeof(T)> struct A{A(int);};template<class T,int N> A(T)->A<T,N>;template<int M=0,class T=void> struct B:A<T>{using A<T>::A;};',
    'B z(1);', 'deduction guide template contains a template parameter that cannot be deduced');
  check('t-skip',
    erased + byPointer + 'template<class T=int,class U=void>struct B:A<U>{using A<U>::A;};',
    'double*q;B z(q);', 'B<int,double>');
  check('extra-t',
    erased + byPointer + 'template<class T,class U=T*>struct B:A<T>{using A<T>::A;};',
    ptr + 'B z(p);', 'B<int,int*>');
  check('pack-real',
    'template<class... U>struct A{A(void*,void*);};template<class... T>A(T*...)->A<T...>;template<class... T>struct B:A<T...>{using A<T...>::A;};',
    'double*q;int*p;B z(p,q);', 'B<int,double>',
    "implicit used <deduction guide for B> 'auto (int *, double *) -> B<int, double>'");
  check('constraint-reject',
    erased + byPointer + 'template<class T> requires (sizeof(T)>1) struct B:A<T>{using A<T>::A;};',
    'char*q;B z(q);', constraint);
  check('constraint-accept',
    erased + byPointer + 'template<class T> requires (sizeof(T)>1) struct B:A<T>{using A<T>::A;};',
    'long*q;B z(q);', 'B<long>');
  check('constraint-filter',
    ctor + 'template<class U>A(U)->A<const U>;template<class T> requires (!same<T,const T>) struct B:A<T>{using A<T>::A;};',
    'B z(1);', 'B<int>');
  check('guide-fixed-target',
    erased + 'template<class T>A(T*)->A<char>;\n' + derived,
    ptr + 'B z(p);', 'B<char>');
  check('coincidence',
    erased + 'template<class T>A(T*)->A<const T*>;\n' + 'template<class T>struct B:A<const T*>{using A<const T*>::A;};',
    ptr + 'B z(p);', 'B<int>');
  check('alias-deduction',
    erased + byPointer + derived + 'template<class T>using L=B<T*>;',
    'int**pp;L z(pp);', 'B<int*>');
  check('repeated',
    erased + byPointer + derived + leaf,
    ptr + 'C a(p);C b(p);C z(p);', 'C<int>');
  check('no-base-guide',
    'template<class T>struct A;template<class T>struct B:A<T>{using A<T>::A;};',
    'B z(1);', noGuide);
  check('recursive',
    'template<class T>struct B;template<class T>struct A:B<T>{using B<T>::B;};template<class T>struct B:A<T>{using A<T>::A;};',
    'B z(1);', noGuide);
  check('nt-default',
    'template<class T,int N=sizeof(T)>struct A{A(T);};A(int)->A<char>;' + derived,
    'B z(1);', 'B<char>');
  check('fixed-wrong',
    'template<class T,class U>struct A{A(T,U);};A(int,int)->A<char,double>;template<class T>struct B:A<T,int>{using A<T,int>::A;};',
    'B z(1,2);', 'B<int>');

  // A successful deduction still needs to match non-deduced operands.
  check('wrong-nt',
    'template<class T,int N=sizeof(T)>struct A{A(T);};A(int)->A<char,9>;' + derived,
    'B z(1);', 'B<int>');
  check('wrong-tt',
    'template<class T,class U=T*>struct A{A(T);};A(int)->A<char,int*>;' + derived,
    'B z(1);', 'B<int>');
  check('wrong-nt-expr',
    'template<int X,int Y>struct A{A(int);};A(int)->A<2,7>;template<int N=3>struct B:A<N,N+1>{using A<N,N+1>::A;};',
    'B z(1);', 'B<3>');
  check('valid-nt-expr',
    'template<int X,int Y>struct A{A(int);};A(int)->A<2,3>;template<int N=3>struct B:A<N,N+1>{using A<N,N+1>::A;};',
    'B z(1);', 'B<2>');
  check('missing-two',
    'template<class T> struct A{A(T);};template<class T,class U> struct B:A<T>{using A<T>::A;};',
    'B z(1);', noGuide);

  // Fixed prefixes, expanded packs and constraints on intermediate guides.
  check('early-pack',
    'template<class... T>struct A{A(T...);A(void*);};template<class... T>A(T*...)->A<T...>;template<class... T>struct B:A<T...>{using A<T...>::A;};',
    ptr + 'B z(p);', 'B<int>');
  check('mixed-pack-guide',
    'template<class X,class... U>struct A{A(void*,void*);};template<class... U>A(U*...)->A<U...>;template<class T,class... U>struct B:A<T,U...>{using A<T,U...>::A;};',
    'double*q;int*p;B z(p,q);', 'B<int,double>',
    "implicit used <deduction guide for B> 'auto (int *, double *) -> B<int, double>'");
  check('fixed-pack-guide',
    'template<class... T>struct A{A(void*,void*);};template<class... U>A(U*...)->A<U...>;template<class... T>struct B:A<int,T...>{using A<int,T...>::A;};',
    'double*q;int*p;B z(p,q);', 'B<double>',
    "implicit used <deduction guide for B> 'auto (int *, double *) -> B<double>'");
  check('constraint-two',
    erased + 'template<class U> requires (sizeof(U)>1) A(U*)->A<U>;\n' + derived + leaf,
    'char*q;C z(q);', constraint);
  check('constraint-two-ok',
    erased + 'template<class U> requires (sizeof(U)>1) A(U*)->A<U>;\n' + derived + leaf,
    'double*q;C z(q);', 'C<double>');
  check('late-three',
    erased + derived + leaf + 'template<class T>struct E:C<T>{using C<T>::C;};' + byPointer,
    ptr + 'E z(p);', 'E<int>');

  // The enclosing template and the member template have different argument lists.
  check('nested-wrap',
    'template<class T>struct Outer { template<class U>struct A{A(U*);}; };template<class T>struct B:Outer<T>::template A<T*>{using Outer<T>::template A<T*>::A;};',
    'int**pp;B z(pp);', 'B<int>');
  check('nested-diff',
    'template<class T>struct Outer { template<class U>struct A{A(T,U);}; };template<class T,class U>struct B:Outer<T>::template A<U>{using Outer<T>::template A<U>::A;};',
    'B z(1,2.);', 'B<int,double>');
  check('nested-reverse',
    'template<class T>struct Outer { template<class U>struct A{A(T,U);}; };template<class T,class U>struct B:Outer<U>::template A<T>{using Outer<U>::template A<T>::A;};',
    'B z(1,2.);', 'B<double,int>',
    "implicit used <deduction guide for B> 'auto (int, double) -> B<double, int>'");
  check('fixed-default',
    'template<class T>struct A{A(T);};template<class T=long>struct B:A<int>{using A<int>::A;};',
    'B z(1);', 'B<long>');
  check('chain-const',
    'template<class T>struct A{A(T);};template<class U>A(U)->A<const U>;' + derived + leaf,
    'C z(1);', 'C<const int>');
  check('opposite-alias',
    erased + 'template<class U>A(U*)->A<const U*>;template<class V>using Ptr=A<const V*>;template<class T> struct B:Ptr<T>{using Ptr<T>::Ptr;};',
    ptr + 'B z(p);', 'B<int>');
  check('alias-order',
    'template<class X,class Y>struct A{A(X,Y);};template<class T,class U>using Swap=A<U,T>;template<class X,class Y>struct B:Swap<X,Y>{using Swap<X,Y>::Swap;};',
    'B z(1,2.);', 'B<double,int>');
  check('ps-other-order',
    'template<class T>struct A;template<class T>struct A<T**>{A(T);};template<class T>struct A<T*>{A(int);};template<class T>struct B:A<T**>{using A<T**>::A;};',
    'B z(1);', 'B<int>');
  check('nondefault-reversed',
    'template<class T>struct A{A(void*);};template<class T>A(T*)->A<T>;template<class X, class U>struct B:A<U>{using A<U>::A;};',
    ptr + 'B z(p);', noGuide);

  // B's own constructor prevents an aggregate candidate from hiding a missing
  // copy guide. The inherited constructor alone would deduce B<A<int>>.
  const accepting = 'template<class U> B(U);';
  const copyBase = ctor + `template<class T> struct B : A<T> {
    using A<T>::A;
    ${accepting}
  };\n`;
  const copyPointer = ctor + `template<class T> struct B : A<T*> {
    using A<T*>::A;
    ${accepting}
  };\n`;
  const copyCall = 'A<int> a(1); B z(a);';
  check('copy-candidate', copyBase, copyCall, 'B<int>',
    "implicit used <deduction guide for B> 'auto (A<int>) -> B<int>'");
  check('copy-const', copyBase.replace(accepting, 'template<class U> B(const U&);'),
    'const ' + copyCall, 'B<int>');
  check('copy-pointer', copyPointer, 'A<int*> a(nullptr); B z(a);', 'B<int>');
  check('copy-mismatch', copyPointer, copyCall, noGuide);
  check('copy-transitive', ctor + derived +
    'template<class T> struct C : B<T> { using B<T>::B; template<class U> C(U); };',
    'A<int> a(1); C z(a);', 'C<int>');
  check('copy-self', ctor + derived, 'B a(1); B z(a);', 'B<int>');
  check('copy-derived-explicit', copyBase + 'template<class U> B(A<U>) -> B<char>;',
    copyCall, 'B<char>');
  check('copy-nousing', ctor + `template<class T> struct B : A<T> { ${accepting} };`,
    copyCall, noGuide);
  check('copy-constrained', ctor +
    `template<class T> requires (sizeof(T)>1) struct B : A<T> { using A<T>::A; ${accepting} };`,
    'A<char> a(1); B z(a);', 'constraints not satisfied [with T = char]');
  check('copy-wrapped-pack', `template<class... T> struct A { A(T...); };
    template<class... T> struct B : A<int,T...> { using A<int,T...>::A; ${accepting} };`,
    'A<int,double> a(1,2.); B z(a);', 'B<double>');
  check('copy-mode20', copyBase, copyCall, noGuide, null, 'c++20');
  check('copy-variable', copyBase, 'A<int> a(1); B v(a); B z(a);', 'B<int>');
  check('copy-source-negative', ctor +
    'template<class T,class U> struct B : A<T> { using A<T>::A; B(T,U); };',
    'B z(1);', "implicit deduction guide declared as 'template <class T> A(A<T>) -> A<T>'");

  // Specialization selection during construction must not hide the primary
  // template's guides. Keep the rejection after successful deduction too.
  const pointerBase = 'template<class T> struct B : A<T*> { using A<T*>::A; };\n';
  const partial = param => ctor + `template<class T> struct A<T*> { A(${param}); };\n` + pointerBase;
  check('primary-partial', partial('void*'), ptr + 'B z(p);', 'B<int>');
  check('primary-both', partial('T*'), ptr + 'B z(p);', 'B<int>');
  check('primary-constraint', ctor +
    'template<class T> requires (sizeof(T)>1) struct A<T*> { A(T*); };\n' + pointerBase,
    'char* p; B z(p);', 'B<char>');
  check('primary-conflict', partial('int'), ptr + 'B z(p);',
    "no matching constructor for initialization of 'B<int>'");
  check('primary-extension', partial('T'), 'B z(1);', 'B<int>');
  check('primary-wrap', partial('void*') + leaf, ptr + 'C z(p);', 'C<int>');

  // An explicit guide is excluded in copy-list-initialization. An error
  // only at the subsequent constructor call would miss the deduction bug.
  const selectedExplicit = 'selected an explicit constructor for copy-list-initialization';
  const conditional = expr => `template<class T> struct A { explicit(${expr}) A(T); };\n`;
  const sized = conditional('sizeof(T)==1');
  const large = conditional('sizeof(T)>1');
  const isPointer = conditional('same<T,int*>') + pointerBase;
  check('explicit-false', large + derived, "B z={'a'};", 'B<char>');
  check('explicit-true', large + derived, 'B z={1};', selectedExplicit);
  check('explicit-pointer', isPointer, ptr + 'B z={p};', selectedExplicit);
  check('const-pointer-element', isPointer, ptr + 'B z(p);', 'B<int>');
  check('explicit-reverse', large +
    'template<class X,class T=int> struct B:A<X> {using A<X>::A;};',
    "B z={'a'};", 'B<char,int>');
  check('pointer-false', sized + pointerBase, 'char*p; B z={p};', 'B<char>');
  check('pointer-true', large + pointerBase, 'char*p; B z={p};', selectedExplicit);
  const swapped = `template<class T,class U> struct A { explicit(sizeof(T)==1) A(T,U); };
template<class T,class U> struct B : A<U,T> { using A<U,T>::A; };`;
  check('swapped-false', swapped, "B z={1,'a'};", 'B<char,int>');
  check('swapped-true', swapped, "B z={'a',1};", selectedExplicit);
  check('deep-false', sized + pointerBase + leaf, 'char*p; C z={p};', 'C<char>');
  const templated = 'template<class T> struct A { template<class U> explicit(sizeof(U)==1) A(T,U); };\n' + derived;
  check('ctor-false', templated, "B z={'a',1};", 'B<char>');
  check('ctor-true', templated, "B z={1,'a'};", selectedExplicit);
  check('ctor-direct', templated, "B z(1,'a');", 'B<int>');
};
