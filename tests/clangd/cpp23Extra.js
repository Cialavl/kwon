'use strict';
// Targeted probes for C++23 features already supported upstream but previously
// not covered by the local feature matrix.
const {spawnSync}=require('node:child_process');
const fs=require('node:fs');
const path=require('node:path');
const {base,dev}=require('./dev');
const failedProcess=require('./frontendProcess');
const clang=process.env.KWON_CLANGXX || path.join(dev,'native/clangd/bin/clang.exe');
const dir=fs.mkdtempSync(path.join(base,'cpp23-extra-'));
let failed=0;
function syntax(name,source){
  const file=path.join(dir,name+'.cpp');
  fs.writeFileSync(file,source);
  const r=spawnSync(clang,['-std=c++23','-fsyntax-only',file],{encoding:'utf8'});
  const out=(r.stdout||'')+(r.stderr||'');
  if(r.status!==0 || failedProcess(r) || /\berror: /.test(out)){
    console.error('FAIL',name,r.status,out.slice(0,1200));++failed;
  } else console.log('PASS',name);
}
function run(name,source){
  const file=path.join(dir,name+'.cpp'),exe=path.join(dir,name+'.exe');
  fs.writeFileSync(file,source);
  let r=spawnSync(clang,['-std=c++23',file,'-o',exe],{encoding:'utf8'});
  if(r.status!==0 || failedProcess(r)){console.error('FAIL build',name,r.status,((r.stdout||'')+(r.stderr||'')).slice(0,1500));++failed;return;}
  r=spawnSync(exe,[],{encoding:'utf8'});
  if(r.status!==0){console.error('FAIL run',name,r.status,(r.stderr||'').slice(0,800));++failed;}
  else console.log('PASS',name);
}
syntax('p2589-static-subscript',`struct S { static constexpr int operator[](int i) { return i + 1; } };
constexpr S s{};
static_assert(s[1] == 2);`);
syntax('p0847-deducing-this',`struct S { template<class Self> constexpr int f(this Self&&) { return 42; } };
static_assert(S{}.f() == 42);`);
syntax('p2128-multidimensional-subscript',`struct M { constexpr int operator[](int, int) const { return 3; } };
static_assert(M{}[1, 2] == 3);`);
syntax('p2280-unknown-reference-constexpr',`using size_t = decltype(sizeof(42));
template <typename T, size_t N> constexpr size_t array_size(T (&)[N]) { return N; }
void check(int const (&param)[3]) {
  int local[] = {1, 2, 3};
  constexpr auto s0 = array_size(local);
  constexpr auto s1 = array_size(param);
  static_assert(s0 == 3 && s1 == 3);
}
constexpr int identity(int const &x) { return x; }
static_assert(identity(2) == 2);`);
syntax('p2071-named-ucn',`int \\N{GREEK SMALL LETTER ALPHA} = 1;
const char* s = "\\N{GRINNING FACE}";
static_assert(sizeof(s) > 0);`);
syntax('p1169-static-call-operator',`struct F { static constexpr int operator()(int x) { return x; } };
static_assert(F{}(1) == 1);`);
syntax('p2647-static-constexpr-local',`constexpr char f() { static constexpr char x = 'a'; return x; }
static_assert(f() == 'a');`);
syntax('p2266-simpler-implicit-move',`struct M { M() = default; M(M&&) = default; M(const M&) = delete; };
M f(M&& x) { return x; }
M g() { M x; return x; }`);
syntax('p2448-relaxed-constexpr',`constexpr int f(int& x) {
  static int y = 0;
  return x + y;
}`,);
syntax('p0330-size-t-literal-suffix',`static_assert(__is_same(decltype(1uz), decltype(sizeof(int))));
static_assert(__is_same(decltype(1UZ), decltype(sizeof(int))));
static_assert(1z == 1);`);
syntax('p2590-start-lifetime-as',`#include <memory>
struct S { int x; };
static_assert(__is_trivially_copyable(S));
S* start(void* p) { return std::start_lifetime_as<S>(p); }`);
run('p2718-range-for-lifetime',`struct Arr {
  int a[2]{1, 2};
  ~Arr() { a[0] = 999; a[1] = 999; }
  const int* begin() const { return a; }
  const int* end() const { return a + 2; }
};
int main() {
  int s = 0;
  for (int x : Arr{}) s += x;
  return s == 3 ? 0 : 1;
}`);
if(failed) process.exit(1);
console.log('PASS C++23 extra feature probes (12)');
