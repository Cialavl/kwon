'use strict';

// Each TU supplies a real call. Check the variable type as well as the
// assertion so that an unresolved or unprintable deduction cannot pass.
module.exports = function dependentGuides(run, runAst) {
  const same = `template<class,class> inline constexpr bool same = false;
template<class T> inline constexpr bool same<T,T> = true;
`;
  function test(id, declarations, call, expected, error, mode) {
    const name = 'p2582-dependent-' + id;
    const source = same + declarations + '\n' + call + '\n';
    if (!expected) {
      // A valid earlier call in the same file must not also be rejected.
      run(name, source, false, error || 'no viable constructor or deduction guide',
          undefined, mode, 1);
      return;
    }
    const check = `static_assert(same<decltype(z), ${expected}>);\n`;
    runAst(name, source + check, [/VarDecl [^\n]* referenced z '[BCD]</]);
  }

  const size = 'template<class T,int N> struct A { A(void*); };\n';
  const guide = 'template<class U> A(U*) -> A<U,sizeof(U)>;\n';
  const bound = 'template<class T> struct B : A<T,4> { using A<T,4>::A; };\n';
  const dependent = 'template<class T> struct B : A<T,sizeof(T)> { using A<T,sizeof(T)>::A; };\n';
  const leaf = 'template<class X> struct C : B<X> { using B<X>::B; };\n';
  const width = size + guide + bound;
  const intCall = 'int *p; B z(p);';
  const charCall = 'char *p; B z(p);';
  test('width-match', width, intCall, 'B<int>');
  test('width-miss', width, charCall);
  test('width-chain', width + leaf, 'int *p; C z(p);', 'C<int>');
  test('width-deep-miss', width + leaf, 'char *p; C z(p);');
  test('width-repeat', width, 'int *p; B a(p); char *q; B z(q);');
  test('width-alias', width + 'template<class T> using L=B<T>;', 'int *p; L z(p);', 'B<int>');
  test('width-active', size + guide + dependent, charCall, 'B<char>');
  const fixedGuide = 'template<class U> A(U*) -> A<U,4>;\n';
  test('width-fixed', size + fixedGuide + dependent, intCall, 'B<int>');
  test('width-fixed-miss', size + fixedGuide + dependent, charCall);
  const plus = size + 'template<class U> A(U*) -> A<U,1+sizeof(U)>;\n';
  test('width-plus', plus + dependent.replaceAll('sizeof(T)', 'sizeof(T)+1'), intCall, 'B<int>');
  test('width-plus-miss', plus + dependent, intCall);
  const first = `template<int N,class T> struct A { A(void*); };
template<class U> A(U*) -> A<sizeof(U),U>;
template<class V> struct B : A<4,V> { using A<4,V>::A; };`;
  test('width-first', first, intCall, 'B<int>');
  test('width-first-miss', first, charCall);
  test('width-default', size + guide + bound.replace('class T', 'class T,class V=T*'),
    intCall, 'B<int,int*>');
  const constrained = n => size +
    `template<class U> requires (sizeof(U)>${n}) A(U*) -> A<U,sizeof(U)>;\n` + bound;
  test('width-concept', constrained(2), intCall, 'B<int>');
  test('width-concept-negative', constrained(4), intCall, null, 'constraints not satisfied');
  test('width-mode20', width, intCall, null, null, 'c++20');

  // A failed specialization must leave the ordinary constructor viable.
  const typed = size.replace('A(void*)', 'A(T*)');
  const cv = guide.replace('A<U,', 'A<const U,');
  const fallback = typed + cv + bound;
  test('fallback-match', fallback, intCall, 'B<const int>');
  test('fallback-miss', fallback, charCall, 'B<char>');
  test('fallback-both', fallback,
    'char *c; B w(c); static_assert(same<decltype(w),B<char>>);' + intCall, 'B<const int>');
  test('fallback-late', typed + bound + 'char *c; B w(c);\n' + cv, intCall, 'B<const int>');
  test('fallback-chain', fallback + leaf, 'int *p; C z(p);', 'C<const int>');
  test('fallback-chain-miss', fallback + leaf, 'char *p; C z(p);', 'C<char>');

  const defs = 'struct Good { using tag=int; }; struct Bad { using tag=char; }; struct Missing {};\n';
  const member = 'template<class T,class V> struct A { A(void*); };\n' +
    'template<class U> A(U*) -> A<U,typename U::tag>;\n';
  const fixed = 'template<class T> struct B : A<T,int> { using A<T,int>::A; };\n';
  const tag = fixed.replaceAll('T,int', 'T,typename T::tag');
  test('member-Good', defs + member + fixed, 'Good *p; B z(p);', 'B<Good>');
  test('member-Bad', defs + member + fixed, 'Bad *p; B z(p);');
  test('member-Missing', defs + member + fixed, 'Missing *p; B z(p);', null, "no type named 'tag'");
  const dep = defs + member.replace('typename U::tag', 'int') + tag;
  test('member-dep', dep, 'Good *p; B z(p);', 'B<Good>');
  test('member-dep-miss', dep, 'Bad *p; B z(p);');
  test('member-dependent-equal', defs + member + tag, 'Good *p; B z(p);', 'B<Good>');
  const indirect = `template<class T> struct A { A(void*); };
template<class U> A(U*) -> A<typename U::tag>;
template<class T> struct B : A<T*> { using A<T*>::A; };
`;
  const withPtr = 'struct P { using tag=int*; };\n' + indirect;
  test('indirect-type', withPtr, 'P *p; B z(p);', 'B<int>');
  test('indirect-negative', defs + indirect, 'Good *p; B z(p);');
  test('indirect-chain', withPtr + leaf, 'P *p; C z(p);', 'C<int>');
  test('indirect-bad', defs + indirect, 'Missing *p; B z(p);', null, "no type named 'tag'");
  test('indirect-nested', 'template<class T> struct W {}; struct P { using tag=W<long>; };\n' +
    indirect.replaceAll('A<T*>', 'A<W<T>>'), 'P *p; B z(p);', 'B<long>');
  test('indirect-deduced', defs + indirect.replaceAll('A<T*>', 'A<T>'),
    'Good *p; B z(p);', 'B<int>');
  const pair = `template<class T,class V> struct A { A(void*,void*); };
template<class X,class Y> A(X*,Y*) -> A<X,Y>;
template<class T> struct B : A<T,T> { using A<T,T>::A; };`;
  test('same-pair', pair, 'int *p; B z(p,p);', 'B<int>');
  test('same-pair-negative', pair, 'int *p; char *q; B z(p,q);');
  const defaultN = size.replace('int N', 'int N=sizeof(T)') + fixedGuide +
    'template<class T> struct B : A<T> { using A<T>::A; };';
  test('default-n', defaultN, intCall, 'B<int>');
  test('default-n-miss', defaultN, charCall);
  const extra = size.replace('A(void*)', 'A(void*,void*)') +
    'template<class T,class U> A(T*,U*) -> A<U,sizeof(T)>;\n' + bound;
  test('extra-guide', extra, 'char *c; int *p; B z(p,c);', 'B<char>');
  test('extra-guide-miss', extra, 'char *c; int *p; B z(c,p);');

  // Deduction of X from P<X,X> against P<T,int> conflicts. The original
  // guide's X default must remain available even if the class has its own.
  const conflict = (t, x, base = 'T,int') => `
template<class A,class B> struct P { P(double); };
template<class X=${x}> P(double) -> P<X,X>;
template<class T${t ? '=' + t : ''}> struct D : P<${base}> { using P<${base}>::P; };`;
  const call = 'D z(1.);';
  test('mismatch-a', conflict('int','char'), call, 'D<int>');
  test('mismatch-b', conflict('char','int'), call, 'D<int>');
  test('mismatch-c', conflict('char','short'), call, 'D<char>');
  test('mismatch-d', conflict('int','int'), call, 'D<int>');
  test('miss-fallback', conflict(null,'int'), call, 'D<int>');
  test('miss-fallback-neg', conflict(null,'char'), call);
  test('match-fallback', conflict('char','int','T,T'), call, 'D<char>');
  const nonType = n => `template<int X,int Y> struct P { P(double); };
template<int U=${n}> P(double) -> P<U,U>;
template<int T> struct D : P<T,4> { using P<T,4>::P; };`;
  test('mixed-nt', nonType(4), call, 'D<4>');
  test('mixed-nt-neg', nonType(6), call);
  test('mixed-extra', `template<class X,class Y> struct P { P(double,int); };
template<class X=int, class U> P(double,U) -> P<X,X>;
template<class V> struct D : P<V,int> { using P<V,int>::P; };`,
    'D z(1.,1);', 'D<int>');
};
