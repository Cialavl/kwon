"""Focused declaration/definition navigation regressions, no build or project execution."""
from pathlib import Path

from cpp_ast import Parser
from cpp_environment import ENTRY
from cpp_navigation import disk_modules
from cpp_symbols import position
from semantic_server import Project
from semantic_verify import query


def locations(hits):
    return [(Path(h['path']).name,h['range']['start']['line']+1) for h in hits]


def overloads(parser):
    project = Project(parser,'')
    api = project.change('api.ixx',"""export module test.gui;
export namespace demo {
struct App {
    int run();
    int run() const;
    int run(int count=1);
    int run(double);
    int run(const int& n) const &;
    int run(const int& n) &&;
};
}
""",1)
    project.change('wrong.cpp','module other.gui;\nnamespace demo { int App::run(){return 0;} }',1)
    body = project.change('different_name.cpp',"""module test.gui;
namespace demo {
int Window::run(){ return 0; }
int App::run(double value){ return 1; }
int App::run(int number){ return 2; }
int App::run() const { return 3; }
int App::run(){ return 4; }
int App::run(const int& val) && { return 5; }
int App::run(const int& val) const & { return 6; }
}
""",1)
    def jump(unit,line):
        offset = unit.tree.text.index('run',unit.tree.starts[line-1])
        return locations(project.request(dict(op='definition',path=unit.path,version=1,
                                              **position(unit.tree,offset))))
    for src,dest in enumerate([7,6,5,4,9,8],4):
        assert jump(api,src)==[(body.path,dest)]
        assert jump(body,dest)==[(api.path,src)]
    assert jump(body,3)==[]


def closed_module(parser):
    project = Project(parser,'')
    project.module_files = (ENTRY/'application.cpp',ENTRY/'application.ixx')
    # Deliberately no sibling source by this name. Discover the implementation
    # using its module declaration without making it a second import target.
    api = project.change(str(ENTRY/'other_name.ixx'),
                         (ENTRY/'application.ixx').read_text(encoding='utf-8-sig'),1)
    assert locations(query(project,api,'int run();',5))==[('application.cpp',18)]
    assert [(decl,Path(hit['path']).name) for mod,decl,hit in disk_modules(project)
            if mod==api.module]==[(True,'application.ixx')]
    assert len(project.index.units)==1
    assert query(project,api,'int run();',5,'usages')==[]


def template_links(parser):
    def pair(interface,implementation,lines):
        project = Project(parser,'')
        api = project.change('api.ixx',interface,1)
        body = project.change('body.cpp',implementation,1)
        # Same spelling and direct import do not confer ownership in another
        # named module. Even a valid target must not gain a spurious twin.
        project.change('wrong.cpp','module unrelated;\nimport '+api.module.partition(':')[0]+
                       ';\nnamespace demo { template<class T> auto pick(T x) -> decltype(x.key())'
                       ' {return x.key();} }',1)
        for unit,target,expected in ((api,body,lines),(body,api,{v:k for k,v in lines.items()})):
            assert not unit.tree.diagnostics,unit.tree.diagnostics[:2]
            seen = set()
            for symbol in unit.declarations.values():
                if symbol.kind!='function':
                    continue
                line = symbol.node.line
                hits = locations(project.request(dict(op='definition',path=unit.path,version=1,
                                                      **position(unit.tree,symbol.start+1))))
                want = [(target.path,expected[line])] if line in expected else []
                assert hits==want,(unit.path,symbol.full,line,hits,want)
                seen.add(line)
            assert set(expected)<=seen

    pair("""export module sample:api;
export namespace demo {
template<class, class> struct Pair {};
template<class,class> concept Valid = true;
template<int...> struct Indices {};
template<class T, unsigned N=3> requires (N>0)
struct Box {
  template<typename U, class... Rest>
  auto transform(U&& value, Rest... rest) const & -> Pair<T,U> requires Valid<T,U>;
  void visit(T (&items)[N]);
};
template<template<class> class Seq, typename T = int, int... I>
auto fold(Seq<T> const& v, Indices<I...>) -> T requires requires(T item){ item.size(); };
}""",
         """module sample:impl;
import :api;
template<typename V, unsigned K> requires (K>0)
template<class W, typename... Args>
auto demo::Box<V,K>::transform(W&& w, Args... args) const & -> Pair<V,W> requires Valid<V,W> {return {}; }
template<typename V, unsigned K> requires (K>0)
void demo::Box<V,K>::visit(V (&a)[K]) {}
namespace demo {
template<template<typename> typename C, class X, int... J>
auto fold(const C<X>& other, Indices<J...>) -> X requires requires(X item){ item.size(); } { return X{}; }
}""",{9:5,10:7,13:10})

    pair("""export module tests;
export namespace demo {
template<class T> struct Wrapper { template<class U> int get(U arg); };
template<class T> struct Wrapper<T*> { template<class U> int get(U arg); };
template<class T> auto pick(T value) -> decltype(value.key());
template<class T> auto pick(T value) -> decltype(value.size());
template<class Tag> int special(int);
template<> int special<int>(int x);
template<> int special<long>(int x);
template<typename T> void doIt(T t) requires requires(T item){ item.key(); };
template<typename T> void doIt(T t) requires requires(T item){ item.size(); };
}""",
         """module tests;
namespace demo {
template<class S> template<class V> int Wrapper<S*>::get(V val){return 1;}
template<class S> template<class V> int Wrapper<S>::get(V val){return 0;}
template<typename T> auto pick(T obj) -> decltype(obj.size()){return obj.size();}
template<typename T> auto pick(T obj) -> decltype(obj.key()){return obj.key();}
template<> int special<long>(int x) { return 0; }
template<> int special<int>(int x) { return 0; }
template<class Q> void doIt(Q q) requires requires(Q x){ x.size(); } {}
template<class Q> void doIt(Q q) requires requires(Q x){ x.key(); } {}
}""",{3:4,4:3,5:6,6:5,8:8,9:7,10:10,11:9})

    pair("""export module demo.api;
export extern "C++" {
namespace demo {
template<class T> struct Widget { template<class F> T map(F&& fn) const &; };
template<typename T> int compute(const T& item) requires (sizeof(T)>1);
}
}""",
         """export module demo.tools;
import demo.api;
extern "C++" {
template<typename V> template<typename Work>
V demo::Widget<V>::map(Work&& f) const & {return f();}
template<class X> int demo::compute(X const& x) requires (sizeof(X)>1) {return 1;}
}""",{4:5,5:6})

    pair("""export module examples;
export namespace demo {
template<class T> using Ref = const T&;
template<class T> struct Box { using value_type=T; template<class U> value_type convert(Ref<U> arg); };
template<class T> struct Foo { using value_type=T; void add(value_type value); };
template<class T> struct Cc { template<class U> struct D { template<class Z> Z get(T,U,Z); }; };
template<class T> void apply(T (*callback)(T arg), const T &val);
}""",
         """module examples;
template<class V> template<typename W> typename demo::Box<V>::value_type demo::Box<V>::convert(W const& w){return V{};}
template<class X> void demo::Foo<X>::add(X v){}
template<class X> template<class Y> template<class Z> Z demo::Cc<X>::D<Y>::get(X,Y,Z z) {return z;}
template<typename W> void demo::apply(W (*fn)(W), W const& w){fn(w);}""",{4:2,5:3,6:4,7:5})


def template_template_calls(parser):
    project = Project(parser,'')
    source = """template<class T> struct Origin {
    static int work() { return 0; }
};
template<class T> struct First : Origin<T> {};
template<class T> struct Second : Origin<T> {};
template<class T> struct Other : Origin<T> { static int work() { return 1; } };
template<template<class> class Op> int invoke() { return Op<int>::work(); }
template<template<class> class F> int dispatch() { return invoke<F>(); }
"""
    for version,(extra,expected) in enumerate([
            ('',[]),
            ('int a=dispatch<First>(); int b=dispatch<Second>();',[('forward.cpp',2)]),
            ('int a=dispatch<First>(); int b=dispatch<Other>();',[]),
            ('int b=dispatch<Other>();',[('forward.cpp',6)])],1):
        unit = project.change('forward.cpp',source+extra,version)
        assert locations(query(project,unit,'::work',2))==expected


def source_lookup(parser):
    project = Project(parser,'')
    unit = project.change('conditions.cpp',"""#define HIDE(x)
int read();
int count;
int run() {
    if (int count = read()) {
        HIDE(count);
        return count;
    }
    return count;
}
#if 0
int hidden = 1;
int probe() { return hidden; }
#endif
""",1)
    assert locations(query(project,unit,'HIDE(count)',5))==[('conditions.cpp',5)]
    assert locations(query(project,unit,'return count;',7))==[('conditions.cpp',3)]
    assert locations(query(project,unit,'return hidden;',7))==[('conditions.cpp',12)]
    assert 'hidden' not in unit.global_scope.names
    unit = project.change('types.cpp',"""#include <vector>
template class std::vector<int>;
struct Record;
Record* ptr;
std::vector<int> values;
""",1)
    assert locations(query(project,unit,'Record*'))==[('types.cpp',3)]
    assert locations(query(project,unit,'vector<int> values'))==[('types.cpp',2)]
    unit = project.change('bases.cpp',"""struct A { int field; };
struct B {};
struct C : A, B { int get() { return field; } };
struct D { int field; };
struct E : A, D { int read() { return field + 1; } };
""",1)
    assert locations(query(project,unit,'return field;',7))==[('bases.cpp',1)]
    assert not locations(query(project,unit,'return field +',7))


def trait_branches(parser):
    project = Project(parser,'')
    definitions = """namespace net {
template<class T> struct Packet { static int id(); };
template<class T> struct Signal { static int id(); };
template<class T> struct Info {
    static constexpr bool known = false;
    static constexpr int priority = 0;
};
template<class T> struct Info<Packet<T>> {
    static constexpr bool known = true;
    static constexpr int priority = 1;
};
}
"""
    header = str(Path('shapes.hpp').absolute())
    project.change(header,definitions,1)
    client = project.change('stream.cpp',"""namespace n = net;
template<class U> int send() {
    using X = U;
    if constexpr (n::Info<X>::known) {
        if (n::Info<X>::priority) return X::id();
    } else return n::Info<X>::priority + 2;
    return 0;
}""",1)
    client.tree.headers[Path(header)] = 1
    def check(token,expected):
        actual = locations(query(project,client,token))
        assert actual==([('shapes.hpp',expected)] if expected else []),(token,actual)
    check('priority)',10)
    check('priority +',6)
    check('id()',2)
    # Only the unsaved header changes. Do not reuse a previous specialization.
    project.change(header,definitions.replace('Info<Packet<T>>','Info<Signal<T>>'),2)
    check('id()',3)
    project.change(header,definitions+"""
namespace net {
template<class T> struct Info<Signal<T>> {
    static constexpr bool known = true;
    static constexpr int priority = 3;
};
}""",3)
    check('id()',None)
    check('priority)',None)
    check('priority +',6)


def field_instances(parser):
    project = Project(parser,'')
    header = project.change('event.hpp',"""template<class Receiver>
struct Event {
    Receiver receiver;
    void dispatch() { receiver.handle(7); }
};""",1)
    body = """struct First { void handle(int); };
struct Second { void handle(int); };
"""
    for version,(extra,expected) in enumerate([
            ('Event<First> a;',1),
            ('Event<First> a; Event<Second> b;',None),
            ('Event<Second> b;',2)],1):
        unit = project.change('examples.cpp',body+extra,version)
        unit.tree.headers[Path(header.path)] = 1
        result = locations(query(project,header,'handle'))
        assert result==([('examples.cpp',expected)] if expected else []),result


if __name__=='__main__':
    with Parser() as parser:
        overloads(parser)
        closed_module(parser)
        template_links(parser)
        template_template_calls(parser)
        source_lookup(parser)
        field_instances(parser)
        trait_branches(parser)
    print('Passed: overloads, scope, modules, closed counterpart, usages and template links.')
