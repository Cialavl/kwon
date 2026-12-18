"""Full MSVC STL F12 reference collection. No editor index or PCH is used here."""
from collections import Counter
import ctypes
from functools import lru_cache
import json
from pathlib import Path
import re
import time

from cpp_clang_api import CACHE,runtime
from cpp_environment import SNAPSHOT
from msvc_frontend import TOOLS,SDK

OUT = SNAPSHOT/'stdlib-f12'/'native'
REF = OUT/'reference'
FLAGS = json.loads((CACHE/'interfaces/options.json').read_bytes())
FLAGS = [a for a in FLAGS if not a.startswith('-I') or Path(a[2:]).is_relative_to(TOOLS)
         or Path(a[2:]).is_relative_to(SDK)]+['-nobuiltininc']
VC = next(Path(a[2:]) for a in FLAGS if a.startswith('-I') and Path(a[2:]).is_relative_to(TOOLS))
AGGREGATE = VC/'__msvc_all_public_headers.hpp'
MODULE = VC.parent/'modules/std.ixx'
SPECIAL = ['__msvc_math.hpp','__msvc_inttypes.hpp','__msvc_stdlib.hpp']
INCLUDE = re.compile(r'^\s*#include\s*<([^>]+)>',re.M)
TEMPLATE = {'TEMPLATE_REF','CLASS_TEMPLATE','CLASS_TEMPLATE_PARTIAL_SPECIALIZATION',
            'FUNCTION_TEMPLATE','TYPE_ALIAS_TEMPLATE_DECL','TEMPLATE_TEMPLATE_PARAMETER',
            'TEMPLATE_TYPE_PARAMETER','TEMPLATE_NON_TYPE_PARAMETER','CONCEPT_DECL'}
IDENT = re.compile(rb'[a-zA-Z_]\w*')


def save(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(data,ensure_ascii=False,indent=2 if path.parent!=REF else None),encoding='utf8')


def source():
    return '#include <intrin0.h>\n'+''.join('#include <'+name+'>\n' for name in INCLUDE.findall(MODULE.read_text()))+(
        '#include <'+AGGREGATE.name+'>\n')


def profile(code):
    _,ci,idx = runtime()
    main = str(OUT/'all.cpp')
    tu = idx.parse(main,args=FLAGS,unsaved_files=[(main,code)],options=1)
    return tu,[str(x) for x in tu.diagnostics if x.severity>=ci.Diagnostic.Error]


def batch(tu,path):
    _,ci,_ = runtime()
    f = tu.get_file(str(path))
    lines = rows(path)
    begin = ci.SourceLocation.from_position(tu,f,1,1)
    end = ci.SourceLocation.from_position(tu,f,len(lines),len(lines[-1])+1)
    tokens = ctypes.POINTER(ci.Token)()
    n = ctypes.c_uint()
    api = ci.conf.lib
    api.clang_tokenize(tu,ci.SourceRange.from_locations(begin,end),ctypes.byref(tokens),ctypes.byref(n))
    try:
        cursors = (ci.Cursor*n.value)()
        api.clang_annotateTokens(tu,tokens,n.value,cursors)
        for i in range(n.value):
            tok = tokens[i]
            if tok.kind!=ci.TokenKind.IDENTIFIER:
                continue
            tok._tu = tu
            cur = cursors[i]
            cur._tu = tu
            yield tok,cur
    finally:
        api.clang_disposeTokens(tu,tokens,n.value)


@lru_cache(maxsize=None)
def rows(path):
    return path.read_bytes().removeprefix(b'\xef\xbb\xbf').replace(b'\r\n',b'\n').split(b'\n')


def word_at(path,line,col):
    data = rows(path)[line-1]
    token = IDENT.match(data,col-1)
    if not token or col>1 and re.match(rb'\w',data[col-2:col-1]):
        return '',-1
    return token[0].decode(),len(data[:col-1].decode('utf8','replace').encode('utf-16-le'))//2


@lru_cache(maxsize=None)
def sdk(name):
    p = Path(name)
    if p.is_relative_to(VC) or p.is_relative_to(SDK):
        return p


def kind(cur):
    try:
        return cur.kind.name
    except ValueError:
        return 'CX'+str(cur._kind_id)


def physical(cur,word):
    loc = cur.location
    if not loc.file:
        return
    path = sdk(str(loc.file))
    if not path:
        return
    name,char = word_at(path,loc.line,loc.column)
    if name!=word:
        if kind(cur)=='TYPE_ALIAS_TEMPLATE_DECL':
            nested = next((c for c in cur.get_children() if kind(c)=='TYPE_ALIAS_DECL'),None)
            if nested:
                return physical(nested,word)
        # A declaration spelled as a macro argument can have the invocation's
        # location as its expansion location.
        _,ci,_ = runtime()
        file = ci.c_object_p()
        line,column = ctypes.c_uint(),ctypes.c_uint()
        ci.conf.lib.clang_getSpellingLocation(loc,ctypes.byref(file),ctypes.byref(line),ctypes.byref(column),None)
        path = sdk(str(ci.File(file))) if file else None
        if path and word_at(path,line.value,column.value)[0]==word:
            return path,line.value-1,word_at(path,line.value,column.value)[1]
        return
    return path,loc.line-1,char


def targets(ref,word):
    _,ci,_ = runtime()
    if kind(ref)=='OVERLOADED_DECL_REF':
        lib = ci.conf.lib
        all_refs = [lib.clang_getOverloadedDecl(ref,i) for i in range(lib.clang_getNumOverloadedDecls(ref))]
    else:
        all_refs = [ref]
    for item in all_refs:
        k = kind(item)
        if k in ('CLASS_TEMPLATE','STRUCT_DECL','CLASS_DECL','FUNCTION_TEMPLATE','FUNCTION_DECL','CXX_METHOD'):
            definition = item.get_definition()
            dest = physical(definition,word) if definition else None
            if dest:
                yield dest,k
                continue
        dest = physical(item,word)
        if dest:
            yield dest,k


def collect(tu,path):
    _,ci,_ = runtime()
    stats = Counter()
    groups = Counter()
    results = []
    unknown = []
    paths = {}
    for tok,cur in batch(tu,path):
        stats['identifiers'] += 1
        k = kind(cur)
        if k=='MACRO_DEFINITION' or k=='INCLUSION_DIRECTIVE':
            stats['directive'] += 1
            continue
        if k.startswith('CX') or k in ('INVALID_FILE','NO_DECL_FOUND','NOT_IMPLEMENTED','INVALID_CODE'):
            ref = None
        elif cur.kind.is_declaration():
            stats['declaration'] += 1
            continue
        else:
            ref = cur.referenced
        loc = tok.location
        word,col = word_at(path,loc.line,loc.column)
        if not word or word!=tok.spelling:
            stats['nonphysical'] += 1
            continue
        site = loc.line-1,col,word
        if not ref or not ref.spelling.split('<')[0]==word:
            stats['no_reference'] += 1
            unknown.append([*site,k])
            continue
        pairs = list(targets(ref,word))
        expected = sorted({(paths.setdefault(file,len(paths)),line,c) for (file,line,c),_ in pairs
                           if (file,line,c)!=(path,site[0],col)})
        if not expected:
            stats['no_source_target'] += 1
            unknown.append([*site,'target:'+kind(ref)])
            continue
        if k=='MACRO_INSTANTIATION':
            group = 'macro'
        elif kind(ref)=='OVERLOADED_DECL_REF':
            group = 'overload'
        elif k in TEMPLATE or any(t in TEMPLATE for _,t in pairs):
            group = 'template'
        else:
            group = 'other'
        groups[group] += 1
        results.append([*site,group,expected])
    return dict(path=str(path),paths=list(map(str,paths)),rows=results,unresolved=unknown,
                groups=dict(groups),stats=dict(stats))


def main():
    t = time.monotonic()
    OUT.mkdir(parents=True,exist_ok=True)
    code = source()
    (OUT/'all.cpp').write_text(code,encoding='utf8')
    tu,errors = profile(code)
    if errors:
        raise ValueError(errors[:3])
    paths = {sdk(str(item.include)) for item in tu.get_includes()}-{None}
    paths.update(VC/name for name in SPECIAL)
    names = {name for p in [MODULE,AGGREGATE] for name in INCLUDE.findall(p.read_text()) if '.' not in name}
    missing = [p.name for p in VC.iterdir() if p.is_file() and p.suffix in ('','.hpp') and p not in paths]
    if missing:
        raise RuntimeError(missing)
    plan = sorted(paths,key=lambda p:-p.stat().st_size)
    report = dict(vc=str(VC),public=sorted(names),files=[],diagnostics={},counts={},summary={})
    counts,summary = Counter(),Counter()
    for i,path in enumerate(plan):
        view = tu
        if path.name in SPECIAL:
            view,errors = profile('#include <'+path.name+'>\n')
            if errors:
                report['diagnostics'][path.name] = errors
        record = collect(view,path)
        name = f'{i:03}-{path.name}.json'
        save(REF/name,record)
        counts.update(record['groups'])
        summary.update(record['stats'])
        report['files'].append(dict(name=name,path=str(path),size=path.stat().st_size,
            time=path.stat().st_mtime_ns,groups=record['groups'],stats=record['stats']))
        if i<4 or i%20==0:
            print(i+1,len(plan),path.name,record['groups'],counts.total(),round(time.monotonic()-t,1),flush=True)
    report.update(counts=dict(counts),summary=dict(summary))
    save(OUT/'manifest.json',report)
    print(len(names),len(plan),counts,summary,round(time.monotonic()-t,1))


if __name__=='__main__':
    main()
