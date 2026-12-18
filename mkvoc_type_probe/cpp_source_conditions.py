"""Conditional include candidates. Never add speculative macros to the live AST."""
from collections import defaultdict
from dataclasses import replace
from functools import lru_cache
from pathlib import Path
import re
from cpp_dependencies import _LEX,_INCLUDE
from cpp_environment import find_header
from cpp_include_paths import revision
from cpp_saved_links import location
from cpp_symbols import position

@lru_cache(maxsize=256)
def read(file,stamp):
    try:return file.read_text(encoding='utf-8-sig',errors='replace')
    except OSError:return ''

def guard(op,arg):
    """Only positive disjuncts that can activate a branch by themselves."""
    if op in ('ifdef','ifndef'):
        return ((arg,),op=='ifdef') if re.fullmatch(r'\w+',arg) else None
    terms=arg.split('||')
    if len(terms)>4:return None
    names=[]
    for term in terms:
        part=re.fullmatch(r'(!?)\s*(?:defined\s*(?:\(\s*(\w+)\s*\)|(\w+))|([^\W\d]\w*))',term.strip())
        if not part or (part[1] and len(terms)!=1):return None
        names.append(part[2] or part[3] or part[4])
    return tuple(names),not part[1]

def guarded(text,known,regions=None):
    start=0
    stack=[]
    items=[]
    for m in _LEX.finditer(text):
        op=m['pp']
        if not op:continue
        if regions is not None:
            if start<m.start() and stack:
                for condition in reversed(stack):
                    if condition and condition[1]:
                        regions.extend((start,m.start(),key) for key in condition[0])
            start=m.end()
        arg=m['arg'].partition('//')[0].strip()
        if op in ('define','undef'):
            name=re.match(r'\w+',arg)
            if name:known.add(name[0])
        elif op in ('if','ifdef','ifndef'):
            stack.append(guard(op,arg))
        elif op=='else' and stack and stack[-1]:stack[-1]=(stack[-1][0],not stack[-1][1])
        elif op=='elif' and stack:stack[-1]=None
        elif op=='endif' and stack:stack.pop()
        elif op=='include' and stack and stack[-1] and stack[-1][1]:
            header=_INCLUDE.match(arg)
            if header:items.extend((key,Path(header[2]),header[1]=='"') for key in stack[-1][0])
    return items

@lru_cache(maxsize=768)
def guarded_file(path,stamp):
    known=set()
    items=guarded(read(path,stamp),known)
    return tuple(items),known


def options(u,env,overlays):
    active=set(u.header_active)
    current=Path(u.path)
    known=set(re.findall(r'(?m)^#(?:define|undef) (\w+)',env.preamble()))
    index=u.source_index
    possible=[]
    regions=[]
    for path in sorted({current}|{p for p in active if p.is_relative_to(index.root)}):
        text=u.tree.text if path==current else overlays.get(path)
        if text is None:
            items,names=guarded_file(path,revision(path))
            known.update(names)
        else:items=guarded(text,known,regions if path==current else None)
        for macro,rel,quoted in items:
            if macro.startswith('_') or not macro.isidentifier():continue
            possible.append((macro,path,rel,quoted))
    u.branch_regions=[(a,b,key) for a,b,key in regions
                      if not key.startswith('_') and key.isidentifier() and key not in known]
    choices=defaultdict(set)
    for macro,path,rel,quoted in possible:
        if macro in known or rel.anchor:continue
        target,external=find_header(path,rel,quoted,env)
        if target and not external and target.is_relative_to(index.root) and target not in active:
            choices[macro].add(target)
    # Index identifiers, not substrings. A use of "i" must not cause
    # every optional header containing the letter i to be reparsed.
    from cpp_navigation import source_names
    candidates=defaultdict(list)
    for macro,files in choices.items():
        symbols=set()
        for p in files:
            try:
                if p in overlays:symbols.update(re.findall(r'[^\W\d]\w*',overlays[p]))
                else:symbols.update(source_names(p,p.stat().st_mtime_ns))
            except (OSError,UnicodeError):continue
        for name in symbols:candidates[name].append((macro,files))
    return candidates

def alternatives(project,u,start,word):
    """Require a real semantic binding to the newly visible header at this precise use."""
    import cpp_header_index as headers
    if getattr(u,'header_parent',None) or getattr(u,'header_verified',False):return []
    if not getattr(u,'source_index',None) or not word.isidentifier():return []
    env=headers.profile(u)
    if env.build or env.origin!='source':return []
    headers.table(project,u,True)
    if getattr(u,'header_failed',True):return []
    overlays=headers.overlays_for(project,u)
    if not hasattr(u,'branch_choices'):
        u.branch_choices=options(u,env,overlays)
        u.branch_links={}
    pos=position(u.tree,start)
    query=(pos['line'],pos['character'],word)
    matches={}
    # An unknown feature can guard the use itself, not just a header.
    # Keep these hypothetical bindings isolated from normal name lookup.
    candidates=dict(u.branch_choices.get(word,()))
    for a,b,macro in u.branch_regions:
        if a<=start<b:candidates[macro]=None
    for macro,files in candidates.items():
        if macro not in u.branch_links or (not getattr(project,'immutable',False) and not headers.valid(u.branch_links[macro][0])):
            modified=replace(env,flags=(*env.flags,'/D'+macro+'=1'))
            # No persistent cache or global symbol changes for a hypothetical configuration.
            data=headers.build(Path(u.path),u.tree.text,modified,overlays,None,None)
            if not data or not headers.valid(data['inputs']):continue
            u.branch_links[macro]=(data['inputs'],{(l,c,w):(Path(p),dl,dc) for l,c,w,p,dl,dc,*_ in data['links']})
        hit=u.branch_links[macro][1].get(query)
        if not hit or (files is not None and hit[0] not in files):continue
        p,l,c=hit
        doc=overlays[p] if p in overlays else read(p,revision(p))
        lines=doc.split('\n')
        if l>=len(lines) or not lines[l].encode('utf-16-le')[2*c:].decode('utf-16-le').startswith(word):continue
        if hit in matches:
            matches[hit]['kwonCondition']+=' || '+macro+'=1'
        else:
            matches[hit]=dict(location(p,l,c,word),kwonCondition=macro+'=1')
    return list(matches.values())
