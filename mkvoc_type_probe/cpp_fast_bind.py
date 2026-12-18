"""Additional syntax passes for the binding index. No compiler, test data or editor AST."""
from pathlib import Path
from cpp23_syntax import adapted
import re

# These are annotations in imported SDKs or language modes the WASM
# front end does not understand. Never synthesize application declarations.
ABI=('__stdcall','__cdecl','__vectorcall','__fastcall','__thiscall','__forceinline__',
     '__host__','__global__','__device__','__constant__','__shared__','__noinline__',
     'WINAPI','APIENTRY','CALLBACK','STDMETHODCALLTYPE','JNIEXPORT','JNICALL','CL_API_CALL','CL_CALLBACK')
def prelude():
    pre=['#ifndef __declspec\n#define __declspec(x)\n#endif',
         '#ifndef __attribute__\n#define __attribute__(x)\n#endif']
    for w in ABI:pre.append(f'#ifndef {w}\n#define {w}\n#endif')
    for word,sub in (('__int8','char'),('__int16','short'),('__int32','int'),('__int64','long long')):
        pre.append(f'#ifndef {word}\n#define {word} {sub}\n#endif')
    return '\n'.join(pre)+'\n'

def parse_document(parser,workspace,text,path,profile,parent,variants):
    if parent:return parser.parse(text,path,parent[1],owner=parent[0])
    if variants and not profile:
        from dataclasses import replace
        first=variants[0][1]
        # Only share a search path when all configurations agree on its order.
        if all(e.includes==first.includes and e.forced==first.forced and
               e.arch==first.arch and e.language==first.language for _,e in variants):
            flags=tuple(f for f in first.flags if all(f in e.flags for _,e in variants))
            profile=replace(first,flags=flags)
    if workspace and not variants and not (profile and profile.build):
        from cpp_build_inventory import lookup
        if lookup(workspace,Path(path).absolute())=='unobserved':
            return parser.parse(text,path,profile,unobserved=True)
    return parser.parse(text,path,profile)

def restore(tree,text,extra):
    """Each nonstandard spelling has a physical span and its own tokens."""
    from cpp_ast import Node
    from cpp23_syntax import LEX
    tree.text=text
    for a,b,kind in extra:
        parent=tree.root
        while True:
            sub=next((n for n in parent.children if n.role!='extension' and n.start<=a and b<=n.end),None)
            if not sub:break
            parent=sub
        n=Node(tree,kind,'extension',a,b,{})
        n.parent=parent
        parent.children.append(n)
        for t in LEX.finditer(text,a,b):
            child=Node(tree,'Token','spelling',t.start(),t.end(),{})
            child.parent=n
            n.children.append(child)
    tree.adaptations['spelling_nodes']=len(extra)

def refine(parser,initial,profile,owner=None,unobserved=False):
    from cpp_ast import ParseError
    from cpp_environment import environment
    from cpp_context_tree import statement_fragment
    from cpp_fast_directives import replay
    from cpp_source_tree import projection
    path,text=Path(initial.path).absolute(),initial.text
    env=profile or environment(path)
    best=initial
    inherited=''
    if 'DEFINE_GUID(' in text and any(f.name.lower() in ('guiddef.h','initguid.h') for f in initial.external_headers):
        inherited='#ifndef DEFINE_GUID\n#define DEFINE_GUID(id,...) extern const GUID id\n#endif\n'
    watch={}
    errors=(OSError,ValueError,ParseError,UnicodeError)
    def consider(candidate):
        nonlocal best
        if candidate and len(candidate.diagnostics)<len(best.diagnostics):
            candidate.include_watch.update(watch)
            best=candidate
    if owner:
        try:
            inherited+=''.join(s for _,_,s in replay(parser,path,'',(),env,{},{},watch,owner))
            if inherited and any(s.lower() in ('.inl','.inc','.ipp') for s in path.suffixes):
                consider(statement_fragment(parser,initial,env,replay=True,inherited=inherited))
        except errors:pass
    if best.diagnostics and (inherited or initial.headers or initial.external_headers or any(w in text for w in ABI)):
        try:
            consider(adapted(parser,path,text,env,replay=True,inherited=inherited))
        except errors:pass
    if not best.diagnostics:return best
    projected,extra=projection(text,False,best.headers,fast=True)
    if extra:
        try:
            candidate=adapted(parser,path,projected,env,replay=True,inherited=inherited)
            if len(candidate.diagnostics)<len(best.diagnostics):
                restore(candidate,text,extra)
                consider(candidate)
        except errors:pass
    return best
