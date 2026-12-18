"""Replay directives using the syntax worker. Only lexical header data crosses the pipe."""
from pathlib import Path
import re
from cpp_environment import (paths,find_header,header_facts,INCLUDE,STL_HEADERS,
                             STL_SWITCHES,inttypes_macros)

EVENT=re.compile(r'\b__kw_pp_(site|event)_(\d+)\b')
PP=re.compile(r'(?m)^[ \t]*#[ \t]*(\w+)\b(?:[^\n]*\\\r?\n)*[^\n]*')

def replay(parser,path,text,tokens,env,headers,external,watch,owner=None):
    # Include guards and nested conditions must be evaluated *before* an
    # include can mark a header seen. Store each header only once and let
    # the preprocessor traverse the graph with per-inclusion macro state.
    files={}
    names={}
    effects=[]
    budget=8*1024*1024
    def effect(row):
        # The frontend pastes a comma to a nonempty variadic argument.
        # Represent the GNU/MSVC comma extension with standard __VA_OPT__.
        if '##' in row and '__VA_ARGS__' in row and '"' not in row and "'" not in row:
            row=re.sub(r',\s*##\s*__VA_ARGS__\b',r'__VA_OPT__(,) __VA_ARGS__',row)
        effects.append(row)
        return row+'\n__kw_pp_event_'+str(len(effects)-1)
    def include(match,stack):
        nonlocal budget
        here=stack[-1] if stack else path
        parents=tuple(p.parent for p in reversed((path,*stack[:-1]))) if stack else ()
        if match is None:p,out=Path(owner).absolute(),False
        else:p,out=find_header(here,Path(match[2]),match[1]=='"',env,parents,watch)
        if owner and p==path:return '__kw_pp_enter'
        if not p:return
        if p in names:return names[p]
        if len(stack)>=30:return
        key='kw'+str(len(names))+'.h'
        names[p]='#include "'+key+'"'
        # Explicit external include directories can contain generated
        # directive files. Read those as data, without crawling a system SDK.
        explicit=out and p.suffix.lower() in ('.inc','.inl') and any(
            p.is_relative_to(folder) for folder in env.includes)
        if out:external[p]=len(stack)+1
        if out and not explicit:
            code=STL_SWITCHES if env.msvc_stl and p.name in STL_HEADERS else ''
            if env.msvc_stl and p.name in ('cinttypes','inttypes.h'):code=STL_SWITCHES+inttypes_macros()
            files[key]='\n'.join(effect(l) if l.startswith('#define ') else l for l in code.splitlines())
            return names[p]
        stamp=watch.get(p) or paths.revision(p)
        watch[p]=stamp
        if not stamp or stamp[1]>budget:raise ValueError('header replay budget')
        size,_,facts=header_facts(p,stamp)
        budget-=size
        if not owner and not out:headers[p]=len(stack)+1
        buf=[]
        for row in facts:
            if isinstance(row,tuple):
                ref=include(row,stack+(p,))
                if ref:buf.append(ref)
            elif re.match(r'\s*#\s*(?:define|undef)\b',row):buf.append(effect(row))
            else:buf.append(row)
        files[key]='\n'.join(buf)+'\n'
        return names[p]
    initial=env.preamble()
    lines=[initial]
    slots=[]
    def slot(match,start,end):
        found=include(match,())
        if not found:return
        lines.extend(('__kw_pp_site_'+str(len(slots)),found))
        slots.append((start,end,[]))
    for f in env.forced:slot((None,'"',f),0,0)
    if owner:
        # Replay the actual translation unit up to the first active inclusion.
        # Nothing defined after the include may leak into the header.
        slot(None,0,0)
        lines.append('__kw_pp_done')
    starts={t.start() for t in tokens if t[0]=='#'}
    for m in PP.finditer('' if owner else text):
        a=text.index('#',m.start(),m.end())
        if a not in starts:continue
        inc=INCLUDE.match(text,a)
        if inc:slot(inc,a,inc.end())
        elif m[1] in ('if','ifdef','ifndef','elif','else','endif','define','undef'):
            lines.append(m[0])
    if not slots:return []
    lines.append('__kw_pp_end')
    trace=parser._exchange('\n'.join(lines)+'\n',path,op='directives',store=list(files.items()))['trace']
    if '__kw_pp_end' not in trace:raise ValueError('incomplete preprocessor trace')
    if owner:
        if '__kw_pp_enter' not in trace:raise ValueError('header not reached')
        trace=trace.split('__kw_pp_enter',1)[0]
    selected=None
    for m in EVENT.finditer(trace):
        n=int(m[2])
        if m[1]=='site':
            selected=slots[n][2]
        elif selected is not None:selected.append(effects[n])
    return [(a,b,'\n'.join(body)+'\n') for a,b,body in slots]
