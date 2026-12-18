"""Read definition identities from the existing C++ precompiled headers.

Keep the raw Clang references immutable. A record maps a declaration to a
definition, never a query position to an expected answer.
"""
from collections import Counter,defaultdict
from functools import lru_cache
import json
from pathlib import Path
import re

from cpp_ast import Parser
from cpp_navigation import global_cpp
from cpp_symbols import Unit,at_utf16
import voc_clang as cc
from voc_f12 import ROOT,OUT


def declarations():
    records = defaultdict(set)
    for file in cc.CACHE.rglob('*.json'):
        doc = json.loads(file.read_bytes())
        paths = [Path(row[0]) for row in doc['inputs']]
        for _,_,word,i,row,col,*extra in doc['rows']:
            if extra or not word.isidentifier():
                continue
            records[paths[i],row,col,word].add(doc['pch'])
    for (path,row,col,word),profiles in records.items():
        text = cc.line_at(path,row+1)
        if ';' not in text or ('class' not in text and 'struct' not in text):
            continue
        data = text.encode('utf-16-le')
        if not re.search(r'\b(?:class|struct)\s+(?:\w+_API\s+)?$',data[:col*2].decode('utf-16-le')):
            continue
        if re.match(re.escape(word)+r'\s*;',data[col*2:].decode('utf-16-le')):
            yield (path,row,col,word),profiles


def cursor(tu,path,line,col):
    try:
        file = tu.get_file(str(path))
    except (AssertionError,ValueError):
        return None
    prefix = cc.line_at(path,line+1).encode('utf-16-le')[:col*2].decode('utf-16-le')
    pos = cc.ci.SourceLocation.from_position(tu,file,line+1,len(prefix.encode())+1)
    return cc.ci.Cursor.from_location(tu,pos)


def physical(cursor):
    loc = cursor.location
    if not loc.file:
        return
    path = Path(str(loc.file))
    col = cc.utf16(cc.line_at(path,loc.line),loc.column,cursor.spelling)
    if col is not None:
        return path,loc.line-1,col


def collect():
    cc.init()
    entries = dict(declarations())
    code = []
    probes = {}
    with Parser() as parser:
        @lru_cache(maxsize=32)
        def unit(p):
            return Unit(parser.parse(cc.source(p),p),p)
        for key in entries:
            path,line,col,word = key
            if not path.is_relative_to(ROOT):
                continue
            u = unit(path)
            sym = u.declarations.get(at_utf16(u.tree,line,col))
            if not sym or sym.kind!='forward' or sym.scope.kind not in ('global','namespace'):
                continue
            if not global_cpp(sym) or not all(k.isidentifier() for k in sym.scope.path):
                continue
            if sym.node.parent.parent.kind=='TemplateDeclaration':
                continue
            # Reopen the exact extern "C++" namespace in a private projection.
            prefix = ('namespace '+'::'.join(sym.scope.path)+' { ') if sym.scope.path else ''
            prefix += ('class ' if sym.node.text.startswith('class') else 'struct ')
            probes[key] = len(code)+1,len(prefix)+1
            code.append(prefix+word+';'+(' }' if sym.scope.path else ''))
        unit.cache_clear()
    args = json.loads((cc.UNITS/'options.json').read_bytes())
    witness = OUT/'type-declarations.cpp'
    found = defaultdict(dict)
    for profile in ('std','types','script','torch'):
        pch = OUT/(profile+'.pp.pch')
        if not pch.exists():
            continue
        tu = cc.idx.parse(str(witness),args=[*args,'-include-pch',str(pch)],
                          unsaved_files=[(str(witness),'\n'.join(code)+'\n')],options=513)
        bad = {d.location.line for d in tu.diagnostics if d.severity>=3}
        if bad:
            raise ValueError([str(d) for d in tu.diagnostics if d.severity>=3][:5])
        for key in entries:
            path,row,col,word = key
            if key in probes:
                line,column = probes[key]
                pos = cc.ci.SourceLocation.from_position(tu,tu.get_file(str(witness)),line,column)
                ref = cc.ci.Cursor.from_location(tu,pos)
            elif not path.is_relative_to(ROOT):
                ref = cursor(tu,path,row,col)
            else:
                continue
            if not ref or ref.spelling!=word or ref.kind.name not in ('CLASS_DECL','STRUCT_DECL','CLASS_TEMPLATE'):
                continue
            body = ref.get_definition()
            if not body or not body.is_definition() or not ref.get_usr() or body.get_usr()!=ref.get_usr():
                continue
            dest = physical(body)
            if dest and dest!=key[:3] and dest[0]!=witness:
                found[key].setdefault((dest,ref.get_usr()),[]).append(profile)
        print(profile,len(found),flush=True)
        del tu
    files = {}
    def record(p):
        if p not in files:
            st = p.stat()
            files[p] = [str(p),st.st_mtime_ns,st.st_size]
        return files[p]
    rows = []
    for (p,l,c,w),group in sorted(found.items()):
        if len(group)!=1:
            continue
        ((dest,row,col),usr),profiles = next(iter(group.items()))
        rows.append([record(p),l,c,w,record(dest),row,col,usr,profiles])
    file = OUT/'type-definitions.json'
    tmp = file.with_suffix('.tmp')
    tmp.write_text(json.dumps(rows,ensure_ascii=False,indent=1),encoding='utf-8')
    tmp.replace(file)
    print('verified',len(rows),Counter(row[3] for row in rows).most_common(14))


if __name__=='__main__':
    collect()
