"""Read a deliberately small, literal subset of CMake, without running CMake."""
from collections import defaultdict
from functools import lru_cache
import os,re
from pathlib import Path
from cpp_include_paths import revision

TOKEN=re.compile(r'#\[(?P<eq>=*)\[.*?\](?P=eq)\]|#[^\n]*|"(?:\\.|[^"\\])*"|[()]|[^\s()#"]+',re.S)
VAR=re.compile(r'\$\{(\w+)\}')
TARGETS={'add_library','add_executable','target_sources'}
SCOPES={'PUBLIC','INTERFACE','PRIVATE','SYSTEM','BEFORE','AFTER'}
OPTIONS={'include_directories','add_compile_definitions','add_definitions',
         'target_include_directories','target_compile_definitions','target_link_libraries','target_compile_features'}

def commands(text):
    """Only unconditional commands. Do not merge competing if/else branches."""
    depth=skip=0
    previous=''
    for m in TOKEN.finditer(text):
        arg=m[0]
        if arg.startswith('#'):continue
        if arg=='(':
            if not depth:name=previous.lower();args=[]
            depth+=1
        elif arg==')' and depth:
            depth-=1
            if depth:continue
            if name in ('function','macro','if','foreach','while','block'):skip+=1
            elif name in ('endfunction','endmacro','endif','endforeach','endwhile','endblock'):skip=max(skip-1,0)
            elif not skip and args:yield name,args
        elif depth:args.append(arg.strip('"'))
        else:previous=arg

def local(root,base,arg):
    if not arg or '$' in arg or arg.startswith(('//','\\\\')) or any(c in arg for c in '\n\r\0'):return
    p=Path(os.path.abspath(base/arg))
    if p.is_relative_to(root) and p.resolve().is_relative_to(root):return p

@lru_cache(maxsize=512)
def read(root,path,stamp):
    folder=path.parent
    vars={'PROJECT_SOURCE_DIR':str(root),'CMAKE_SOURCE_DIR':str(root),
          'CMAKE_CURRENT_SOURCE_DIR':str(folder),'CMAKE_CURRENT_LIST_DIR':str(folder)}
    owners=defaultdict(set)
    options=defaultdict(list)
    if not stamp:return owners,options
    text=path.read_text(encoding='utf-8-sig',errors='replace')
    for name,raw in commands(text):
        if name not in TARGETS|OPTIONS|{'set'}:continue
        args=[]
        for token in raw:
            value=VAR.sub(lambda m:vars.get(m[1],m[0]),token)
            match=re.fullmatch(r'\$<BUILD_INTERFACE:([^<>]+)>',value)
            if match:value=match[1]
            args.extend(x for x in value.split(';') if x)
        if not args:continue
        if name=='set':
            if 'CACHE' not in args and 'PARENT_SCOPE' not in args:
                vars[args[0]]=';'.join(args[1:])
                if args[0]=='CMAKE_CXX_STANDARD' and len(args)==2:
                    options[''].append(('standard',args[1],''))
            continue
        if name in TARGETS:
            for arg in args[1:]:
                if Path(arg).suffix.lower() in ('.cpp','.cxx','.cc','.ixx','.cppm','.mpp','.ccm','.cxxm','.hpp','.h','.hh','.hxx'):
                    p=local(root,folder,arg)
                    if p:owners[p].add(args[0])
            continue
        target=args.pop(0) if name.startswith('target_') else ''
        visibility=''
        for arg in args:
            if arg in SCOPES:
                if arg in ('PUBLIC','PRIVATE','INTERFACE'):visibility=arg
                continue
            if '$' in arg:continue
            if name.endswith('include_directories'):
                p=local(root,folder,arg)
                if p:options[target].append(('include',p,visibility))
            elif name.endswith('definitions'):
                if name=='add_definitions' and not arg.startswith(('-D','/D')):continue
                flag=re.sub(r'^[-/]D','',arg)
                if re.fullmatch(r'[A-Za-z_]\w*(?:=[^\s;]+)?',flag):
                    options[target].append(('define','/D'+flag,visibility))
            elif name=='target_link_libraries':
                options[target].append(('link',arg,visibility))
            elif name=='target_compile_features' and arg.startswith('cxx_std_'):
                options[target].append(('standard',arg[8:],visibility))
    return owners,options

def language_hint(root,text,watch):
    """A literal default in an included CMake module is weaker than any target setting."""
    standards=set()
    for name,args in commands(text):
        if name!='include' or not args:continue
        p=local(root,root,args[0].replace('${CMAKE_CURRENT_SOURCE_DIR}',str(root)))
        if not p or p.suffix.lower()!='.cmake':continue
        watch[p]=stamp=revision(p)
        if not stamp or stamp[1]>1024*1024:continue
        body=p.read_text(encoding='utf-8-sig',errors='replace')
        # A default guarded by an unset opt-out switch may be inferred.
        # Do not collapse conflicting alternatives into a single standard.
        default=re.compile(r'(?im)^[ \t]*if\s*\(\s*NOT\s+(\w*SKIP_CMAKE_CXX_STANDARD)\s*\)\s*$'
                           r'((?:(?!^[ \t]*(?:if|else|elseif|endif)\s*\()[\s\S])*?)^[ \t]*endif\s*\(\s*\)')
        def unwrap(m):
            if re.search(r'\b'+re.escape(m[1])+r'\b',text):return m[0]
            return m[2]
        for cmd,values in commands(default.sub(unwrap,body)):
            if cmd!='set' and not cmd.endswith('_update'):continue
            if len(values)==2 and values[0]=='CMAKE_CXX_STANDARD':standards.add(values[1])
    if len(standards)==1:
        return {'14':'201402L','17':'201703L','20':'202002L','23':'202302L'}.get(standards.pop())

def settings(root,path,files,preferred=''):
    targets=set()
    table=defaultdict(list)
    for manifest,stamp in files:
        try:owners,options=read(root,manifest,stamp)
        except (OSError,ValueError):continue
        targets.update(owners.get(path,()))
        for key,values in options.items():table[key].extend(values)
    target=preferred if preferred and preferred in targets else next(iter(targets)) if len(targets)==1 else None
    seen=set()
    dirs,flags=[],[]
    standard=None
    def visit(key,linked=False):
        nonlocal standard
        if key in seen:return
        seen.add(key)
        for op,v,scope in table.get(key,()):
            if linked and scope=='PRIVATE' or not linked and scope=='INTERFACE':continue
            if op=='include':dirs.append(v)
            if op=='define':flags.append(v)
            if op=='standard':standard={'14':'201402L','17':'201703L','20':'202002L','23':'202302L'}.get(v,standard)
            if op=='link':visit(v,True)
    visit('')
    if target:visit(target)
    return tuple(dict.fromkeys(dirs)),tuple(flags),standard
