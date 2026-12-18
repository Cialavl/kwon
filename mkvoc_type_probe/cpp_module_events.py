"""Collect use-site bindings for instantiated member expressions in small module graphs.

Only used for missing/ambiguous links, never for primary module name resolution.
Project a closed graph in memory, preserving every file, byte offset and line.
"""
from collections import defaultdict
from functools import lru_cache
from pathlib import Path
import re

from cpp_clang_api import runtime
from cpp_clang_build import stamp
from cpp_index_events import visit
from cpp_module_index import INTERFACE_EXTENSIONS
from cpp_navigation import MODULE_LINE, identity, path_key
from cpp_saved_links import location
from cpp_std_headers import OPTIONS, SDK_PCH, options, sdk_arguments, system_root
from ifc_bindings import original


ENTRY = frozenset(('.cpp','.cc','.cxx'))
EXPORT = re.compile(r'(?m)^[ \t]*export\b')
UNSUPPORTED = re.compile(r'(?m)^[ \t]*(?:#|module\s*;|module\s*:|(?:export\s+)?import\s*[<"])')


@lru_cache(maxsize=128)
def source(path,revision):
    return path.read_text(encoding='utf-8-sig')


def inputs(project,unit):
    # A sibling importer can instantiate a dependent function whose own
    # interface contains no concrete types. Never mix two unrelated entries.
    here = Path(unit.path).absolute()
    folder = here.parent
    files = {p for p in getattr(unit,'target_files',folder.iterdir())
             if p.suffix.lower() in INTERFACE_EXTENSIONS|ENTRY and p.is_file()}
    files.update(Path(u.path).absolute() for u in project.index.units.values()
                 if project.index.local_scopes.get(u)==project.index.local_scopes.get(unit))
    if here.suffix.lower() in ENTRY:
        files = {p for p in files if p==here or p.suffix.lower() not in ENTRY}
    if len(files)>64:
        # Restrict large targets to already resolved imports, not all unrelated roots.
        files={Path(u.path) for u in project.index.units.values()
               if project.index.local_scopes.get(u)==project.index.local_scopes.get(unit)}
        if len(files)>64:return
    text = {}
    for p in files:
        k = path_key(p)
        if k in project.versions:
            text[p] = project.index.units[k].tree.text
        else:
            revision = stamp(p)
            if revision[1]>2**20:
                return
            text[p] = source(p,revision)
    if project.library and project.bind.g:
        for name,f in project.bind.g.units.items():
            if name in ('std','std.compat'):
                continue
            p = original(f)
            if p.parent==folder or not p.is_file():
                continue
            key = path_key(p)
            if key in project.versions:
                text[p] = project.index.units[key].tree.text
            else:
                text[p] = source(p,stamp(p))
    providers = {}
    imports = defaultdict(list)
    for p,t in text.items():
        parent = ''
        for m in MODULE_LINE.finditer(t):
            name = m[3]
            if m[2]=='module':
                parent = name.partition(':')[0]
                if m[1] or ':' in name:
                    if name in providers:
                        return
                    providers[name] = p
                else:
                    # A non-partition implementation implicitly imports its primary.
                    imports[p].append(name)
            elif name not in ('std','std.compat'):
                imports[p].append(parent+name if name.startswith(':') else name)
    def graph(entry):
        result = {}
        active = set()
        def add(p):
            if p in result:
                return True
            if p in active or UNSUPPORTED.search(text[p]):
                return False
            active.add(p)
            for name in imports[p]:
                if name not in providers or not add(providers[name]):
                    return False
            active.remove(p)
            result[p] = text[p]
            return True
        if add(entry) and here in result:
            return tuple(result.items())
    found = False
    for entry in sorted(files):
        if entry.suffix.lower() in ENTRY:
            ordered = graph(entry)
            if ordered:
                found = True
                yield ordered
    if not found:
        ordered = graph(here)
        if ordered:
            yield ordered


def project_text(text):
    def blank(match):
        return ' '*len(match[0])
    return EXPORT.sub(blank,MODULE_LINE.sub(blank,text))


def point(rows,l,c,word):
    if 0<l<=len(rows):
        row = rows[l-1].encode()
        a = c-1
        b = a+len(word.encode())
        if a>=0 and row[a:b]==word.encode() and not (
                a and re.match(rb'\w',row[a-1:a]) or re.match(rb'\w',row[b:b+1])):
            return l-1,len(row[:a].decode().encode('utf-16-le'))//2


@lru_cache(maxsize=6)
def collect(folder,ordered,pch,config,constructors=None):
    _,ci,index = runtime()
    # A named import never propagates min/max macros from the CRT.
    lines = ['#undef min','#undef max']
    buffers = []
    table = {}
    for path,t in ordered:
        lines.append('#include "'+path.as_posix()+'"')
        buffers.append((str(path),project_text(t)))
        table[path] = t.split('\n')
    name = 'kwon-index.cpp'
    args = [*sdk_arguments(options(config)),'-fdelayed-template-parsing','-include-pch',str(SDK_PCH)]
    try:
        tu = index.parse(name,args=args,unsaved_files=[(name,'\n'.join(lines)+'\n'),*buffers],options=513)
    except ci.TranslationUnitLoadError:
        return {}
    if any(d.severity>=ci.Diagnostic.Error for d in tu.diagnostics):
        return {}
    if constructors:
        from cpp_constructors import selected
        path,sites=constructors
        file=tu.get_file(str(path))
        hits={}
        for line,col,word in sites:
            pos=ci.SourceLocation.from_position(tu,file,line,col)
            cursor=ci.Cursor.from_location(tu,pos)
            if cursor and cursor.spelling==word:
                dest=selected(cursor,table,table)
                if dest:hits[line,col,word]=dest
        return hits
    result = defaultdict(set)
    local = {str(p).replace('\\','/').casefold():p for p in table}
    def link(at,word,decl):
        p = local.get(str(at.file).replace('\\','/').casefold())
        if not p:
            return
        start = point(table[p],at.line,at.column,word)
        loc = decl.location
        if not start or not loc.file:
            return
        q = Path(str(loc.file))
        if q not in table:
            if not system_root(q) or q.stat().st_mtime_ns>pch:
                return
            table[q] = source(q,stamp(q)).split('\n')
        end = point(table[q],loc.line,loc.column,word)
        if end and (p,start)!=(q,end):
            result[p,*start,word].add((q,*end))
    visit(tu,link,resolved_only=True)
    return dict(result)


def lookup(project,u,start,word,previous):
    if not word or not u.imports or not project.local_modules or len(previous)==1:
        return []
    # An implementation can also call an unqualified member of its primary.
    prefix = u.tree.text[max(0,start-80):start].rstrip()
    if not word.isidentifier() or (not prefix.endswith(('.', '->','::','&')) and not u.module):
        return []
    path = Path(u.path).absolute()
    if path.suffix.lower() not in ENTRY|INTERFACE_EXTENSIONS or system_root(path):
        return []
    if not SDK_PCH.is_file() or not OPTIONS.is_file():
        return []
    pos = u.tree.location(start)
    site = path,pos['line']-1,pos['utf16'],word
    hits = set()
    try:
        for group in inputs(project,u):
            hits.update(collect(path.parent,group,SDK_PCH.stat().st_mtime_ns,
                                OPTIONS.stat().st_mtime_ns).get(site,()))
    except (OSError,UnicodeError,ValueError,RuntimeError,ImportError,AssertionError,IndexError):
        return []
    result = [location(q,l,c,word) for q,l,c in sorted(hits)]
    if previous and not {identity(h) for h in result}<={identity(h) for h in previous}:
        return []
    return result
