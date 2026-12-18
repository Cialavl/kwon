'use strict';
// Unresolved dependent names must not suppress the normal AST or bind a
// discarded preprocessor branch. No STL snapshot is needed here.
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {adapter,base,exe}=require('./dev');
const {Clangd,key}=require(path.join(adapter,'clangd'));
const code=[
    '#define CHECK(...)',
    'template<class Element> int probe(Element) {',
    '  CHECK(sizeof(Element));',
    '  return 0;',
    '}',
    'template<class T, bool Choose> struct Box;',
    'template<class T> struct Box<T,true> { void prepare(int); };',
    'template<class T> struct Box<T,false> { void prepare(int); };',
    'template<class T, bool Flag> void f(Box<T,Flag> &box) { box.prepare(42); }',
    'struct Tree { Tree() = default; };',
    'template<class T> void inactive(T x){',
    '#if 0',
    '  x.prepare(42);',
    '#endif',
    '}',
    'struct Live { int prepare(int); };',
    'int run(Live l) { return l.prepare(0); }',
    'struct B {}; template<class T> void negative(B b){ b.prepare(42); }',
    'template<class Unrelated> void other(){ CHECK(sizeof(Element)); }',
    'template<class T> void onlyTrue(Box<T,true>& x){ x.prepare(1); }',
    'template<class T> void onlyFalse(Box<T,false>& x){ x.prepare(1); }',
    '#define ENABLED 1',
    '#if 1',
    '#elif ENABLED',
    'int off = ENABLED;',
    '#endif',
    'struct Separate { Separate(); };',
    'Separate::Separate() {}',
    'template<class T, int N> struct Mix;',
    'template<class T> struct Mix<T,1> { void handle(int); };',
    'template<class T> struct Mix<T,2> { void handle(int, int); };',
    'template<class T, int N> void one(Mix<T,N>& x){ x.handle(1); }',
    'template<class T, int N> void two(Mix<T,N>& x){ x.handle(1, 2); }',
    'template<class T, int N, class... A> void pack(Mix<T,N>& x, A... a){ x.handle(a...); }',
    'namespace std {',
    'template<class T> struct strip { using type = T; };',
    'template<class T> T&& forward(typename strip<T>::type&);',
    'template<class T> T&& forward(typename strip<T>::type&&);',
    'template<class T> T&& move(T&&);',
    'template<class I, class O> O* move(I,I,O*);',
    '}',
    'template<class T> void relay(T&& x) {',
    '  std::move(x);',
    '  std::forward<T>(x);',
    '  std::move(x,x,&x);',
    '}',
    'template<class T> void take(T&&);',
    'template<class T> void take(T&&, int = 0);',
    'template<class T> void take(T&&, int, int);',
    'template<class T> void pass(T&& x) { take(x); }',
    'template<class... T> void many(T... x) { take(x...); }',
    'void rvalue() { std::forward<int>(42); }',
    'template<class T> void convert(T x) { std::forward<long>(x); }',
    'template<class T> void indirect(T x) { take(std::forward<T>(x)); }',
    'namespace std { template<class...> class tuple; template<class F,class P> void apply(F,P&&); }',
    'template<class... T> void relay_pack(std::tuple<T...>& args) {',
    '  std::apply([](auto&&... xs){ (std::forward<T>(xs), ...); }, args);',
    '}',
    'template<class... T, class... U> void other_pack(std::tuple<U...>& args) {',
    '  std::apply([](auto&&... xs){ (std::forward<T>(xs), ...); }, args);',
    '}',
    'template<class T> void by_alias(T t) { auto&& v = *t; using A = decltype(v); std::forward<A>(v); }',
    'template<class A, class B> struct Cell { A value; B other; A& read(); A&& take(); A copy(); };',
    'template<class T> struct Holder { Cell<T,int> inner; };',
    'template<class T> void members(Cell<int,T>&& c, Holder<T>& h) {',
    '  std::forward<T>(c.other);',
    '  std::forward<T>(c.value);',
    '  std::forward<T>(h.inner.value);',
    '  std::forward<T>(h.inner.read());',
    '  std::forward<T>(h.inner.take());',
    '  std::forward<T>(h.inner.copy());',
    '  std::forward<long>(h.inner.read());',
    '  std::forward<T>(static_cast<Holder<T>&&>(h).inner.value);',
    '}',
    'template<class T> struct Mixed { T& read(); T read(int = 1) const; };',
    'template<class T> void ambiguous(Mixed<T>& x) { std::forward<T>(x.read()); }',
    'template<class T, class U> struct Reordered;',
    'template<class A, class B> struct Reordered<B*,A> { A value; };',
    'template<class T, class U> void reordered(Reordered<T,U>& x) { std::forward<T>(x.value); }',
    'template<int I, class T> void select(T&);',
    'template<class Key, class T> void select(T&);',
    'template<int I, class T> void indexed(T& x) { select<I>(x); }',
    'template<class T> void typed(T& x) { select<T>(x); }',
    'template<class T> void fixed(T& x) { select<0>(x); }',
    'template<int... I, class T> void indices(T& x) { select<I...>(x); }',
    'template<class T, int I> void through(T& x) { select<I + 1>(x); }',
    'namespace std {',
    'template<class...> struct tuple {};',
    'template<class...> struct variant {};',
    'template<int I, class... T> void get(tuple<T...>&);',
    'template<int I, class... T> void get(variant<T...>&);',
    'template<int I, class... T> void get(const variant<T...>&);',
    'template<int I, class... T> void get(variant<T...>&&);',
    'template<int I, class... T> void get(const variant<T...>&&);',
    '}',
    'template<class T> void tag(std::variant<T>& v) { std::get<0>(v); }',
    'template<class T> void tag(const std::variant<T>& v) { std::get<0>(v); }',
    'template<class T> void consume(std::variant<T>& v) { std::get<0>(std::move(v)); }',
    'template<class T> void consume(const std::variant<T>& v) { std::get<0>(std::move(v)); }',
    'template<class T> void generic(T& v) { std::get<0>(v); }',
    'namespace std {',
    'template<int I, class... T> void get_if(variant<T...>*);',
    'template<int I, class... T> void get_if(const variant<T...>*);',
    '}',
    'template<int I, class... T> void at(std::variant<T...>* v){std::get_if<I>(v);}',
    'template<int I, class... T> void at(const std::variant<T...>* v){std::get_if<I>(v);}',
    'template<class T> struct Access {',
    '  int& elem(int);',
    '  const int& elem(int) const;',
    '  int& read();',
    '  const int& read() const;',
    '  int mixed(int);',
    '  int mixed(float) const;',
    '};',
    'template<class T> void refs(Access<T>& a, const Access<T>& b) {',
    '  a.elem(1);',
    '  b.elem(1);',
    '  a.read();',
    '  b.read();',
    '  a.mixed(1);',
    '}',
    'template<class T> struct Wrap {',
    '  Access<T>& state();',
    '  const Access<T>& state() const;',
    '  int update() { return state().elem(0); }',
    '  int view() const { return state().elem(0); }',
    '};',
    ''
];
const checks=[[3,'Element',[2]],[9,'prepare',[7,8]],[10,'Tree',[10]],[13,'prepare',[]],
    [17,'prepare',[16]],[18,'prepare',[]],[19,'Element',[]],
    [20,'prepare',[7]],[21,'prepare',[8]],[24,'ENABLED',[22]],
    [25,'ENABLED',[]],[27,'Separate',[28]],[28,'Separate',[27]],
    [32,'handle',[30]],[33,'handle',[31]],[34,'handle',[30,31]],
    [43,'move',[39]],[44,'forward',[37]],[45,'move',[40]],
    [50,'take',[47,48]],[51,'take',[47,48,49]],[52,'forward',[38]],
    [53,'forward',[37,38]],[54,'forward',[37]],[54,'take',[47,48]],
    [57,'forward',[37]],[60,'forward',[37,38]],[62,'forward',[37]],
    [66,'forward',[37]],[67,'forward',[37,38]],[68,'forward',[37]],
    [69,'forward',[37]],[70,'forward',[37,38]],[71,'forward',[37,38]],
    [72,'forward',[37,38]],[73,'forward',[37,38]],[76,'forward',[37,38]],
    [79,'forward',[37,38]],[82,'select',[80]],[83,'select',[81]],
    [84,'select',[80]],[85,'select',[80,81]],[86,'select',[80]],
    [96,'get',[91]],[97,'get',[92]],[98,'get',[93]],[99,'get',[94]],
    [100,'get',[90,91,92,93,94]],
    [105,'get_if',[102]],[106,'get_if',[103]],
    [116,'elem',[108]],[117,'elem',[109]],[118,'read',[110]],[119,'read',[111]],
    [120,'mixed',[112,113]],[125,'elem',[108]],[126,'elem',[109]]];
const root=fs.mkdtempSync(path.join(base,'dev-dependent-')),file=path.join(root,'probe.cpp');
const text=code.join('\n');
fs.writeFileSync(file,text);
const commands=[{file,directory:root,arguments:['clang++','-std=c++23','-c',file]}];
const log=fs.createWriteStream(path.join(root,'clangd.log'));
const client=new Clangd(exe,{root,directory:root,commands},chunk=>log.write(chunk));
async function run(){
    console.log(root);
    const results=[];
    try{
        await client.ready;
        client.update(file,1,text,false);
        await client.request('sync',null);
        for(const [l,w,want] of checks){
            const col=code[l-1].lastIndexOf(w);
            const hits=await client.query('definition',file,1,{line:l-1,character:col});
            const got=hits.map(h=>h.range.start.line+1).sort((a,b)=>a-b);
            const ok=JSON.stringify(want)===JSON.stringify(got) && hits.every(h=>{
                const {start:s,end:e}=h.range;
                return key(h.path)===key(file) && code[s.line].slice(s.character,e.character)===w &&
                    (s.line!==l-1 || s.character!==col);
            });
            results.push({l,w,want,got,hits,ok});console.log(l,w,got,ok);
        }
    }finally{
        client.dispose();await client.exited;log.end();
        fs.writeFileSync(path.join(root,'results.json'),JSON.stringify(results,null,2));
    }
    assert.ok(results.every(q=>q.ok));
}
run().catch(e=>{console.error(e.message);process.exitCode=1;});
