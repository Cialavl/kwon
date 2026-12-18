"""Header-name navigation and source-checked Clang bindings for mixed import/include files."""
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path
from time import monotonic
import ctypes,os,re,sys
from cpp_build_context import revision
from cpp_environment import environment,find_header
from cpp_navigation import MODULE_LINE,path_key
from cpp_saved_links import location
from cpp_symbols import position
from cpp_clang_api import runtime,LLVM
import cpp_workspace_cache as cache
import cpp_constructors
import cpp_build_activity as activity

INCLUDE=re.compile(r'[ \t]*(?:#[ \t]*include\b|(?:export\s+)?import\b)[ \t]*(?:"([^"\r\n]+)"|<([^>\r\n]+)>)')
POOL=ThreadPoolExecutor(max_workers=1,thread_name_prefix='kwon-headers')
def profile(u):
    return getattr(u,'compile_profile',None) or environment(Path(u.path))

def include_at(u,pos):
    text=u.tree.text
    a=text.rfind('\n',0,pos)+1
    m=INCLUDE.match(text,a)
    if not m or pos<m.start(1 if m[1] else 2)-1 or pos>m.end():return None
    token=m[1] or m[2]
    file=Path(u.path)
    rel=Path(token)
    if rel.drive.startswith('\\\\'):return []
    env=profile(u)
    target,_=find_header(file,rel,bool(m[1]),env)
    if target:return [location(target,0,0,'')]
    index=getattr(u,'source_index',None)
    if index:
        choices=index.choices(rel)
        return [location(p,0,0,'') for p in choices if p.is_file()]
    return []

def valid(inputs):
    return all(revision(Path(path))==(tuple(st) if st is not None else None) for path,st in inputs)

def annotate(tu,ci,extent=None):
    tokens=ctypes.POINTER(ci.Token)()
    size=ctypes.c_uint()
    api=ci.conf.lib
    api.clang_tokenize(tu,extent if extent is not None else tu.cursor.extent,ctypes.byref(tokens),ctypes.byref(size))
    try:
        cursors=(ci.Cursor*size.value)()
        api.clang_annotateTokens(tu,tokens,size.value,cursors)
        for i in range(size.value):
            tok=tokens[i]
            tok._tu=tu
            if tok.kind==ci.TokenKind.IDENTIFIER:
                cursor=cursors[i]
                cursor._tu=tu
                yield tok,cursor
    finally:
        api.clang_disposeTokens(tu,tokens,size.value)

def point(row,col,word):
    head=row.encode()[:col-1].decode('utf8','replace')
    if row[len(head):len(head)+len(word)]==word:return len(head.encode('utf-16-le'))//2

KINDS={2:'struct',3:'struct',4:'class',5:'enum',6:'property',7:'enumMember',8:'function',
       9:'variable',10:'parameter',20:'type',21:'method',22:'namespace',24:'method',
       30:'function',31:'class',36:'type',501:'macro'}


def skipped_lines(tu,ci):
    """Physical lines excluded by the preprocessor, including nested disabled arms."""
    class Ranges(ctypes.Structure):
        _fields_=[('count',ctypes.c_uint),('ranges',ctypes.POINTER(ci.SourceRange))]
    lib=ci.conf.lib
    read=lib.clang_getAllSkippedRanges
    read.argtypes=[ci.TranslationUnit]
    read.restype=ctypes.POINTER(Ranges)
    release=lib.clang_disposeSourceRangeList
    release.argtypes=[ctypes.POINTER(Ranges)]
    release.restype=None
    data=read(tu)
    disabled={}
    if data:
        try:
            for i in range(data.contents.count):
                r=data.contents.ranges[i]
                start,end=r.start,r.end
                if start.file and start.line<end.line:
                    # Later includes may skip the whole include guard. Only the
                    # primary spelling of this header describes its first parse.
                    if start!=ci.SourceLocation.from_offset(tu,start.file,start.offset):continue
                    p=Path(start.file.name)
                    disabled.setdefault(p,set()).update(range(start.line,end.line-1))
        finally:release(data)
    return disabled

def compiler_args(path,env,sandbox=None):
    # Only use explicit preprocessing data. Do not forward compiler plugins,
    # response files, commands or custom executable paths from a workspace.
    version={'201402L':'14','201703L':'17','202002L':'20'}.get(env.language,'23')
    compat=env.msc[:2]+'.'+env.msc[2:]
    args=['-x','c++','-std=c++'+version,'-fms-compatibility-version='+compat,'-fms-extensions',
          '-w','-ferror-limit=60','-resource-dir='+str(LLVM/'lib/clang/23'),'-D_MT']
    if sandbox:
        if env.system or env.build or env.origin!='isolated':raise ValueError('Unexpected compiler context')
        args=['-x','c++','-std=c++'+version,'--target=x86_64-pc-windows-msvc',
              '-fms-compatibility-version='+compat,'-fms-extensions','-w','-ferror-limit=0',
              '-nostdinc','-nostdinc++','-nobuiltininc','-ivfsoverlay',str(sandbox.overlay)]
    elif env.msvc_stl:
        args.append('-nostdinc' if not env.system else '-nostdlibinc')
        target={'x86':'i686','x64':'x86_64','arm64':'aarch64','arm':'armv7'}[env.arch]
        args.append('--target='+target+'-pc-windows-msvc')
        if env.arch in ('x64','x86'):
            args.extend({'avx':['-mavx'],'avx2':['-mavx2','-mfma','-mf16c'],
                         'sse2':['-msse2']}.get(env.isa,()))
    args.extend('-'+v[1:] for v in env.flags if v[:2] in ('/D','/U'))
    args.extend('-I'+str(d) for d in (*env.includes,*env.system) if not d.drive.startswith('\\'))
    for name in env.forced:
        header,_=find_header(path,Path(name),True,env)
        if header:args.extend(['-include',str(header)])
    return args

def build(path,text,env,overlays,context,key,watch=(),*,sandbox=None,source=None,want_tree=False):
    entry=None if overlays or key is None else cache.links(context,path,key)
    if entry and valid(entry['inputs']):return entry
    _,ci,index=runtime()
    main=source or path
    args=compiler_args(main,env,sandbox)
    def blank(m):
        return re.sub(r'[^\r\n]',' ',m[0])
    code=text
    if main==path:
        code=MODULE_LINE.sub(blank,text)
        code=re.sub(r'(?m)^[ \t]*module[ \t]*;',blank,code)
        code=re.sub(r'(?m)^[ \t]*(?:export\s+)?import[ \t]*([<"][^>"\r\n]+[>"])[ \t]*;',r'#include \1',code)
    buffers=[(str(path),code),*((str(f),s) for f,s in overlays.items())]
    try:
        tu=index.parse(str(main),args=args,unsaved_files=buffers,options=513)
    except ci.TranslationUnitLoadError:return {}
    events=list(tu.get_includes())
    paths={Path(os.path.abspath(str(h.include))) for h in events if h.include}
    if sandbox and not paths.issubset(sandbox.allowed):raise ValueError('Header outside project')
    extent=None
    instances=None
    file=None
    if main!=path:
        if path not in paths:return {}
        file=tu.get_file(str(path))
        visits=sum(activity.physical(h.include.name)==path for h in events if h.include)
        if not activity.single_view(tu,ci,file,visits):
            from cpp_branch_instances import instances as all_views
            instances=all_views(tu,ci,{path:visits}).get(path)
            if not instances:return {}
        extent=ci.SourceRange.from_locations(ci.SourceLocation.from_offset(tu,file,0),
                    ci.SourceLocation.from_offset(tu,file,len(text.encode('utf-8'))))
        paths.add(main)
    stamps=[(p,revision(p)) for p in sorted(paths) if not p.drive.startswith('\\\\')]
    stamps.extend(watch)
    docs={path:text.split('\n'),**{p:s.split('\n') for p,s in overlays.items()}}
    allowed=paths|{path}
    links=[]
    constructors=[]
    types={}
    declarations={}
    physical_includes={}
    if sandbox or env.build:
        for h in events:
            if h.source and Path(h.source.name)==path and h.include:
                physical_includes[h.location.line-1]=Path(h.include.name)
    for tok,cursor in annotate(tu,ci,extent):
        if sandbox and (1<=cursor._kind_id<=39 or cursor._kind_id==501):
            point_at=cursor.location
            if (point_at.file and Path(point_at.file.name)==path and
                 point_at.line==tok.location.line and point_at.column==tok.location.column
                 and cursor.spelling==tok.spelling):
                row=point_at.line-1
                col=point(docs[path][row],point_at.column,tok.spelling)
                if col is not None:
                    declarations[row,col,tok.spelling]=cursor._kind_id
                    if cursor._kind_id in (6,8,9,10,20,21,30,36):
                        types[row,col,tok.spelling]=cursor.type.spelling
            continue
        if cursor._kind_id==9 and tok.spelling==cursor.spelling:
            selected=cpp_constructors.selected(cursor,docs,allowed)
            if selected:
                constructors.append((tok.location.line,tok.location.column,tok.spelling,*selected))
        ref=cursor.referenced
        if main!=path and env.build and not sandbox:
            # An annotation may describe only the type in T(...), or leave a
            # dependent expression blank although a selected member exists.
            # Rebuild the spelling position. tok.location can point at the
            # enclosing macro invocation instead of the argument under F12.
            mismatch=not ref or ref.spelling!=tok.spelling or ref._kind_id==49
            if mismatch or ref._kind_id in (2,3,4,20,31,32,36):
                at=tok.location
                spelling=ci.SourceLocation.from_position(tu,file,at.line,at.column)
                selected=ci.Cursor.from_location(tu,spelling)
                choice=selected.referenced
                if choice and choice._kind_id!=49 and selected._kind_id>40 and selected._kind_id!=501:
                    if choice.spelling==tok.spelling and (mismatch or choice._kind_id==24):
                        cursor,ref=selected,choice
        # Imports omitted from the header view can leave argument types dependent.
        # Follow the unique visible declaration only, never pick one of several.
        if ref and ref._kind_id==49:
            if ci.conf.lib.clang_getNumOverloadedDecls(ref)!=1:continue
            ref=ci.conf.lib.clang_getOverloadedDecl(ref,0)
        if not ref or not ref.location.file:continue
        # Do not override navigation from an actual declaration. The fast
        # parser may itself confuse a call with a function declaration.
        if cursor._kind_id in range(1,41) or cursor._kind_id==501:continue
        if ref._kind_id in (2,3,4,5,31,32) and not ref.is_definition():
            body=ref.get_definition()
            if body and body.location.file and body.spelling==ref.spelling and ref.get_usr() and body.get_usr()==ref.get_usr():
                ref=body
        dest=Path(os.path.abspath(str(ref.location.file)))
        if dest not in allowed or dest.drive.startswith('\\\\'):continue
        word=tok.spelling
        if dest not in docs:
            raw=overlays[dest] if dest in overlays else dest.read_text(encoding='utf-8-sig',errors='replace')
            docs[dest]=raw.split('\n')
        l,c=tok.location.line-1,tok.location.column
        dl,dc=ref.location.line-1,ref.location.column
        if not (0<=l<len(docs[path]) and 0<=dl<len(docs[dest])):continue
        x=point(docs[path][l],c,word)
        y=point(docs[dest][dl],dc,word)
        if x is None or y is None or (dest==path and (l,x)==(dl,y)):continue
        if not word.isidentifier():continue
        if re.match(r'\w',docs[dest][dl].encode('utf8')[dc-1+len(word.encode('utf8')):].decode('utf8')):continue
        if sandbox and ref._kind_id in (2,3,4,5,6,8,9,10,20,21,30,31,32,36):
            spelling=cursor.type.spelling or ref.type.spelling
            if spelling:types[l,x,word]=spelling
        links.append((l,x,word,str(dest),dl,y,KINDS.get(ref._kind_id),ref.displayname))
    result=dict(inputs=stamps,links=links,constructors=constructors,active=list(map(str,paths)))
    if env.build and code==text and not any(d.severity>=3 for d in tu.diagnostics):
        if instances:
            views=[activity.disabled_lines(v) for v in instances]
            excluded=set.intersection(*views)
            result['inactive']=[(l,l+1) for l in sorted(excluded)]
            result['varying']=sorted(set.union(*views)-excluded)
            result['visits']=len(views)
            from cpp_expansion_links import collect
            result['resolved']=collect(tu,ci,path,events,views,links,docs,allowed,point)
            # An include token can itself resolve differently on each visit.
            result['physical']=[]
        else:
            result['inactive']=activity.skipped(tu,ci,file or tu.get_file(str(path)))
            result['physical']=[(k,str(v)) for k,v in physical_includes.items()]
        if want_tree and not sandbox:
            from cpp_context_tree import extract
            result['syntax']=extract(tu,path,main,text,events)
    if sandbox:
        result.update(types=types,declarations=declarations,includes=physical_includes,excluded=skipped_lines(tu,ci),
                      errors=sum(d.severity>=3 for d in tu.diagnostics))
    if key is not None and not overlays and valid(stamps) and not any(d.severity>=3 for d in tu.diagnostics):
        cache.remember(context,path,key,result)
    return result

def materialize(u,task):
    try:data=task.result()
    except Exception as exc:
        print('Header index:',exc,file=sys.stderr)
        data={}
    if task is not getattr(u,'header_task',None):return
    if data and not valid(data['inputs']):data={}
    u.header_links={(l,c,w):(Path(p),dl,dc,kind,label) for l,c,w,p,dl,dc,kind,label in data.get('links',())}
    u.header_constructors={(l,c,w):(p,dl,dc,name) for l,c,w,p,dl,dc,name in data.get('constructors',())}
    u.header_inputs=data.get('inputs',())
    u.header_active=tuple(map(Path,data.get('active',())))
    u.header_inactive=activity.disabled_lines(data.get('inactive',()))
    u.header_varying=set(data.get('varying',()))
    u.header_visits=data.get('visits',1)
    u.header_verified='inactive' in data
    if u.header_verified and data.get('syntax'):
        from cpp_context_tree import activate
        activate(u,data['syntax'])
    u.header_includes=dict(data.get('physical',()))
    u.header_resolved={}
    for row,col,word,targets in data.get('resolved',()):
        u.header_resolved.setdefault(row,[]).append((col,word,targets))
    u.__dict__.pop('include_index',None)
    u.__dict__.pop('include_names',None)
    u.__dict__.pop('branch_choices',None)
    u.__dict__.pop('branch_links',None)
    u.header_failed=not data
    u.header_check=monotonic()+(0.75 if not data else 2)


def eligible(u):
    if getattr(u,'header_parent',None):return True
    if (u.tree.external_headers or u.tree.headers or getattr(u.tree,'include_watch',None)
            or getattr(getattr(u,'compile_profile',None),'forced',())):return True
    # An isolated header can contain an entire macro API without any include.
    # Cache only the test on the immutable text of this particular unit.
    if not hasattr(u,'has_local_directives'):
        u.has_local_directives=bool(re.search(r'(?m)^[ \t]*#[ \t]*(?:include|define|if|ifdef|ifndef)\b',u.tree.text))
    return u.has_local_directives


def overlays_for(project,u):
    return {Path(other.path):other.tree.text for k,other in project.index.units.items()
              if k in project.versions and other is not u and Path(other.path).suffix.lower() in
              ('.h','.hpp','.inl','.hh','.hxx','.inc','.ipp','.tpp','')}


def table(project,u,wait=False,constructors=False):
    if getattr(u,'header_variants',()) and getattr(u,'variant_views',None):
        # A single inferred profile cannot replace separately verified target
        # ASTs. This path also serves tokens, constructors and background polls.
        return u.variant_links
    if not constructors and not eligible(u):return {}
    frozen=getattr(project,'immutable',False)
    if frozen and hasattr(u,'header_links') and not u.header_failed:return u.header_links
    parent=getattr(u,'header_parent',None)
    env=parent[1] if parent else profile(u)
    overlays=overlays_for(project,u)
    source=None
    if parent:
        source=parent[0]
        opened=project.index.units.get(path_key(source))
        if opened and path_key(source) in project.versions:overlays[source]=opened.tree.text
    watch=tuple(getattr(u.tree,'include_watch',{}).items())
    token=(env,source,watch,tuple((f,cache.digest(s)) for f,s in overlays.items()))
    fresh=getattr(u,'header_token',None)==token
    if fresh and hasattr(u,'header_links'):
        # The workspace refresh already checks the include watch list for a direct request.
        if monotonic()<u.header_check and (not wait or u.header_failed or getattr(u,'source_index',None)):return u.header_links
        u.header_check=monotonic()+2
        if not u.header_failed and valid(u.header_inputs):return u.header_links
        fresh=False
    if not fresh:
        if getattr(u.tree,'editor_frontend',None)=='libclang':u.tree=u.binding_tree
        u.header_token=token
        u.__dict__.pop('header_links',None)
        u.__dict__.pop('header_constructors',None)
        u.header_inactive=set()
        u.header_varying=set()
        u.header_visits=1
        u.header_verified=False
        u.header_includes={}
        previous=getattr(u,'header_task',None)
        if previous:previous.cancel()
        want_tree=bool(env.build and u.binding_tree.diagnostics and not u.module and not u.imports)
        key=cache.digest('clang-headers-13'+repr((source,env,want_tree))+u.tree.text)
        context=repr(project.index.local_scopes.get(u))+repr(env)
        u.header_task=POOL.submit(build,Path(u.path),u.tree.text,env,overlays,context,key,watch,source=source,want_tree=want_tree)
    if wait or u.header_task.done():
        materialize(u,u.header_task)
        return u.header_links
    return {}

def lookup(project,u,start,word):
    pos=position(u.tree,start)
    item=table(project,u,True).get((pos['line'],pos['character'],word))
    if not item:return
    p,l,c,kind,label=item
    other=project.index.units.get(path_key(p))
    try:
        if other:
            begin=other.tree.starts[l]
            end=other.tree.starts[l+1] if l+1<len(other.tree.starts) else len(other.tree.text)
            row=other.tree.text[begin:end]
        else:
            row=lines(p,revision(p))[l]
        if row.encode('utf-16-le')[2*c:].decode('utf-16-le').startswith(word):
            return location(p,l,c,word),label
    except (OSError,IndexError,UnicodeError):pass

@lru_cache(maxsize=64)
def lines(p,stamp):
    return p.read_text(encoding='utf-8-sig',errors='replace').split('\n')


def refine_annotations(project,u):
    """Retry syntax diagnostics using ABI macros witnessed at these exact sites."""
    if not u.binding_tree.diagnostics or not getattr(u,'header_links',None):return False
    if getattr(u,'annotation_task',None) is u.header_task:return False
    from cpp23_syntax import adapted
    from cpp_ast import ParseError
    from cpp23_projection import editor_projection
    u.annotation_task=u.header_task
    macros={}
    for (line,col,word),(file,row,_,kind,_) in u.header_links.items():
        if kind!='macro':continue
        other=project.index.units.get(path_key(file))
        try:
            body=other.tree.text.split('\n')[row] if other else lines(file,revision(file))[row]
        except (OSError,IndexError,UnicodeError):
            continue
        m=re.fullmatch(r'\s*#\s*define\s+'+re.escape(word)+
                       r'\s+(_{1,2}(?:cdecl|stdcall|fastcall|vectorcall|thiscall))\s*',body)
        if m:
            macros.setdefault(word,('CallingConventionSpecifier',m[1],str(file),row+1,set()))[-1].add((line,col))
    if not macros:return False
    env=profile(u)
    try:
        retry=adapted(project.parser,u.path,u.tree.text,env,macros)
        if len(retry.diagnostics)>=len(u.binding_tree.diagnostics):return False
        retry=editor_projection(project.parser,retry,env)
    except (ValueError,ParseError):
        return False
    # The ABI retry belongs to the binding index. Preserve a previously
    # verified editor view for the same text, parent and build route.
    editor=u.tree if u.tree is not u.binding_tree else None
    keep={k:v for k,v in vars(u).items() if k.startswith('header_') or k in (
        'annotation_task','compile_profile','build_route','branch_prepared','source_index')}
    path=u.path
    vars(u).clear()
    u.__init__(retry,path)
    vars(u).update(keep)
    if editor is not None:u.tree=editor
    return True
