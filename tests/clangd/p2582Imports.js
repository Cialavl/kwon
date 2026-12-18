'use strict';

const fs = require('node:fs');
const path = require('node:path');

// Materialize a guide before writing the AST. After reading it back, deduce
// another specialization and make sure substitution still rejects a mismatch.
module.exports = function checkImports(dir, run) {
  let passed = 0, failed = 0, skipped = 0;
  function write(name, source) {
    const file = path.join(dir, name);
    fs.writeFileSync(file, source + '\n');
    return file;
  }
  function check(name, args, error) {
    const r = run(['-cc1', '-std=c++23', '-Werror=odr', ...args]);
    const errors = r.stderr.match(/\berror: .*/g) || [];
    const ok = error ? r.status === 1 && errors.length === 1 && errors[0].includes(error)
                     : r.status === 0 && !errors.length;
    if (!ok) {
      ++failed;
      console.error('FAIL', name, r.status, r.stderr.slice(0, 1600));
      process.exitCode = 1;
    } else {
      ++passed;
    }
    return ok;
  }
  function header(name, source) {
    const pch = path.join(dir, name + '.pch');
    return check(name + ' header', ['-emit-pch', '-x', 'c++-header',
      write(name + '.hpp', source), '-o', pch]) ? pch : null;
  }
  function roundTrip(name, source, positive, expected, negative) {
    const pch = header(name, source);
    const pcm = path.join(dir, name + '.pcm');
    const unit = write(name + '.cppm', 'export module M;\nexport {\n' + source + '\n}');
    const built = check(name + ' interface', ['-emit-module-interface', unit, '-o', pcm]);
    const assertion = 'static_assert(__is_same(decltype(second), ' + expected + '));';
    for (const [kind, flags, prelude] of [
      ['read', pch && ['-include-pch', pch], ''],
      ['merge', pch && ['-ast-merge', pch], ''],
      ['module', built && ['-fmodule-file=M=' + pcm], 'import M;\n'],
    ]) {
      if (!flags) {
        skipped += 2;
        continue;
      }
      const id = name + '-' + kind;
      check(id, [...flags, '-ast-dump', write(id + '.cpp', prelude + positive + assertion)]);
      check(id + ' rejection', [...flags, '-fsyntax-only',
        write(id + '-bad.cpp', prelude + negative)], 'no viable constructor or deduction guide');
    }
  }

  const base = 'template<class T,int N> struct A { A(void*); };\n';
  const guide = 'template<class U> A(U*) -> A<U,sizeof(U)>;\n';
  const derived = 'template<class T> struct B : A<T,4> { using A<T,4>::A; };\n';
  for (const [name, more, type, result] of [
    ['simple', '', 'B', 'B<long>'],
    ['leaf', 'template<class U> struct C : B<U> { using B<U>::B; };', 'C', 'C<long>'],
    ['alias', 'template<class T> using L = B<T>;', 'L', 'B<long>'],
  ]) {
    roundTrip(name, base + guide + derived + more + '\nint *p; ' + type + ' first(p);',
      'long *q; ' + type + ' second(q);', result, 'char *r; ' + type + ' failed(r);');
  }
  roundTrip('member', `template<class T> struct A { A(void*); };
template<class U> A(U*) -> A<typename U::tag>;
template<class T> struct B : A<T*> { using A<T*>::A; };
struct P { using tag=int*; }; P *p; B first(p);`,
    'struct Q { using tag=double*; }; Q *q; B second(q);', 'B<double>',
    'struct R { using tag=int; }; R *r; B failed(r);');
  roundTrip('many', 'template<class T,int N> struct A { A(void*); A(void*,int); };\n' +
    guide + derived + 'int *p; B first(p); template<class U> A(U*,int) -> A<U,sizeof(U)>; B earlier(p,2);',
    'long *q; B second(q,3);', 'B<long>', 'char *r; B failed(r,2);');
  roundTrip('separate', base + guide + `template<class T> struct B : A<T,4>, A<T,1> {
  using A<T,4>::A; using A<T,1>::A; template<class U> B(U*);
};
int *p; B first(p);`,
    'char *q; B second(q);', 'B<char>', 'double *r; B failed(r);');
  roundTrip('independent', base + 'template<class U> A(U*) -> A<U,4>;\n' + derived +
    'int *p; B first(p);', 'long *q; B second(q);', 'B<long>', 'int r; B failed(r);');

  // Overloads must not trigger ODR diagnostics. Actual conflicts must still fail.
  const pair = 'template<class T,int N> struct A { A(void*); }; template<class T> A(T*) -> A<T,4>;';
  for (const [name, source, use, error] of [
    ['functions', 'template<class T> int f(T); template<class T,class U> double f(T,U);',
      'static_assert(__is_same(decltype(f(1,2)), double));'],
    ['kind', 'template<class T> int f(T); template<int I> double f(double);',
      'static_assert(__is_same(decltype(f<1>(1.)), double));'],
    ['pack', 'template<class T> int f(T); template<class... U> double f(U...);',
      'static_assert(__is_same(decltype(f(1,2)), double));'],
    ['two-guides', pair + 'template<class T,class V> A(T*,V) -> A<T,3>;',
      'long *q; A second(q); static_assert(__is_same(decltype(second), A<long,4>));'],
    ['classes', 'template<class T> struct A { T a; };', 'template<class T,int U> struct A {};',
      'too many template parameters in template redeclaration'],
    ['source-error', 'template<class T> struct X { T m; }; X<int> i;', 'struct X { int b; };',
      "redefinition of 'X' as different kind of symbol"],
  ]) {
    const pch = header(name, source);
    if (pch) check(name, ['-ast-merge', pch, '-fsyntax-only', write(name + '.cpp', use)], error);
    else ++skipped;
  }
  console.log('Dependent guide imports (including builds)', {passed, failed, skipped});
};
