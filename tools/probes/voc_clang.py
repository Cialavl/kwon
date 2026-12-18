"""Opt-in secondary index for Ninja projects that import MSVC modules.

Clang cannot read MSVC BMIs. Project module declarations into private header
copies, retaining physical source lines and columns. Never execute a command
from the build manifest. Only export destinations verified against source text.
"""
from collections import Counter
from concurrent.futures import ProcessPoolExecutor,as_completed
import argparse
import ctypes
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re
import time
import traceback

from cpp_clang_api import LLVM,runtime
from cpp_environment import database,environment,project_sources
from cpp_inactive import active_branch
from msvc_frontend import SDK,TOOLS
from voc_f12 import OUT,ROOT,sources,relative

VC = TOOLS/'14.52.37025'
CACHE = OUT/'bindings'
UNITS = OUT/'interfaces'
MODULE = re.compile(r'(?m)^[ \t]*(?:(export)\s+)?(import|module)[ \t]*([\w.:]*)[ \t]*;')
EXPORT = re.compile(r'(?m)^([ \t]*)export(?=\s)')
INCLUDE = re.compile(r'(?m)^\s*#\s*include\s*<([^>]+)>')
BUILTINS = {'types':'torch/types.h','torch':'torch/torch.h','script':'torch/script.h',
            'prefix':'torch/csrc/inductor/cpp_prefix.h'}
PCH = ('torch','script','types','prefix')
dlls = ci = idx = None


def init():
    global dlls,ci,idx,providers,files,modules
    dlls,ci,idx = runtime()
    providers = json.loads((UNITS/'modules.json').read_bytes())
    files = {Path(info['copy']):Path(info['file']) for info in providers.values()}
    modules = {Path(info['file']):m for m,info in providers.items()}


def arguments():
    paths = {p for f in project_sources() for p in environment(f).includes
             if (p/'torch/types.h').is_file() or (p/'torch/script.h').is_file()}
    return ['-x','c++','-std=c++23','-fms-compatibility-version=19.52','-fms-extensions',
            '-ferror-limit=60','-w','-resource-dir='+str(LLVM/'lib/clang/23'),
            '-DNOMINMAX','-D_MT','-DNDEBUG','-D_CRT_SECURE_NO_WARNINGS']+[
                '-I'+str(p) for p in [ROOT,*sorted(paths),VC/'include',
                                     *(SDK/n for n in ('ucrt','shared','um','winrt','cppwinrt'))]]


def project(text,catalog):
    names = []
    current = ''
    def replace(match):
        nonlocal current
        export,op,name = match.groups()
        if op=='module':
            current = name.partition(':')[0]
            if export or not name or name.startswith(':'):
                return ''
        if name.startswith(':'):
            name = current+name
        names.append(name)
        return '#include "'+catalog[name]['copy']+'"' if name in catalog else ''
    code = EXPORT.sub(r'\1      ',MODULE.sub(replace,text))
    return code,names


@lru_cache(maxsize=4096)
def source(file):
    return file.read_text(encoding='utf-8-sig',errors='replace')


@lru_cache(maxsize=3000)
def physical(file):
    return source(file).split('\n')


def write(path,text):
    if not path.exists() or path.read_text(encoding='utf-8')!=text:
        path.write_text(text,encoding='utf-8',newline='\n')


def prepare(detailed=False):
    UNITS.mkdir(parents=True,exist_ok=True)
    CACHE.mkdir(parents=True,exist_ok=True)
    catalog = {}
    from ifc_bindings import original
    from cpp_ast import Parser
    from semantic_server import Project
    with Parser() as parser:
        session = Project(parser,'original')
        # The live project attaches current, verified SDK modules lazily.
        session.attach_library({p.stem for p,state in session.library_files().items() if state})
        inputs = [p for p in project_sources() if p.suffix in ('.ixx','.cppm') and p.is_file()]
        for name,unit in (session.bind.g.units.items() if session.bind.g else ()):
            if name!='std':
                file = original(unit)
                if file.is_file() and file.suffix=='.cppm':
                    inputs.append(file)
    for file in dict.fromkeys(inputs):
        for export,op,name in MODULE.findall(source(file)):
            if export and op=='module':
                copy = UNITS/(name.replace(':','-')+'.hpp')
                catalog[name] = dict(file=str(file),copy=copy.as_posix())
    for info in catalog.values():
        file = Path(info['file'])
        text = source(file)
        code,info['imports'] = project(text,catalog)
        info['includes'] = INCLUDE.findall(text)
        write(Path(info['copy']),'#pragma once\n'+code)
    write(UNITS/'modules.json',json.dumps(catalog,ensure_ascii=False))
    init()
    std = '\n'.join(line for line in source(VC/'modules/std.ixx').splitlines() if line.startswith('#include <'))
    args = arguments()
    for name in ('std',*PCH):
        header = OUT/(name+'.hpp')
        pch = OUT/(name+('.pp' if detailed else '')+'.pch')
        write(header,std+'\n'+('#include <'+BUILTINS[name]+'>\n' if name!='std' else ''))
        if not pch.exists() or header.stat().st_mtime_ns>pch.stat().st_mtime_ns:
            tu = idx.parse(str(header),args=['-x','c++-header',*args[2:]],options=16|int(detailed))
            errors = [str(d) for d in tu.diagnostics if d.severity>=3]
            if errors:
                raise ValueError(errors[:4])
            tu.save(str(pch))
    write(UNITS/'options.json',json.dumps(args))
    print('providers',len(catalog),flush=True)


def dependencies(text,imports):
    seen = set()
    headers = set(INCLUDE.findall(text))
    todo = list(imports)
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        seen.add(name)
        if name in providers:
            item = providers[name]
            todo.extend(item['imports'])
            headers.update(item['includes'])
    return seen,headers


def line_at(file,line):
    rows = physical(file)
    return rows[line-1] if 1<=line<=len(rows) else ''


def utf16(line,column,word):
    data = line.encode('utf-8')
    pos = column-1
    if pos<0 or not data.startswith(word.encode('utf-8'),pos):
        return None
    tail = data[pos+len(word.encode('utf-8')):]
    if re.match(rb'\w',tail):
        return None
    return len(data[:pos].decode('utf8').encode('utf-16-le'))//2


@lru_cache(maxsize=1)
def standard_namespace():
    path = VC/'include/yvals_core.h'
    for i,line in enumerate(physical(path)):
        if re.match(r'^\s*namespace std\s*\{',line):
            return path,i,line.index('std')


def destination(ref,word,expansions):
    loc = ref.location
    if not loc.file:
        return
    file = Path(str(loc.file))
    line = loc.line
    if file in files:
        file = files[file]
        line -= 1
    if not file.is_absolute() or file.drive.startswith('\\\\'):
        return
    try:
        row = line_at(file,line)
    except OSError:
        return
    col = utf16(row,loc.column,word)
    if col is None:
        # For a macro argument, prefer the real spelling over the expansion
        # site. In particular APIs can be declared as DECLARE(ret,name,args).
        physical_file = ci.c_object_p()
        line_no,col_no = ctypes.c_uint(),ctypes.c_uint()
        ci.conf.lib.clang_getSpellingLocation(loc,ctypes.byref(physical_file),
                                              ctypes.byref(line_no),ctypes.byref(col_no),None)
        if physical_file:
            original = Path(str(ci.File(physical_file)))
            offset = line_no.value-int(original in files)
            original = files.get(original,original)
            if original.is_absolute() and not original.drive.startswith('\\\\') and original.is_file():
                spelled = utf16(line_at(original,offset),col_no.value,word)
                if spelled is not None:
                    return original,offset-1,spelled
        if word=='std' and ref.spelling=='std' and row.strip().startswith('_STD_BEGIN'):
            return standard_namespace()
        # A pasted token has no physical spelling. Only accept the expansion
        # location supplied by Clang when it names an actual macro invocation.
        if ref.spelling==word:
            macro = expansions.get((file,line,loc.column))
            if not macro:
                # In a PCH Clang returns the expansion point but does not
                # annotate the tokens of the included file a second time.
                prefix = row.encode()[:loc.column-1]
                match = re.match(r'([A-Z_][A-Z_0-9]+)\s*\(',row.encode()[len(prefix):].decode())
                if not match:
                    return
                macro = match[1]
            char = utf16(row,loc.column,macro)
            if char is not None:
                return file,line-1,char,macro
        return
    return file,line-1,col


def annotated(tu):
    # Annotate once per TU. Token.cursor would restart a traversal for every
    # identifier and becomes quadratic on large generated C++ bodies.
    tokens = ctypes.POINTER(ci.Token)()
    size = ctypes.c_uint()
    api = ci.conf.lib
    api.clang_tokenize(tu,tu.cursor.extent,ctypes.byref(tokens),ctypes.byref(size))
    try:
        cursors = (ci.Cursor*size.value)()
        api.clang_annotateTokens(tu,tokens,size.value,cursors)
        for i in range(size.value):
            tok = tokens[i]
            tok._tu = tu
            if tok.kind!=ci.TokenKind.IDENTIFIER:
                continue
            cur = cursors[i]
            cur._tu = tu
            yield tok,cur
    finally:
        api.clang_disposeTokens(tu,tokens,size.value)


def arch_flags(file):
    db = ROOT.parent/'build/voc-ninja/build.ninja'
    record = database(db,db.stat().st_mtime_ns).get(file)
    if record:
        for flag in record[0]:
            if flag.lower()=='/arch:avx2':
                return ['-mavx2','-mfma','-mf16c']
            if flag.lower()=='/arch:avx512':
                return ['-march=skylake-avx512']
    return []


def skipped(tu,file):
    class Ranges(ctypes.Structure):
        _fields_ = [('count',ctypes.c_uint),('ranges',ctypes.POINTER(ci.SourceRange))]
    lib = ci.conf.lib
    lib.clang_getSkippedRanges.restype = ctypes.POINTER(Ranges)
    data = lib.clang_getSkippedRanges(tu,tu.get_file(str(file)))
    if not data:
        return []
    try:
        return [[r.start.line,r.end.line] for r in data.contents.ranges[:data.contents.count]]
    finally:
        lib.clang_disposeSourceRangeList(data)


@lru_cache(maxsize=1)
def include_roots():
    return sorted({folder for p in project_sources() for folder in environment(p).includes})


def contexts(tu,file,code,args,disabled):
    yield tu,None
    starts = [0]+[m.end() for m in re.finditer('\n',code)]
    variants = {}
    for first,last in disabled:
        for line in range(first+1,min(last,len(starts)+1)):
            changes = active_branch(code,starts[line-1])
            if changes:
                variants.setdefault(changes,set()).add(line)
    for changes,lines in variants.items():
        # Keep the active view and the alternate view strictly disjoint.
        buf = list(code)
        for start,end,replacement in changes:
            buf[start:end] = replacement
        isolated = ''.join(buf)
        flags = []
        # Separate blocks using the same feature flag usually guard both the
        # include/import and the uses. Activate them in the same private view.
        for start,end,replacement in changes:
            expr = code[start:end].strip()
            if not re.fullmatch(r'#\s*ifn?def\s+\w+',expr):
                continue
            flag = expr.split()[-1]
            if not flag.startswith('_'):
                active = (replacement.strip().endswith('1')) != ('ifndef' in expr)
                flags += ['-U'+flag]
                if active:
                    flags += ['-D'+flag]
            for match in re.finditer(r'(?m)^[ \t]*'+re.escape(expr)+r'[ \t]*$',code):
                buf[match.start():match.end()] = replacement.strip().ljust(len(match[0]))
        alternate = idx.parse(str(file),args=args+flags,unsaved_files=[(str(file),''.join(buf))],options=513)
        if isolated!=''.join(buf) and any(d.severity>=3 for d in alternate.diagnostics):
            local = idx.parse(str(file),args=args,unsaved_files=[(str(file),isolated)],options=513)
            if len(local.diagnostics)<len(alternate.diagnostics):
                alternate = local
        yield alternate,lines


def instance_references(tu,file,selected,output,providers_only=None,observe=None):
    """CXIndexOpt_IndexImplicitTemplateInstantiations exposes dependent names
    missing from token annotation. Collect every distinct instantiated target.
    """
    class Entity(ctypes.Structure):
        _fields_ = [('kind',ctypes.c_int),('template',ctypes.c_int),('language',ctypes.c_int),
                    ('name',ctypes.c_char_p),('usr',ctypes.c_char_p),('cursor',ci.Cursor)]

    class Ref(ctypes.Structure):
        _fields_ = [('kind',ctypes.c_int),('cursor',ci.Cursor),('loc',ci.SourceLocation),
                    ('entity',ctypes.POINTER(Entity)),('parent',ctypes.POINTER(Entity)),
                    ('container',ctypes.POINTER(ci.Cursor))]

    lib = ci.conf.lib
    lib.clang_IndexAction_create.restype = ctypes.c_void_p
    lib.clang_indexLoc_getCXSourceLocation.restype = ci.SourceLocation
    lib.clang_indexLoc_getCXSourceLocation.argtypes = [ci.SourceLocation]
    lib.clang_Location_isFromMainFile.argtypes = [ci.SourceLocation]
    action = ctypes.c_void_p(lib.clang_IndexAction_create(idx))
    failures = []

    @ctypes.CFUNCTYPE(None,ctypes.c_void_p,ctypes.POINTER(Ref))
    def reference(user,ptr):
        try:
            r = ptr.contents
            loc = lib.clang_indexLoc_getCXSourceLocation(r.loc)
            main = providers_only is None
            if not r.entity or (main and not lib.clang_Location_isFromMainFile(loc)
                                and (not loc.file or Path(str(loc.file))!=file)):
                return
            entity = r.entity.contents
            if not entity.name or selected is not None and loc.line not in selected:
                return
            word = entity.name.decode('utf-8','replace')
            if not word.isidentifier():
                return
            if observe is not None:
                if word in observe.words and loc.file:
                    observe.record(tu,r,Path(str(loc.file)),loc.line,loc.column,word)
                return
            origin,line,column = file,loc.line,loc.column
            if providers_only is not None:
                if word not in providers_only or not loc.file:
                    return
                physical_path = Path(str(loc.file))
                origin = files.get(physical_path,physical_path)
                if ".." in origin.parts:origin=origin.resolve()
                line -= int(physical_path in files)
                if origin not in providers_only[word]:
                    return
            col = utf16(line_at(origin,line),column,word)
            if col is None and main:
                # A macro body can have many expansion sites. Only collect
                # references whose physical spelling is in this input file.
                physical = ci.c_object_p()
                ln,ch = ctypes.c_uint(),ctypes.c_uint()
                ref = r.cursor
                ref._tu = tu
                lib.clang_getSpellingLocation(ref.location,ctypes.byref(physical),ctypes.byref(ln),ctypes.byref(ch),None)
                if not physical or Path(str(ci.File(physical)))!=file:
                    return
                line = ln.value
                col = utf16(line_at(file,line),ch.value,word)
            if col is None:
                return
            cursor = entity.cursor
            cursor._tu = tu
            if providers_only is not None:
                # The outer function's range can be instantiated even when
                # the nested generic lambda still has a dependent parameter.
                site = range_predicates(origin).get((line-1,col,word))
                if site:
                    member = instantiated_member(cursor,site[2])
                    if member:
                        output.setdefault(origin,{}).setdefault(site,set()).add(member)
            target = destination(cursor,word,{})
            if target and target[:3]!=(origin,line-1,col):
                result = output if providers_only is None else output.setdefault(origin,{})
                result.setdefault((line-1,col,word),set()).add(target)
        except Exception as exc:
            if not failures:
                failures.append(exc)

    callbacks = (ctypes.c_void_p*8)()
    callbacks[7] = ctypes.cast(reference,ctypes.c_void_p)
    try:
        status = lib.clang_indexTranslationUnit(action,None,ctypes.byref(callbacks),
                                                ctypes.sizeof(callbacks),2|4,tu)
        if failures:
            raise failures[0]
        if status:
            raise RuntimeError('Clang indexing failed '+str(status))
    finally:
        lib.clang_IndexAction_dispose(action)


def processed(tu,file,code,args,disabled,instances):
    for view,selected in contexts(tu,file,code,args,disabled):
        if instances is not None:
            instance_references(view,file,selected,instances)
        for tok,cur in annotated(view):
            if selected is None or tok.location.line in selected:
                yield view,tok,cur


def default_view(tu,file,code,args):
    """Recover only missed references after an incomplete nested-class error.
    Preserve formal type and optionality. Never write into the header source.
    """
    changed = {}
    for diagnostic in tu.diagnostics:
        if not diagnostic.spelling.startswith('default member initializer for '):
            continue
        loc = diagnostic.location
        if not loc.file:
            continue
        header = Path(str(loc.file))
        if header not in files or not files[header].is_relative_to(ROOT):
            continue
        lines = changed.setdefault(header,source(header).split('\n'))
        lines[loc.line-1] = re.sub(
            r'\b([A-Za-z_]\w*)\s*&?\s+\w+\s*=\s*\{\s*\}(?=\s*[,)])',
            lambda m:m[0].split('=')[0]+'= ::kwon_default_arg<'+m[1]+'>()',lines[loc.line-1])
    if not changed:
        return None
    helper = str(OUT/'nested-default-argument.hpp')
    inputs = [(str(file),code),(helper,'template<class T> T kwon_default_arg();\n')]
    for header,lines in changed.items():
        if lines[0]!='#pragma once':
            return None
        inputs.append((str(header),'\n'.join(lines)))
    alt = idx.parse(str(file),args=[*args,'-include',helper],unsaved_files=inputs,options=513)
    if any(d.severity>=3 for d in alt.diagnostics):
        return None
    return alt


def recover_defaults(tu,file,code,args,paths,rows):
    alt = default_view(tu,file,code,args)
    if alt is None:
        return []
    known = {r[:3] for r in rows}
    recovered = []
    for token,cursor in annotated(alt):
        ref = cursor.referenced
        if not ref:
            continue
        word = token.spelling
        loc = token.location
        col = utf16(line_at(file,loc.line),loc.column,word)
        site = (loc.line-1,col,word)
        if col is None or site in known:
            continue
        target = destination(ref,word,{})
        if target and len(target)==3 and target!=(file,loc.line-1,col):
            path,line,at = target
            rows.append((*site,paths.setdefault(path,len(paths)),line,at))
            recovered.append(site)
    return recovered


PREDICATE = re.compile(
    r'\bstd::ranges::(?:any_of|all_of|none_of|find_if|find_if_not|count_if)\s*\(\s*'
    r'(?P<range>[\w:]+(?:\([\w.:>-]*\))?)\s*,\s*\[\s*\]\s*\(\s*(?P<auto>auto)\s+'
    r'(?P<arg>\w+)\s*\)\s*\{\s*return\s+(?P=arg)\.(?P<method>\w+)\(\s*\)\s*;\s*\}\s*\)')


@lru_cache(maxsize=512)
def range_predicates(file):
    sites = {}
    for i,line in enumerate(physical(file)):
        if 'ranges' not in line:
            continue
        for match in PREDICATE.finditer(line):
            if match['range'].isidentifier():
                def point(key):
                    return i,len(line[:match.start(key)].encode('utf-16-le'))//2,match[key]
                sites[point('range')] = point('method')
    return sites


def instantiated_member(cursor,name):
    ty = cursor.type.get_canonical()
    if not ty.spelling.startswith(('std::vector<','std::array<','std::deque<',
                                   'std::span<','std::list<','std::forward_list<')):
        return
    element = ty.get_template_argument_type(0).get_declaration()
    members = [m for m in element.get_children() if m.spelling==name]
    if len(members)!=1:
        return
    method = members[0]
    if (method.kind==ci.CursorKind.CXX_METHOD and method.access_specifier==ci.AccessSpecifier.PUBLIC
            and not list(method.get_arguments()) and not method.type.is_function_variadic()):
        return destination(method,name,{})


def recover_predicates(file,code,args,paths,rows):
    """Ask Clang to bind a unary by-value predicate on a concrete range.
    Limit the projection to direct two-argument calls without projections.
    Only copy the verified member site back, never any projected coordinates.
    """
    known = {row[:3] for row in rows}
    edits,sites = {},{}
    lines = code.split('\n')
    for i,line in enumerate(lines):
        match = PREDICATE.search(line)
        if not match:
            continue
        word = match['method']
        col = len(line[:match.start('method')].encode())+1
        original_col = utf16(line_at(file,i+1),col,word)
        site = (i,original_col,word)
        if original_col is None or site in known:
            continue
        replacement = 'std::ranges::range_value_t<decltype(('+match['range']+'))>'
        edits[i] = line[:match.start('auto')]+replacement+line[match.end('auto'):]
        sites[i+1,col+len(replacement.encode())-4,word] = site
    if not edits:
        return []
    for i,row in edits.items():
        lines[i] = row
    alt = idx.parse(str(file),args=args,unsaved_files=[(str(file),'\n'.join(lines))],options=513)
    if any(d.severity>=3 for d in alt.diagnostics):
        return []
    recovered = []
    for token,cursor in annotated(alt):
        loc = token.location
        site = sites.get((loc.line,loc.column,token.spelling))
        if not site or not cursor.referenced:
            continue
        target = destination(cursor.referenced,site[2],{})
        if target and len(target)==3 and target[0]!=file:
            path,line,col = target
            rows.append((*site,paths.setdefault(path,len(paths)),line,col))
            recovered.append(site)
    return recovered


def collect(file,detailed=False,refine=False,instantiate=False,cross=None,visitor=None,consumer=None):
    t = time.monotonic()
    text = source(file)
    code,names = project(text,providers)
    prefix = ''
    if consumer:
        # A private header can depend on imports and includes above its
        # inclusion point. Keep its own physical lines and columns intact.
        original,prelude = consumer
        prefix,imports = project(prelude,providers)
        names.extend(imports)
    else:
        original = file
    seen,headers = dependencies(prefix+text,names)
    env = environment(original)
    args = json.loads((UNITS/'options.json').read_bytes())
    arch = arch_flags(original)
    pch = 'none'
    if 'std' in seen:
        if arch:
            # The target features and defines have to precede SIMD headers.
            args += ['-include',str(OUT/'std.hpp')]
        else:
            pch = next((name for name in PCH if BUILTINS[name] in headers),'std')
            args += ['-include-pch',str(OUT/(pch+('.pp' if detailed else '')+'.pch'))]
    if prefix:
        context_file = UNITS/'consumers'/(relative(file)+'.hpp')
        context_file.parent.mkdir(parents=True,exist_ok=True)
        write(context_file,prefix)
        args.extend(['-I'+str(original.parent),'-include',str(context_file)])
    args.extend(arch)
    args.extend('-I'+str(p) for p in env.includes if '-I'+str(p) not in args)
    if refine:
        # Optional test sources may have no object rule in the active build.
        # Only add a missing header root if it is unique in this manifest.
        for spelling in sorted(headers):
            if not ('.' in spelling or '/' in spelling) or Path(spelling).anchor or '..' in Path(spelling).parts:
                continue
            choices = [p for p in include_roots() if (p/spelling).is_file()]
            if len(choices)>1 and file.suffix in ('.hpp','.h'):
                consumers = [f for f in project_sources() if f.parent==file.parent and
                             '#include "'+file.name+'"' in source(f)]
                choices = [p for p in choices if any(p in environment(f).includes for f in consumers)]
            if len(choices)==1 and '-I'+str(choices[0]) not in args:
                args.append('-I'+str(choices[0]))
        for folder in include_roots():
            if (folder/'cuda_runtime_api.h').is_file() or (folder/'cuda/std').is_dir():
                if '-I'+str(folder) not in args:
                    args.append('-I'+str(folder))
        if any(h.startswith('mkl') for h in headers):
            roots = list(Path('C:/Program Files (x86)/Intel/oneAPI/mkl').glob('*/include'))
            intel = next((p for p in sorted(roots,reverse=True) if (p/'mkl_dfti.h').is_file()),None)
            if intel:
                args.append('-I'+str(intel))
    args.extend('-'+flag[1:] for flag in env.flags if '-'+flag[1:] not in args)
    if file.suffix=='.inc' and 'std::' in code and 'std' not in seen:
        args += ['-include-pch',str(OUT/('std.pp.pch' if detailed else 'std.pch'))]
    tu = idx.parse(str(file),args=args,unsaved_files=[(str(file),code)],options=512|int(detailed))
    if visitor:
        return visitor(file,tu,code,args)
    if cross is not None:
        result = {}
        instance_references(tu,file,None,result,cross)
        return result
    errors = [str(d) for d in tu.diagnostics if d.severity>=3]
    rows = []
    paths = {file:0}
    if consumer:paths[original] = len(paths)
    expansions = {}
    declarations = []
    disabled = skipped(tu,file) if detailed else []
    instances = {} if instantiate else None
    for view,tok,cur in processed(tu,file,code,args,disabled if refine else [],instances):
        ref = cur.referenced
        word = tok.spelling
        loc = tok.location
        if not ref and detailed:
            ref = ci.Cursor.from_location(view,loc).referenced
        if not ref:
            continue
        if cur._kind_id==502:
            expansions[file,loc.line,loc.column] = word
        line = loc.line
        col = utf16(line_at(file,line),loc.column,word)
        if col is None:
            continue
        if 1<=cur._kind_id<=39 and cur.spelling==word and cur.location.offset==loc.offset:
            declarations.append((line-1,col,word))
        target = destination(ref,word,expansions)
        if not target and detailed and ref.spelling!=word:
            exact = ci.Cursor.from_location(view,loc).referenced
            if exact:
                target = destination(exact,word,expansions)
        if target==(file,line-1,col):
            target = destination(ref.canonical,word,expansions)
        if not target or target==(file,line-1,col):
            continue
        path,at,char,*macro = target
        rows.append((line-1,col,word,paths.setdefault(path,len(paths)),at,char,*macro))
    extra = []
    if instances is not None:
        direct = {row[:3] for row in rows}
        for site,hits in sorted(instances.items()):
            if site not in direct:
                for path,at,char,*macro in sorted(hits):
                    rows.append((*site,paths.setdefault(path,len(paths)),at,char,*macro))
                    extra.append(site)
    for name in sorted(seen):
        if name in providers:
            path = Path(providers[name]['file'])
            paths.setdefault(path,len(paths))
    recovered = recover_defaults(tu,file,code,args,paths,rows) if errors and refine else []
    predicates = recover_predicates(file,code,args,paths,rows) if not errors and refine else []
    inputs = [[str(p),p.stat().st_mtime_ns,p.stat().st_size] for p in paths]
    doc = dict(inputs=inputs,digest=hashlib.sha256(text.encode()).hexdigest(),pch=pch,
               errors=len(errors),sample=errors[:4],rows=rows,detailed=detailed,
               inactive=disabled,refined=refine,declarations=declarations,
               instantiated=instantiate,instance_sites=extra,recovery_sites=recovered,predicate_sites=predicates)
    out = CACHE/(relative(file)+'.json')
    out.parent.mkdir(parents=True,exist_ok=True)
    tmp = out.with_suffix('.tmp')
    tmp.write_text(json.dumps(doc,ensure_ascii=False,separators=(',',':')),encoding='utf-8')
    tmp.replace(out)
    return relative(file),len(rows),len(errors),pch,round(time.monotonic()-t,2)


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument('--prepare',action='store_true')
    cli.add_argument('--jobs',type=int,default=4)
    cli.add_argument('--only',default='')
    cli.add_argument('--resume',action='store_true')
    cli.add_argument('--detailed',action='store_true')
    cli.add_argument('--refine',action='store_true')
    cli.add_argument('--instantiate',action='store_true')
    cli.add_argument('--list',type=Path)
    args = cli.parse_args()
    if args.prepare:
        prepare(args.detailed)
    work = [p for p in sources() if re.search(args.only,relative(p))]
    if args.list:
        wanted = set(args.list.read_text(encoding='utf-8').splitlines())
        work = [p for p in work if relative(p) in wanted]
    if args.resume:
        work = [p for p in work if not (CACHE/(relative(p)+'.json')).exists() or
                args.detailed and not json.loads((CACHE/(relative(p)+'.json')).read_bytes()).get('detailed')]
    work.sort(key=lambda p:(p.name!='commands.cpp',-p.stat().st_size))
    with ProcessPoolExecutor(args.jobs,initializer=init) as pool, (OUT/'compiler.log').open('a',encoding='utf-8') as log:
        futures = {pool.submit(collect,p,args.detailed,args.refine,args.instantiate):p for p in work}
        for i,f in enumerate(as_completed(futures),1):
            try:
                result = f.result()
                print(i,*result,file=log,flush=True)
                if i%50==0 or i<4:
                    print(i,*result,flush=True)
            except Exception:
                print('FAILED',futures[f],file=log,flush=True)
                traceback.print_exc(file=log)
                log.flush()


if __name__=='__main__':
    main()
