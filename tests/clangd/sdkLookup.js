'use strict';
// Compare navigation in a synthetic system header, without modifying the SDK.
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const {adapter,base,exe} = require('./dev');
const {Clangd,key} = require(path.join(adapter,'clangd'));
const root = fs.mkdtempSync(path.join(base, 'dev-sdk-lookup-'));
const dir = path.join(root, 'inc');
fs.mkdirSync(dir);
const file = path.join(dir, 'example.hpp');
const source = [
    '#define CHECK(...)',
    'namespace lib { enum class Mode { Ready }; }',
    'enum class Other { Ready };',
    'struct Context { int fetch() const; };',
    'struct OtherContext { int fetch(); };',
    'struct Wrap { template<class C = Context> int run(C&); };',
    'template<class C> int Wrap::run(C& c){ return c.fetch(); }',
    'template<class T> void state(T& val) { CHECK(val.mode == lib::Mode::Ready); }',
    'template<class T> struct Select { template<int I> void step(); };',
    'template<class T> void advance(Select<T>& obj){ obj.template step<1>(); }',
    'template<class T> void inactive(T& obj){',
    '#if 0',
    '  obj.template step<1>();',
    '#endif',
    '}',
    'struct Explicit { int fetch(); };',
    'int concrete(Explicit e) { return e.fetch(); }',
    'struct Reader { int fetch() const; int available() const; };',
    'template<class T> int read(T& r) { return r.available() ? r.fetch() : 0; }',
    'template<class T> struct Cursor { int fetch() const; };',
    'template<class T> constexpr int tag = -1;',
    'template<class T> constexpr int tag<Cursor<T>> = 1;',
    'template<class T> int guarded(T& obj){ if constexpr(tag<T> == 1) return obj.fetch(); return 0; }',
    'template<class T> struct Result { T out; };',
    'struct Noise { int out; };',
    'struct Algorithm { template<class T> Result<T> operator()(T) const; };',
    'inline constexpr Algorithm apply{};',
    'template<class T> T use(T value) { return apply(value).out; }',
    'struct Left { int item; }; struct Right { int item; };',
    'struct Unrelated { int item; };',
    'template<class T> auto build(T) {',
    '  auto ignored = [] { return Unrelated{}; };',
    '  if constexpr(sizeof(T)==1) return Left{}; else return Right{};',
    '}',
    'template<class T> int pick(T t) { return build(t).item; }',
    'template<class T> int local(T& obj) {',
    '  constexpr bool enabled = tag<T> == 1;',
    '  if constexpr(enabled) return obj.fetch(); return 0;',
    '}',
    'template<class T> struct Pointer { int query();',
    '  int query() const; };',
    'template<class T> int invoke(Pointer<T>* const p) { return p->query(); }',
    'template<class T> int inspect(const Pointer<T>* p) { return p->query(); }',
    'template<class T> struct NodeBase { T address; };',
    'template<class T> struct Node : NodeBase<T> {};',
    'template<class T> struct List { using cursor = Node<T>; };',
    'template<class T> struct Table { using cursor = typename List<T>::cursor; };',
    'struct Wrong { int address; };',
    'template<class T> T lookup(typename Table<T>::cursor c) { return c.address; }',
    'template<class T> struct Wrapper;',
    'template<class T> struct Wrapper<T*> {',
    '  void verify() { CHECK(sizeof(T)); }',
    '};',
    '#define TAG 2',
    'void ignored() { CHECK(TAG); }',
    '#undef TAG',
    'void after() { CHECK(TAG); }',
    '#define RENAME_API(x) x##_shim',
    'void RENAME_API(start_job)();',
    'void call_job() { RENAME_API(start_job)(); }',
    'template<class T> struct Batch {',
    '  static int (bound)();',
    '  void check() { CHECK((bound)()); }',
    '};',
    'template<class T> struct Target { T* context; };',
    'template<class T> struct Source { T* context;',
    '  auto init() { return Target<T>{.context = nullptr}; }',
    '};',
    '#define OPTION 1',
    '#if 0',
    'int masked = OPTION;',
    '#endif',
    'namespace unrelated { struct Extent {}; }',
    'void erased() { CHECK(Extent); }',
    'void local(int Extent) { CHECK(Extent); }',
    '#define WRAP(x) FUTURE(x)',
    '#define QUOTE(x) #x',
    '#define ARG(FUTURE) FUTURE',
    '#define FUTURE(x) (x)',
    'template<class T> concept Readable = requires(T t) { t.read(); };',
    'template<class T> void test(T t) { CHECK(Readable<T>); }',
    'void blocks() { int value = 0;',
    '  { int value = 1; CHECK(value); }',
    '  CHECK(value);',
    '  { int unrelated = 2; }',
    '  CHECK(unrelated);',
    '}',
    '#define OLD_NAME 1',
    '#undef OLD_NAME',
    '#define REPLACEMENT OLD_NAME',
    'template<class T> struct Number { enum { ok = 0 }; };',
    'template<> struct Number<int> { enum { ok = 1 }; };',
    'template<> struct Number<bool> { enum { ok = 0 }; };',
    'template<class T> struct Checked {',
    '  static_assert(Number<T>::ok);',
    '  static_assert(!Number<T>::ok);',
    '  static int convert(int x) { return T::convert(x); }',
    '};',
    'struct Direct { static int convert(int); };',
    'int resolved(int x) { return Direct::convert(x); }',
    'struct Guarded { int lock; void use() { CHECK(lock); } };',
    'struct Callbacks { using handler = void (*)(Direct); };',
    'namespace api { struct Type {}; }',
    'namespace alias = api;',
    'void inspect() { CHECK(api::Type::valid()); }',
    'namespace nested { namespace public_api {} }',
    'namespace public_api = nested::public_api;',
    'template<class T> struct Enabled { enum { ok = 1 }; };',
    'template<> struct Enabled<int> { enum { ok = 1 }; };',
    'template<class T> struct Primary { static_assert(Enabled<T>::ok); };',
    'struct Guard {',
    '  bool sorted() const;',
    '  bool sorted(int,int) const;',
    '  void check() { CHECK(sorted(f(1,2),3)); }',
    '  void empty() { CHECK(sorted()); }',
    '  void unknown() { CHECK(sorted(f<int,int>(),3)); }',
    '};',
    ''
];
const checks = [[7,'fetch',[4]], [8,'Mode',[2]], [8,'Ready',[2]], [10,'step',[9]],
                [13,'step',[]], [17,'fetch',[16]], [19,'fetch',[18]], [23,'fetch',[20]],
                [28,'out',[24]], [35,'item',[29,29]], [38,'fetch',[20]], [42,'query',[40]],
                [43,'query',[41]], [49,'address',[44]], [52,'T',[51]],
                [55,'TAG',[54]], [57,'TAG',[]], [60,'start_job',[59]], [63,'bound',[62]],
                [67,'context',[65]], [71,'OPTION',[69]],
                [74,'Extent',[]], [75,'Extent',[75]], [76,'FUTURE',[79]],
                [78,'FUTURE',[]], [81,'Readable',[80]], [83,'value',[83]],
                [84,'value',[82]], [86,'unrelated',[]], [90,'OLD_NAME',[]],
                [95,'ok',[92]], [96,'ok',[91]], [97,'convert',[]],
                [100,'convert',[99]], [101,'lock',[101]], [102,'Direct',[99]], [104,'api',[103]],
                [105,'Type',[103]], [107,'public_api',[106]], [110,'ok',[108]],
                [114,'sorted',[113]], [115,'sorted',[112]], [116,'sorted',[112,113]]];
const text = source.join('\n');
fs.writeFileSync(file, text);
const commands = [{file, directory:root, arguments:[
    'clang++','-std=c++23','-fms-compatibility','-isystem',dir,'-c',file]}];
const log = fs.createWriteStream(path.join(root,'clangd.log'));
const client = new Clangd(exe, {root,directory:root,commands}, chunk=>log.write(chunk));
async function run() {
    console.log(root);
    try {
        await client.ready;
        client.update(file,1,text,false);
        await client.request('sync',null);
        for (const [line,word,want] of checks) {
            const character = source[line-1].lastIndexOf(word);
            assert.ok(character >= 0);
            const hits = await client.query('definition',file,1,{line:line-1,character});
            const got = hits.map(h=>{
                const {start,end}=h.range;
                assert.equal(key(h.path),key(file));
                assert.equal(source[start.line].slice(start.character,end.character),word);
                if (start.line===line-1) assert.ok(start.character<character);
                return start.line+1;
            }).sort((a,b)=>a-b);
            console.log(line,word,got);
            if (JSON.stringify(got)!==JSON.stringify(want)) process.exitCode=1;
        }
    } finally {
        client.dispose();
        await client.exited;
        log.end();
    }
}
run().catch(err=>{console.error(err);process.exitCode=1;});
