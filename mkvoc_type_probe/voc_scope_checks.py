"""Small counterexamples for the lookup and signature rules used by F12."""
from cpp_ast import Parser
from cpp_symbols import Unit,Index
from cpp_functions import signature,same_signature
from voc_f12 import OUT
import json


def verify(parser):
    cases = []
    def check(label,condition):
        if not condition:
            raise AssertionError(label)
        cases.append(label)
    def parse(text):
        u = Unit(parser.parse(text,'scope.cpp').require_clean(),'scope.cpp')
        index = Index()
        index.units['scope.cpp'] = u
        index.rebind()
        return u,index
    def kinds(text):
        u,index = parse(text)
        return [tuple(s.kind for s in index.resolve(u,n)) for n in u.tree.root.walk('NameId')
                if n.name=='T' and n.parent.kind=='NamedTypeSpecifier']
    prefix = 'struct T {}; struct Box { using T=int; '
    check('leading return type outside member scope',
          kinds(prefix+'::T f(T); }; T Box::f(T x) { return {}; }')[-2:]==[('class',),('alias',)])
    check('trailing return type in member scope',
          kinds(prefix+'T f(T); }; auto Box::f(T x) -> T { return T{}; }')[-3:]==[('alias',)]*3)
    check('friend alone does not introduce a visible type',
          kinds('class Owner { friend class T; }; T *ptr;')==[()])
    check('friend redeclaration preserves an existing nested type',
          kinds('class Owner { class T {}; friend class T; T *ptr; };')==[('class',)])
    def equivalent(code):
        u,_ = parse(code)
        a,b = [s for s in u.declarations.values() if s.kind=='function']
        return same_signature(a,signature(a),b) and same_signature(b,signature(b),a)
    common = 'namespace a { struct T{}; } namespace b { struct T{}; } '
    check('anonymous namespace alias',
          equivalent(common+'namespace { namespace x=a; } void f(const a::T&); void f(const x::T&){}'))
    check('same final spelling in unrelated namespaces',
          not equivalent(common+'namespace x=b; void f(a::T); void f(x::T){}'))
    check('separate alias scopes',
          not equivalent(common+'namespace l { namespace x=a; void f(x::T); } namespace r { namespace x=b; void f(x::T){} }'))
    check('nested alias in template parameter',
          equivalent(common+'namespace x=a; void f(Vec<a::T>); void f(Vec<x::T>){}'))
    (OUT/'scope-controls.json').write_text(json.dumps(cases,indent=2),encoding='utf-8')
    print(len(cases),'passed')


if __name__=='__main__':
    with Parser() as parser:
        verify(parser)
