"""Cross-check edited expressions against MSVC. No linking or project run."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json

from cpp_ast import Parser
from cpp_environment import ENTRY, SNAPSHOT, environment
from msvc_frontend import run
from semantic_server import Project
from semantic_verify import expect, query


CASES = [
    ("recursive_fn","template<int N> auto fetch(){if constexpr(N==0)return Yes{};else return fetch<N-1>();} auto answer=fetch<7>();",True),
    ("recursive_alias","template<class T>struct Strip{using type=T;}; template<class T>struct Strip<T*>{using type=typename Strip<T>::type;};typename Strip<Yes***>::type answer;",True),
    ("recursive_pack","template<class...Ts>struct Last;template<class T>struct Last<T>{using type=T;};template<class T,class...Ts>struct Last<T,Ts...>{using type=typename Last<Ts...>::type;}; typename Last<No,int,Yes>::type answer;",True),
    ("recursive_class","template<int N>struct Index{using type=typename Index<N-1>::type;};template<> struct Index<0>{using type=Yes;};typename Index<4>::type answer;",True),
    ("template_fn","template<class T> T id(T x){return x;}auto answer=id(id(Yes{}));",True),
    ("ctor","struct X { X(int); }; Yes f(X); auto answer=f(1);",True),
    ("operator","struct S{operator int() const;}; Yes f(int); auto answer=f(S{});",True),
    ("explicit","struct S{explicit operator int() const;};Yes f(int); auto answer=f(S{});",False),
    ("conditional_explicit","struct S{explicit(false) operator int()const;};Yes f(int);auto answer=f(S{});",True),
    ("ambiguous","struct S{operator int()const;operator double()const;}; Yes f(int);No f(double);auto answer=f(S{});",False),
    ("chain","struct S{operator int()const;}; struct X{ X(int);}; Yes f(X);auto answer=f(S{});",False),
    ("deleted","struct S{operator int()const=delete;};Yes f(int);auto answer=f(S{});",False),
    ("private","class S{operator int()const;};Yes f(int);auto answer=f(S{});",False),
    ("preferred","struct S{operator short()const;}; Yes f(int); No f(double);auto answer=f(S{});",True),
    ("template","template<class T> struct S{operator T()const;};Yes f(int); auto answer=f(S<int>{});",True),
    ("operatorTemplate","struct S{template<class T> requires std::integral<T> operator T()const;}; Yes f(int); No f(double);auto answer=f(S{});",True),
    ("constructorTemplate","struct X{template<class T> requires std::integral<T> X(T);};Yes f(X);auto answer=f(1);",True),
    ("sourceCv","struct S{ operator int() &; };Yes f(int); S a; auto answer=f(a);",True),
    ("rejectCv","struct S{ operator int() &; };Yes f(int);auto answer=f(S{});",False),
    ("pack","template<class... T> struct P{};template<class A,class...B> struct P<A,B...>{A first;}; P<Yes,No,int> p;auto answer=p.first;",True),
    ("tail","template<class... T>struct P{};template<class H,class...T>struct P<H,T...>{H first;using tail=P<T...>;};using T=typename P<No,Yes,int>::tail; T t;auto answer=t.first;",True),
    ("nested","template<class T>struct Outer{template<class U>struct Inner{T value;U next;};}; Outer<Yes>::Inner<int> n; auto answer=n.value;",True),
    ("nestedAlias","template<class T>struct Outer{template<class U>struct Inner{using V=T;};};using A=typename Outer<Yes>::template Inner<int>::V; A answer;",True),
    ("aliasDefault","template<class T,class U=T>using A=U; A<Yes> answer;",True),
    ("memberAlias","template<class T>struct A{template<class U>using Inner=U;};typename A<No>::template Inner<Yes> answer;",True),
    ("fnDefault","template<class T=Yes> T f(){return {};}auto answer=f();",True),
    ("templateParam","template<class T>struct Box{T value;};template<template<class>class C,class U>struct Apply{using type=C<U>;};using T=typename Apply<Box,Yes>::type; T box; auto answer=box.value;",True),
    ("defaultNT","template<int N,int M=N+1> struct P{No val;};template<int N> struct P<N,3>{Yes val;};P<2> p;auto answer=p.val;",True),
    ("nonTypeArg","template<int N>struct Box{No x;};template<> struct Box<3>{Yes x;};template<int N> Box<N+1> f(Box<N> b){return {};}auto answer=f(Box<2>{}).x;",True),
    ("cv","template<class T> requires std::same_as<T,const Yes&> Yes pick();auto answer=pick<const Yes&>();",True),
    ("packFold","template<class...T> requires (std::integral<T> && ...) Yes f(T...x);auto answer=f(1,2,3);",True),
    ("packSize","template<class...T> requires (sizeof...(T)>=2) Yes f(T...x);auto answer=f(1,2);",True),
    ("constraints","template<class T> concept Wide=sizeof(T)>=4 && std::integral<T>;template<Wide T> Yes choose(T); No choose(...); auto answer=choose(100);",True),
    ("convertible","struct S{operator int()const;};template<class T>requires std::convertible_to<T,int> Yes pick(T);auto answer=pick(S{});",True),
    ("constructible","struct D{explicit D(int);};template<class T> requires std::constructible_from<D,T> Yes pick(T);auto answer=pick(5);",True),
    ("shortCircuit","template<class T> requires (std::same_as<T,int> || (sizeof(typename T::INVALID)>4)) Yes f(T); auto answer=f(2);",True),
    ("conditional","template<int N> requires ((N%2)==0 && ((N<<1)>4)) Yes f();auto answer=f<4>();",True),
    ("emptyPack","template<class... T> requires (std::integral<T> && ...) Yes pick(T...xs); auto answer=pick();",True),
    ("mixedPack","template<class...T> requires (std::integral<T> && ...) Yes pick(T...xs); auto answer=pick(1,2.0);",False),
    ("packLength","template<class...T> requires(sizeof...(T)>2) Yes pick(T...xs); auto answer=pick(1);",False),
    ("invalidConstruct","struct D{explicit D(int);}; template<class T> requires std::convertible_to<T,D> Yes pick(T x); auto answer=pick(2);",False),
    ("functionFold","template<class... T> auto add(T...x){return (0+...+x);} Yes pick(int);No pick(float);auto answer=pick(add(1,2,3));",True),
    ("nestedTrait","template<class T>requires std::same_as<std::remove_cvref_t<T>,Yes> Yes pick();auto answer=pick<const Yes&>();",True),
    ("explicitWhenTrue","struct V{explicit(true) V(int);};Yes pick(V);auto answer=pick(1);",False),
]


def compare(p):
    good = ['import std;']
    results = {}
    for i,(name,body,ok) in enumerate(CASES):
        expect(name not in results,'case names must be unique')
        snippet = 'struct Yes{};struct No{};'+body
        src = 'import std;\n'+snippet
        u = p.change('cases.cpp',src,i)
        expect(not u.tree.diagnostics,(name,u.tree.diagnostics))
        hover = query(p,u,'answer=',1,'hover') if 'answer=' in body else query(p,u,'answer;',1,'hover')
        expect(hover and ('// Yes' in hover['text'] if ok else '//' not in hover['text']),(name,hover))
        if ok:
            good.append('namespace c'+str(i)+'{'+snippet+' static_assert(std::same_as<decltype(answer),Yes>); }')
            results[name] = 'Yes'
        else:
            r = run(dict(path=u.path,text=src))
            expect(r['exitCode'] and r['items'],(name,r.get('log','')[:250]))
            results[name] = r['items'][0]['code']
    r = run(dict(path='types.cpp',text='\n'.join(good)))
    expect(r['exitCode']==0,r['log'][:600])
    return results


def preprocessor(p):
    # Simulate a real compilation database with a directory containing spaces.
    with TemporaryDirectory(dir=SNAPSHOT/'msvc') as directory:
        root = Path(directory)
        filename = root/'probe.cpp'
        include = root/'local include'
        include.mkdir()
        (include/'settings.h').write_text('#pragma once\n#define USE_FAST 1\n',encoding='utf-8')
        row = dict(file=str(filename),directory=directory,
                   arguments=['cl','/I'+str(include),'/DFLAVOR=7','/DIGNORED','/UIGNORED'])
        (root/'compile_commands.json').write_text(json.dumps([row]),encoding='utf-8')
        src = ('#include "settings.h"\n'
               '#if FLAVOR==7 && defined(_WIN32) && USE_FAST && !defined(IGNORED)\n'
               'int chosen;\n#else\nfloat chosen;\n#endif\nauto probe=chosen;\n')
        u = p.change(str(filename),src,1)
        expect('// int' in query(p,u,'probe=',1,'hover')['text'],'conditional type')
        expect(query(p,u,'=chosen',2)[0]['range']['start']==dict(line=2,character=4),'conditional range')
        disabled = p.change(str(filename),src.replace('FLAVOR==7','FLAVOR==6'),2)
        expect('// float' in query(p,disabled,'probe=',1,'hover')['text'],'inactive branch')
        r = run(dict(path=filename,text=src+'int* check_type = &chosen; static_assert(FLAVOR==7 && USE_FAST);'))
        expect(r['exitCode']==0,r.get('log','')[:300])
        p.close(str(filename))
        interface = root/'different_name.ixx'
        consumer = root/'other.cpp'
        interface.write_text('export module sample.factory;\n',encoding='utf-8')
        consumer.write_text('import sample.factory;\n/*\nimport sample.factory;\n*/\n'
                            'auto str=R"(\nimport sample.factory;\n)";',encoding='utf-8')
        p.module_files = (interface,consumer)
        u = p.change(str(filename),'import sample.factory;\n',3)
        hits = query(p,u,'sample.factory',5,'references')
        expect(len(hits)==3 and hits[0]['path']==str(interface),hits)
        options = query(p,u,'sample.factory',7,'complete')
        expect(any(s['label']=='sample.factory' and s['prefix']==7 for s in options),options)
        p.change(str(consumer),'import other.library;\n',4)
        expect(len(query(p,u,'sample.factory',1,'usages'))==1,'open buffers override disk')
        p.close(str(consumer))
        p.close(str(filename))
        p.module_files = ()
    return 'macro flags, quoted include, conditional branches, UTF-16 positions'


def entry_files(parser):
    info = {}
    for name in ('main.cpp','voice_library.cpp'):
        file = ENTRY/name
        text = file.read_text(encoding='utf-8-sig')
        env = environment(file)
        expect('/DUNICODE' in env.flags and len(env.references)>0,name)
        r = run(dict(path=str(file),text=text,snapshot=True))
        expect(r['exitCode']==0,r.get('log','')[:300])
        info[name] = dict(references=len(env.references),headers=r['headers'],seconds=r['elapsed'])
    p = Project(parser)
    main = p.change(str(ENTRY/'main.cpp'),(ENTRY/'main.cpp').read_text(encoding='utf-8-sig'),1)
    refs = query(p,main,'app;',0,'references')
    uses = query(p,main,'app;',0,'usages')
    expect(len(refs)==2 and len(uses)==1 and uses[0]['range']['start']['line']==50,refs)
    expect(query(p,main,'LocalFree(',1)[0]['path'].lower().endswith('winbase.h'),'header definition')
    return info


if __name__=='__main__':
    with Parser() as parser:
        project = Project(parser,'')
        result = dict(types=compare(project),environment=preprocessor(project),files=entry_files(parser))
    (SNAPSHOT/'vscode/resolution_results.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(len(result['types']),'semantic cases',result['files'])
