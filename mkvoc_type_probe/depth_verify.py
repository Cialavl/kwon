"""Focused source/IFC editor checks. Only in-memory buffers and the local snapshot."""
from time import perf_counter_ns
import json

from ast_demo import BASE
from cpp_ast import Parser
from cpp_symbols import position
from semantic_server import Project
from semantic_verify import expect, query


def follow(p,source,anchor,op='definition',where=1):
    u = p.change('flow.cpp',source,1)
    return query(p,u,anchor,where,op)


def source_checks(p):
    cases = {
        'generic_lambda': 'auto f(Entry a){auto wrap=[]<class T>(T x){return x;}; return wrap(a);} auto r=f(Entry{}).key;',
        'explicit_this': 'struct Host {Entry data; auto get(this Host& self){return self.data;}}; Host h; auto r=h.get().key;',
        'this_arrow': 'struct Host {Entry x; auto get(){return this->x;}}; auto r=Host{}.get().key;',
        'pointer': 'struct Holder { Entry* ptr; }; Holder h; auto r=h.ptr->key;',
        'alias_pointer': 'using Alias=Entry; Alias* p; auto r=p->key;',
        'trailing': 'auto get() -> Entry {return {};} auto r=get().key;',
        'structured_binding': 'struct Pair{Entry left;Entry right;}; auto f(){auto [x,y]=Pair{};return y;} auto r=f().key;',
        'class_template': 'template<class T> struct Box{T data;}; template<class T> auto peel(Box<T> x){return x.data;} auto r=peel(Box<Entry>{}).key;',
        'template_alias': 'template<class T> struct Box{ using Inner=T; }; using X=typename Box<Entry>::Inner; auto r=X{}.key;',
        'subscript': 'struct Grid {Entry item; Entry& operator[](int i,int j){return item;}}; Grid g; auto r=g[1,2].key;',
        'branches': 'auto pick(bool b){if(b) return Entry{}; return Entry{};} auto r=pick(true).key;',
        'conditional': 'auto pick(bool b){return b?Entry{}:Entry{};} auto r=pick(true).key;',
        'auto_copy': 'auto x=auto(Entry{}); auto r=x.key;',
        'optional_arrow': 'std::optional<Entry> x; auto r=x->key;',
        'range': 'void each(std::vector<Entry>& xs){for(const auto& item:xs){auto r=item.key;}}',
        'std_array_optional': 'std::array<std::optional<Entry>,4> xs; auto r=xs[1].value().key;',
        'std_vector_optional': 'std::vector<std::optional<Entry>> xs; auto r=xs.front().value().key;',
        'std_array_vector': 'std::array<std::vector<Entry>,3> xs; auto r=xs.at(1)[0].key;',
        'std_span': 'std::span<Entry> xs; auto r=xs[0].key;',
        'std_value_type': 'using Rows=std::vector<Entry>; using Row=Rows::value_type; Row row; auto r=row.key;',
    }
    results = {}
    for rev,(name,body) in enumerate(cases.items()):
        src = ('import std;\n' if 'std::' in body else '')+'struct Entry{int key;};\n'+body
        u = p.change('flow.cpp',src,rev)
        expect(not u.tree.diagnostics,(name,u.tree.diagnostics))
        defs = query(p,u,'key;',1)
        expect(len(defs)==1 and defs[0]['range']['start']==position(u.tree,src.index('key;')),(name,defs))
        detail = query(p,u,' r=',1,'hover')
        expect(detail and '// int' in detail['text'],(name,detail))
        results[name] = defs[0]['range']['start']
    return results


def depth_checks(p):
    result = {}
    for count in (16,32,64):
        source = ('struct Leaf {int marker;};\n'
                  'template<class T> struct Box{ T item; T& get(){return item;} };\n'
                  'using C0=Leaf;\n'+''.join(f'using C{i}=Box<C{i-1}>;\n' for i in range(1,count+1))+
                  f'auto x = C{count}{{}};\nauto result = x'+'.get()'*count+'.marker;')
        u = p.change('flow.cpp',source,count)
        expect(not u.tree.diagnostics,'chain parse')
        hover = query(p,u,' x =',1,'hover')
        expect(hover and hover['text'].count('Box<')==count,('nested hover',count))
        times = []
        for i in range(21):
            start = perf_counter_ns()
            defs = query(p,u,'.marker',1)
            took = (perf_counter_ns()-start)/1e6
            expect(len(defs)==1 and defs[0]['range']['start']==dict(line=0,character=17),('depth',count))
            if i:
                times.append(took)
        expect('marker' in [c['label'] for c in follow(p,source.replace('.marker;','.;'),'.;','complete')],
               ('completion',count))
        result[count] = dict(warm_f12_n=20,p50_ms=round(sorted(times)[9],3),p95_ms=round(sorted(times)[18],3))
    return result


def edited_module(p):
    provider = ('export module models;\nexport namespace data {struct A{int first;};struct B{int second;};'
                'template<class T> struct Box{T item; auto read(){return item;}};auto make(){return Box<A>{};}}')
    consumer = 'import models;\nauto r=data::make().read().first;'
    out = []
    for rev,ty in enumerate(('A','B','A')):
        p.change('models.ixx',provider.replace('Box<A>','Box<'+ty+'>'),rev)
        defs = follow(p,consumer,'.first')
        expect((len(defs)==1 and defs[0]['path']=='models.ixx') if ty=='A' else not defs,'stale source')
        items = follow(p,consumer.replace('.first;','.;'),'.;','complete')
        out.append([c['label'] for c in items])
    expect(out==[['first'],['second'],['first']],out)
    return out


def negative_checks(p):
    body = 'struct A{int key;}; struct B{int other;};'
    cases = {
        'cycle':'auto f(){return f();} auto r=f().key;',
        'conflict':'auto f(bool b){if(b)return A{};return B{};} auto r=f(true).key;',
        'arity':'auto f(A a){return a;} auto r=f().key;',
        'wrong_field':'auto f(){return B{};} auto r=f().key;',
        'missing_std':'std::vector<A> a; auto r=a.front().key;',
    }
    for name,text in cases.items():
        expect(not follow(p,body+text,'.key'),name)
    bad = 'import std;\n'+body+'std::vector<A> v; auto x=v.at("wrong").key;'
    expect(not follow(p,bad,'.key'),'invalid argument')
    cases['wrong_argument'] = bad
    return list(cases)


def pack_check(p):
    src = '''import std;
import mkui;
using namespace Mk::ui;
template<class... T> auto group(T&&... items) {
    return column("top"_id).margin(0).children(std::move(items)...);
}
auto view(){auto el=label("a"_id,"hi");return group(el,label("b"_id,"b"));}
using V=decltype(view())::View;
'''
    u = p.change('flow.cpp',src,80)
    defs = query(p,u,'::View',3)
    expect(len(defs)==1 and defs[0]['full']=='Mk::ui::BoxSpec::View',defs)
    content = query(p,u,'::View',3,'hover')['text']
    expect('Label<"a"' in content and 'Label<"b"' in content,content)
    return content


def main():
    with Parser() as parser:
        p = Project(parser,'')
        results = dict(positive=source_checks(p),depth=depth_checks(p),module=edited_module(p),
                       negative=negative_checks(p),pack=pack_check(p))
    (BASE/'vscode/depth_results.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),
                                                  encoding='utf-8')
    print(len(results['positive']),len(results['negative']),results['depth'],results['module'])


if __name__=='__main__':
    main()
