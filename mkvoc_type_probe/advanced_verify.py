"""Targeted C++23 resolution and semantic-token tests. Uses in-memory source and saved copies."""
from hashlib import sha256
import json
from pathlib import Path
from time import perf_counter

from ast_demo import BASE
from cpp_ast import Parser
from cpp_symbols import position
from semantic_server import Project, key
from semantic_verify import expect, query


PREFIX = "struct Yes{using tag=int;int key;int read() const noexcept;};struct No{int read() const;};\n"
CASES = [
    ('projection', 'template<class T> struct A{T value;};template<class T> struct A<T*>{T elem;}; A<Yes*> a; auto answer=a.elem;', True),
    ('full', 'template<class T> struct A{T base;};template<class T> struct A<T*>{T elem;};template<> struct A<No*>{Yes exact;}; A<No*> a; auto answer=a.exact;', True),
    ('nested', 'template<class T>struct W{}; template<class T>struct A{No val;};template<class T>struct A<W<T*>>{T val;};A<W<Yes*>> a;auto answer=a.val;', True),
    ('non_type', 'template<class T,int N> struct A {No x;}; template<class U>struct A<U,7>{U x;}; A<Yes,7> a;auto answer=a.x;', True),
    ('repeated', 'template<class T,class U> struct A {No x;}; template<class U>struct A<U,U>{U x;}; A<Yes,Yes> a;auto answer=a.x;', True),
    ('ambiguous_partial', 'template<class T,class U> struct A {Yes x;};template<class T,class U> struct A<T*,U>{Yes x;};template<class T,class U>struct A<T,U*>{Yes x;}; A<Yes*,Yes*> a;auto answer=a.x;', False),
    ('overload', 'Yes test(int);No test(double);auto answer=test(1);', True),
    ('promotion', 'Yes test(double); No test(int); auto answer=test(1.f);', True),
    ('pointer_specific', 'template<class T> No f(T);template<class T> T f(T*); Yes* a;auto answer=f(a);', True),
    ('const', 'struct A{No pick();Yes pick() const;}; const A a;auto answer=a.pick();', True),
    ('ref', 'struct A{No pick() &;Yes pick() &&;};auto answer=A{}.pick();', True),
    ('defaults', 'Yes pick(int, int=1); No pick(double); auto answer=pick(1);', True),
    ('cross', 'Yes f(int,double);No f(double,int);auto answer=f(1,1);', False),
    ('subscript', 'struct A{Yes operator[](int);No operator[](double);};A a;auto answer=a[1];', True),
    ('compound', 'template<class T> concept Readable=requires(T x){typename T::tag; { x.read() } noexcept -> std::same_as<int>; requires std::same_as<T,Yes>;};template<Readable T> T f(T t){return t;} auto answer=f(Yes{});', True),
    ('failed_member', 'template<class T> concept Keyed=requires(T t){t.key;};template<Keyed T> Yes f(T);auto answer=f(No{});', False),
    ('noexcept', 'template<class T> concept Readable=requires(T x){{x.read()} noexcept -> std::same_as<int>;};template<Readable T> Yes f(T);auto answer=f(No{});', False),
    ('refinement', 'template<class T> concept K=requires(T x){x.key;}; template<class T> concept Extra=K<T> && requires(T x){typename T::tag;};template<K T> No f(T);template<Extra T> T f(T);auto answer=f(Yes{});', True),
    ('partial_constraint', 'template<class T> concept K=requires(T x){x.key;};template<class T> struct Box{ No val; }; template<K T> struct Box<T>{T val;}; Box<Yes> b;auto answer=b.val;', True),
    ('std_concepts', 'template<std::integral T> Yes pick(T);template<std::floating_point T> No pick(T);auto answer=pick(1);', True),
    ('auto_concept', 'Yes f(std::integral auto x); No f(std::floating_point auto x); auto answer=f(1);', True),
    ('prefix_trailing', 'template<class T> requires std::integral<T> Yes f(T x) requires (!std::same_as<T,bool>){return {};} auto answer=f(1);', True),
    ('public_base', 'template<class T>struct B{T x;};struct A:public B<Yes>{};A a;auto answer=a.x;', True),
    ('derived', 'struct B{}; struct D: B{}; Yes f(B); No f(int); auto answer=f(D{});', True),
    ('using', 'template<class T>struct B{T get(int);};struct D: B<Yes>{using B<Yes>::get;No get(double);}; D a;auto answer=a.get(1);', True),
    ('hidden', 'struct B{Yes x;}; struct D:B{private:No x;};D a;auto answer=a.x;', False),
    ('protected', 'struct B{protected:Yes x;};struct D:B{};D a;auto answer=a.x;', False),
    ('private_base', 'struct B{Yes x;};class D:B{};D a;auto answer=a.x;', False),
    ('diamond', 'struct B{Yes x;};struct A:B{};struct C:B{};struct D:A,C{};D d;auto answer=d.x;', False),
    ('virtual', 'struct B{Yes x;};struct A:virtual B{};struct C:virtual B{};struct D:A,C{};D d;auto answer=d.x;', True),
    ('derived_from', 'struct A{};struct D:public A{};template<class T> requires std::derived_from<T,A> Yes f(T);auto answer=f(D{});', True),
]


def tokens(p,u):
    return p.request(dict(path=u.path,version=p.versions[key(u.path)],op='tokens'))


def resolution(p):
    results = {}
    for i,(name,case,valid) in enumerate(CASES):
        u = p.change('case.cpp',PREFIX+case,i)
        expect(not u.tree.diagnostics,(name,u.tree.diagnostics))
        hover = query(p,u,'answer',1,'hover')
        expect(hover and ('// Yes' in hover['text'] if valid else '//' not in hover['text']),(name,hover))
        results[name] = 'Yes' if valid else 'unresolved'
        if name=='cross':
            expect(len(query(p,u,'f(1,1)'))==2,'ambiguous overload set')
        if name=='non_type':
            target, = query(p,u,'A<Yes,7>')
            expect(target['range']['start']==position(u.tree,u.tree.text.index('A<U,7>')),'partial F12')
    p.close('case.cpp')
    return results


def module_checks(p):
    provider = 'export module contracted;\nexport template<class T> concept Keyed = requires(T x){ x.key; };'
    consumer = ('import contracted;\nstruct Yes{int key;}; struct No{int other;};'
                'template<Keyed T> T pick(T x){return x;} template<class T> No pick(T x){return {};}'
                'auto result=pick(Yes{}).key;')
    u = p.change('consumer.cpp',consumer,1)
    marks = []
    for version,member in enumerate(('key','other','key')):
        p.change('contracted.ixx',provider.replace('x.key','x.'+member),version+1)
        definition, = query(p,u,'pick(Yes',1)
        offset = consumer.index(('T' if member=='key' else 'No')+' pick(T')+(2 if member=='key' else 3)
        expect(definition['range']['start']==position(u.tree,offset),'cross-module overload')
        expect(bool(query(p,u,'.key',1))==(member=='key'),'cross-module definition')
        labels = [s['label'] for s in query(p,u,'.key',1,'complete')]
        expect(labels==[member],('cross-module completion',labels))
        where = position(u.tree,consumer.rindex('key'))
        marks.append(any((line,col,kind)==(where['line'],where['character'],'property')
                         for line,col,_,kind,_ in tokens(p,u)))
    expect(marks==[True,False,True],marks)
    return marks


def token_checks(p):
    source = 'struct Item{int value;}; Item obj; auto txt="😀 obj.value"; auto found=obj.value; // obj.value'
    u = p.change('tokens.cpp',source,1)
    data = tokens(p,u)
    pos = position(u.tree,source.index('value; //'))
    expect((0,pos['character'],5,'property',False) in data,'UTF-16 property')
    expect(sum(row[3]=='property' for row in data)==2,'no tokens in comment/string')
    p.change('tokens.cpp',source.replace('obj.value','obj.missing'),2)
    try:
        p.request(dict(path=u.path,version=1,op='tokens'))
    except ValueError as exc:
        expect(str(exc)=='stale document',exc)
    else:
        raise AssertionError('stale tokens')
    return len(data)


def snapshot_tokens(p):
    out = {}
    for u in p.base.values():
        source = Path(u.path)
        before = sha256(source.read_bytes()).digest()
        p.change(u.path,u.tree.text,1)
        times = []
        for _ in range(2):
            start = perf_counter()
            rows = tokens(p,u)
            times.append(round((perf_counter()-start)*1000,2))
            expect(rows and all(a[:2]<b[:2] for a,b in zip(rows,rows[1:])),source.name)
            if len(times)==1:
                original = rows
            else:
                expect(rows==original,source.name)
        out[source.name] = dict(count=len(rows),first_ms=times[0],repeat_ms=times[1])
        expect(before==sha256(source.read_bytes()).digest(),'input hash')
    return out


def main():
    with Parser() as parser:
        p = Project(parser,'')
        report = dict(resolution=resolution(p),module_tokens=module_checks(p),utf16=token_checks(p),
                      snapshots=snapshot_tokens(Project(parser)))
    path = BASE/'vscode/advanced_results.json'
    path.write_text(json.dumps(report,indent=2),encoding='utf-8')
    print(len(report['resolution']),'resolution cases,',report['module_tokens'],
          len(report['snapshots']),'tokenized snapshots')


if __name__=='__main__':
    main()
