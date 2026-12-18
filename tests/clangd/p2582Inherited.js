'use strict';

// These examples have no library dependencies. Each source is a separate TU.
// Check the direct base B and its derived class C against the same constructor.
const same = `template<class,class> inline constexpr bool same = false;
template<class T> inline constexpr bool same<T,T> = true;
`;
const middle = ctor => `template<class T> struct A { ${ctor} };
template<class T> struct B : A<T> { using A<T>::A; };
`;
const leaf = 'template<class T> struct C : B<T> { using B<T>::B; };\n';
const ordinary = middle('template<class U> A(T,U);');
const requiresFailure = 'constraints not satisfied';
const noGuide = 'no viable constructor or deduction guide';

module.exports = function inheritedProbes(run, runAst) {
  function test(id, body, error, ast, standard) {
    const name = 'p2582-forwarded-' + id;
    if (ast) runAst(name, same + body, ast);
    else run(name, same + body, !error, error, null, standard);
  }
  function pair(id, ctor, args, error, prefix = '') {
    for (const type of ['B','C']) {
      const call = `${type} x(${args});`;
      const check = error ? '' : `static_assert(same<decltype(x),${type}<int>>);`;
      test(type + '-' + id, prefix + middle(ctor) + (type === 'C' ? leaf : '') + call + check, error);
    }
  }

  pair('ordinary', 'template<class U> A(T,U);', '1,2.');
  for (const [key, ctor] of [
    ['head', 'template<class U> requires (sizeof(U)>sizeof(T)) A(T,U);'],
    ['tail', 'template<class U> A(T,U) requires (sizeof(U)>sizeof(T));']
  ]) {
    pair(key, ctor, '1,2.');
    pair('bad-' + key, ctor, "1,'x'", requiresFailure);
  }
  pair('default', 'template<class U=T, class V=U*> requires same<V,T*> A(T);', '1');
  pair('dependent-default', 'template<class U=T> A(T) requires same<U,T>;', '1');
  const arrayCtor = 'template<int N> A(T,const char (&)[N]) requires (N>2);';
  pair('nontype', arrayCtor, '1,"abc"');
  pair('bad-nontype', arrayCtor, '1,""', requiresFailure);
  pair('template', 'template<template<class>class U> A(T,U<T>);', '1,W<int>{}',
    null, 'template<class> struct W {};\n');
  pair('pack', 'template<class... U> A(T,U...);', "1,2.,'x'");
  pair('empty', 'template<class... U> A(T,U...);', '1');
  const packCtor = 'template<class... U> requires (sizeof...(U)>1) A(T,U...);';
  pair('pack-head', packCtor, "1,2.,'x'");
  pair('bad-pack', packCtor, '1,2.', requiresFailure);
  const concept = 'template<class X> concept Big=sizeof(X)>1;\n';
  pair('concept', 'template<Big U> A(T,U);', '1,2.', null, concept);
  pair('bad-concept', 'template<Big U> A(T,U);', "1,'x'", requiresFailure, concept);
  pair('dependent', 'template<T N> A(T,Number<T,N>);', '1,Number<int,3>{}',
    null, 'template<class T,T> struct Number{};\n');
  pair('multi', 'template<class U,class V> A(T,U,V) requires same<U,V*>;',
    '1,p,2.', null, 'double* p;\n');

  const deep = ordinary + leaf + 'template<class T> struct D : C<T> { using C<T>::C; };\n';
  test('deep', deep + 'D x(1,2.); static_assert(same<decltype(x),D<int>>);',
    null, ['used <deduction guide for D> \'auto (int, double) -> D<int>\'']);
  test('real-deep', deep + 'D<int> x(1,2.); static_assert(same<decltype(x),D<int>>);');
  test('child-params', ordinary + `
template<class X,class Y=int> struct C : B<X*> { using B<X*>::B; };
char*p; C x(p,1.); static_assert(same<decltype(x),C<char,int>>);`);
  const shifted = `template<class T,class U> struct A {
  template<class V> A(T,U,V) requires same<V,T>;
};
template<class X,class Y> struct B : A<Y,X> { using A<Y,X>::A; };
template<class X> struct C : B<X,int> { using B<X,int>::B; };
`;
  test('direct-shift', shifted + "B x(1,'c',2); static_assert(same<decltype(x),B<char,int>>);");
  test('shift', shifted + "C x(1,'c',2); static_assert(same<decltype(x),C<char>>);",
    null, ['auto (int, char, int) -> C<char>']);
  test('bad-shift', shifted + "C x(1,'c',2.0);", requiresFailure);
  test('no-using', ordinary + 'template<class T> struct C : B<T> {}; C x(1,2.);', noGuide);
  test('cxx20', ordinary + leaf + 'C x(1,2.);', noGuide, null, 'c++20');
  test('explicit', middle('template<class U> explicit A(T,U);') + leaf + 'C x={1,2.};',
    'selected an explicit constructor for copy-list-initialization');
  test('overload', ordinary + leaf + 'C x(1,2.); C y(x); static_assert(same<decltype(y),C<int>>);');
  const both = middle('template<class U> requires (sizeof(U)>1) A(T,U) requires (sizeof(T)>1);') + leaf;
  test('multiple-constraints', both + 'C x(1,2.); static_assert(same<decltype(x),C<int>>);');
  test('bad-multiple-constraints', both + "C x('a',2.);", requiresFailure);
  test('class-constraints', `template<class T> requires (sizeof(T)>1) struct A {
  template<class U> requires same<T,U> A(T,U);
};
template<class T> struct B : A<T> { using A<T>::A; };
` + leaf + "C x('a','b');", requiresFailure);

  const pack = ctor => `template<class... Ts> struct A { ${ctor} };
template<class... Ts> struct B : A<Ts...> { using A<Ts...>::A; };
`;
  const packLeaf = 'template<class... Ts> struct C : B<Ts...> { using B<Ts...>::B; };\n';
  test('base-pack', pack('A(Ts...);') + packLeaf +
    'C x(1,2.); static_assert(same<decltype(x),C<int,double>>);');
  test('class-pack-ctor', pack('template<class U> A(U,Ts...);') + packLeaf +
    "C x('a',1,2.); static_assert(same<decltype(x),C<int,double>>);",
    null, ['auto (char, int, double) -> C<int, double>']);
  test('two-packs', pack('A(Ts...);') + `
template<class U,class... Ts> struct C : B<U,Ts...> { using B<U,Ts...>::B; };
C x(1,2.,'c'); static_assert(same<decltype(x),C<int,double,char>>);`);
  test('mixed-pack', `template<class T,class... Ts> struct A { A(T,Ts...); };
template<class T,class... Ts> struct B : A<T,Ts...> { using A<T,Ts...>::A; };
template<class T,class... Ts> struct C : B<T,Ts...> { using B<T,Ts...>::B; };
C x(1,2.,'c'); static_assert(same<decltype(x),C<int,double,char>>);
C y(1); static_assert(same<decltype(y),C<int>>);`);
  test('non-type-pack', `template<int I> struct Number {};
template<int... I> struct A { A(Number<I>...); };
template<int... I> struct B : A<I...> { using A<I...>::A; };
template<int... I> struct C : B<I...> { using B<I...>::B; };
C x(Number<1>{},Number<3>{}); static_assert(same<decltype(x),C<1,3>>);`);
  test('template-pack', `template<class> struct W {}; template<class> struct V {};
template<template<class>class... X> struct A { A(X<int>...); };
template<template<class>class... X> struct B : A<X...> { using A<X...>::A; };
template<template<class>class... X> struct C : B<X...> { using B<X...>::B; };
C x(W<int>{},V<int>{}); static_assert(same<decltype(x),C<W,V>>);`);

  const initial = middle('A(T);');
  const first = initial + 'B x(1); static_assert(same<decltype(x),B<int>>);\n';
  const guide = 'template<class U> A(U*) -> A<const U*>;\n';
  const later = 'int*p; B y(p); static_assert(same<decltype(y),B<const int*>>);\n';
  test('early-template', initial + guide + later);
  test('late-template', first + guide + later, null,
    ['auto (int) -> B<int>', /auto \(int \*\) -> B<(?:const int|int const) \*>/]);
  test('repeat-template', first + guide + later + 'B z(p); static_assert(same<decltype(z),B<const int*>>);');
  test('no-redeclaration', first + 'int*p; B y(p); static_assert(same<decltype(y),B<int*>>);');
  test('late-constraint', first + 'template<class U> requires (sizeof(U)>2) A(U*) -> A<const U*>;\n'
    + later + 'char*q; B z(q); static_assert(same<decltype(z),B<char*>>);');
};
