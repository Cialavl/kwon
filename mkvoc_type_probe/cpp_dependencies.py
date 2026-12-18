"""Project-local include and named module graph. All traversal is iterative."""
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
import os
from pathlib import Path
from queue import SimpleQueue
import re

from cpp_environment import database,extract,find_header
from cpp_include_paths import revision
from cpp_navigation import listed_sources


CPP = {'.cc','.cpp','.cxx','.c++'}
MODULES = {'.ixx','.cppm','.ccm','.cxxm','.mpp'}
# Recognize directives only outside comments, raw strings and quoted text.
_LEX = re.compile(
    r'//[^\n]*|/\*[\s\S]*?(?:\*/|\Z)|'
    r'(?:u8|u|U|L)?R"(?P<tag>[^ ()\\\t\r\n]{0,16})\([\s\S]*?\)(?P=tag)"|'
    r'^[ \t]*#[ \t]*(?P<pp>\w+)(?P<arg>[^\n]*)|'
    r'(?P<exp>\bexport\s+)?\b(?P<op>module|import)\b\s*'
    r'(?P<name>"[^"\r\n]+"|<[^>\r\n]+>|[\w.:]+(?:[ \t]*[.:][ \t]*\w+)*)\s*;|'
    r'(?P<entry>\b(?:main|wmain|WinMain|wWinMain)\s*\()|'
    r'"(?:\\.|[^"\\\n])*"|(?<!\w)\x27(?:\\.|[^\x27\\\n])*\x27',re.M)
_INCLUDE = re.compile(r'([<"])([^>"]+)[>"]')


def worker_budget(requested=None):
    """Parallel compilers need substantially more memory than directory scans."""
    cpu = max(1,os.cpu_count() or 1)
    if requested is not None:
        if requested<1:
            raise ValueError('jobs must be positive')
        return min(requested,cpu,60)
    limit = 8
    if os.name=='nt':
        import ctypes
        # MEMORYSTATUSEX has two DWORDs followed by seven DWORD64 fields.
        info = (ctypes.c_uint64*8)()
        info[0] = ctypes.sizeof(info)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(info)):
            limit = max(1,int(info[2]//(1536*1024*1024)))
    return min(cpu,limit,60)


@dataclass(frozen=True)
class Facts:
    module: str
    exported: bool
    entry: bool
    includes: tuple
    imports: tuple
    header_units: tuple = ()


def directives(text):
    """Record possible edges. Unknown preprocessor branches stay conservative."""
    name = ''
    exported = entry = False
    includes,imports,units = [],[],[]
    disabled = []
    skip = False
    for m in _LEX.finditer(re.sub(r'\\\r?\n','',text)):
        pp = m['pp']
        if pp in ('if','ifdef','ifndef'):
            expr = m['arg'].partition('//')[0].strip()
            truth = expr if pp=='if' and expr in ('0','1') else None
            disabled.append((skip,truth))
            skip |= truth=='0'
        elif pp in ('elif','else') and disabled:
            outer,truth = disabled[-1]
            skip = outer or truth=='1'
            if pp=='elif':
                expr = m['arg'].partition('//')[0].strip()
                skip |= expr=='0'
                if expr=='1':
                    disabled[-1] = outer,'1'
        elif pp=='endif' and disabled:
            skip = disabled.pop()[0]
        elif not skip:
            if pp=='include':
                header = _INCLUDE.match(m['arg'].lstrip())
                if header:
                    includes.append((header[2],header[1]=='"'))
            elif m['entry']:
                entry = True
            elif m['op']:
                spelling = m['name']
                if spelling[0] in '<"':
                    includes.append((spelling[1:-1],spelling[0]=='"'))
                    units.append((spelling,bool(m['exp'])))
                    continue
                spelling = ''.join(spelling.split())
                if m['op']=='module':
                    if spelling!=':private':
                        name,exported = spelling,bool(m['exp'])
                else:
                    if spelling.startswith(':'):
                        spelling = name.partition(':')[0]+spelling
                    imports.append((spelling,bool(m['exp'])))
    # An implementation unit implicitly imports its primary interface.
    if name and not exported and ':' not in name:
        imports.append((name,False))
    return Facts(name,exported,entry,tuple(dict.fromkeys(includes)),tuple(dict.fromkeys(imports)),
                 tuple(dict.fromkeys(units)))


def layers(edges):
    """Kosaraju SCCs followed by a bottom-up schedule of their condensation."""
    reverse = [set() for _ in edges]
    for i,targets in enumerate(edges):
        for j in targets:
            reverse[j].add(i)
    seen,order = set(),[]
    for start in range(len(edges)):
        if start in seen:
            continue
        seen.add(start)
        stack = [(start,iter(edges[start]))]
        while stack:
            node,it = stack[-1]
            child = next(it,None)
            if child is None:
                order.append(node)
                stack.pop()
            elif child not in seen:
                seen.add(child)
                stack.append((child,iter(edges[child])))
    groups,component = [],{}
    for start in reversed(order):
        if start in component:
            continue
        todo,group = [start],[]
        component[start] = len(groups)
        while todo:
            node = todo.pop()
            group.append(node)
            for parent in reverse[node]:
                if parent not in component:
                    component[parent] = len(groups)
                    todo.append(parent)
        groups.append(sorted(group))
    parents = [set() for group in groups]
    count = [0]*len(groups)
    for node,targets in enumerate(edges):
        for child in targets:
            a,b = component[node],component[child]
            if a!=b and a not in parents[b]:
                parents[b].add(a)
                count[a] += 1
    levels = []
    ready = {i for i,n in enumerate(count) if n==0}
    while ready:
        levels.append(sorted(groups[i] for i in ready))
        next_level = set()
        for i in ready:
            for parent in parents[i]:
                count[parent] -= 1
                if count[parent]==0:
                    next_level.add(parent)
        ready = next_level
    return levels


def read_file(path):
    before = path.stat()
    text = path.read_text(encoding='utf-8-sig')
    return directives(text),(before.st_mtime_ns,before.st_size)


def scan(db,root,workers,entry=None,on_unit=None,prior=None):
    """Pass db=None for a source inventory. Exact per-TU metadata wins when available."""
    roots = {}
    index = None
    if db is None:
        from cpp_source_context import SourceIndex
        root=root.resolve()
        index=SourceIndex(root)
        # Only enrich rows with one unambiguous command. A partial database
        # must not make newly added files disappear from the inventory.
        from cpp_build_context import build_dirs,records as read_rows,Target,command_data
        watch={}
        by_file=defaultdict(list)
        for folder in dict.fromkeys(build_dirs(root,watch,'')):
            if not (folder/'compile_commands.json').is_file():continue
            try:
                for p,rows in read_rows(folder,watch).items():
                    by_file[p].extend((folder,row) for row in rows)
            except (ValueError,KeyError,OSError,TypeError,AttributeError) as exc:
                index.errors[str(folder/'compile_commands.json')]=str(exc)
        for file in index.units:
            entries=by_file.get(file,())
            if len(entries)==1:
                folder,row=entries[0]
                target=Target((root,folder,'',''),root,(file,))
                command_data(target,{file:[row]},watch)
                roots[file]=target.profiles[file]
            else:roots[file]=index.profile(file)
    else:
        records = database(db,db.stat().st_mtime_ns)
        for file,(args,folder,_) in records.items():
            if file.suffix.lower() not in CPP|MODULES or not file.is_relative_to(root):
                continue
            file = file.resolve()
            if file.is_relative_to(root):
                roots[file] = extract(args,folder,db)
    if entry:
        entry = (root/entry).resolve()
        if entry not in roots:
            raise ValueError('Entry is not a project translation unit')
    # Some generators list only the importing .cpp files in the database.
    manifests = set()
    for path in list(roots):
        for folder in path.parents:
            if not folder.is_relative_to(root):
                break
            cmake = folder/'CMakeLists.txt'
            if cmake not in manifests and cmake.is_file():
                manifests.add(cmake)
                for unit in listed_sources(cmake,cmake.stat().st_mtime_ns):
                    if unit.suffix.lower() in MODULES and unit.is_file() and unit.is_relative_to(root):
                        roots.setdefault(unit,roots[path])
    if not roots:
        raise ValueError('No translation units inside the project root')
    facts,stamps,errors = {},{},{}
    if index:errors.update(index.errors)
    candidates=defaultdict(dict)
    providers = defaultdict(set)
    # Path contents are shared, but the same header can resolve a nested
    # include to different files in different compilation contexts.
    contexts = sorted(set(roots.values()),key=repr)
    external = defaultdict(dict)
    context = {dirs:i for i,dirs in enumerate(contexts)}
    seeds = {p:(p,context[inc]) for p,inc in roots.items()}
    start = sorted(roots,key=lambda f:(f!=entry,f.stem.lower() not in ('main','wmain','winmain'),f))
    pending,waiting,edges,missing = {},defaultdict(list),{},defaultdict(set)
    completed = SimpleQueue()
    saved = (prior or {}).get('directives',{})
    reused = 0
    peak = 0

    @lru_cache(maxsize=None)
    def resolve(file,name,quoted,profile):
        p,_=find_header(file,Path(name),quoted,contexts[profile])
        return p.resolve() if p else None

    def expand(node,info):
        path,profile = node
        names=list(info.includes)
        if path in roots:
            names.extend((f,True) for f in contexts[profile].forced)
        return [(name,resolve(path,name,quoted,profile)) for name,quoted in names]

    def load(node):
        record = saved.get(str(node[0]))
        if record:
            current = node[0].stat()
            stamp = current.st_mtime_ns,current.st_size
            if tuple(record[0])==stamp:
                info = Facts(**record[1])
                return info,stamp,expand(node,info),True
        info,stamp = read_file(node[0])
        return info,stamp,expand(node,info),False

    with ThreadPoolExecutor(max_workers=workers,thread_name_prefix='kwon-scan') as scan_pool:
        # Only this coordinator submits tasks and mutates the graph. No
        # scanner holds a worker slot waiting for children in the same pool.
        def enqueue(node,first):
            task = scan_pool.submit(load,node) if first else scan_pool.submit(expand,node,facts[node[0]])
            pending[task] = node,first
            task.add_done_callback(completed.put)

        def schedule(node):
            if node in edges:
                return
            edges[node] = {}
            path = node[0]
            if path in facts:
                enqueue(node,False)
            else:
                if path not in waiting:
                    enqueue(node,True)
                waiting[path].append(node)

        schedule(seeds[start[0]])
        other = start[1:]
        while pending:
            peak = max(peak,min(workers,len(pending)))
            # A completion queue avoids re-registering all outstanding
            # futures for every finished header in a very wide layer.
            future = completed.get()
            node,first = pending.pop(future)
            path,profile = node
            if first:
                try:
                    info,stamps[path],headers,hit = future.result()
                    reused += hit
                except (OSError,UnicodeError) as exc:
                    if path in roots:
                        raise
                    errors[str(path)] = str(exc)
                    info = Facts('',False,False,(),())
                    headers = []
                facts[path] = info
                if path in seeds:
                    if info.module and (info.exported or ':' in info.module):
                        providers[info.module].add(seeds[path])
                    if on_unit:
                        on_unit(path,info,roots[path])
                for other_node in waiting.pop(path)[1:]:
                    enqueue(other_node,False)
            else:
                headers = future.result()
            for name,header in headers:
                if header is None:
                    missing[node].add(name)
                    if index and not contexts[node[1]].build:
                        options=index.choices(Path(name))
                        if len(options)>1:candidates[node][name]=list(map(str,options))
                    continue
                if not header.is_relative_to(root):
                    external[node][name]=(str(header),revision(header))
                    continue
                dest = header,profile
                edges[node][dest] = 'include'
                schedule(dest)
            for path in other:
                schedule(seeds[path])
            other = ()

    nodes = sorted(edges)
    ids = {n:i for i,n in enumerate(nodes)}
    unresolved = defaultdict(list)
    for node in nodes:
        for name,public in facts[node[0]].imports:
            choices = providers.get(name,())
            if len(choices)==1:
                target = next(iter(choices))
                if public or target not in edges[node]:
                    edges[node][target] = 'export' if public else 'import'
            else:
                unresolved[ids[node]].append(name)
    adjacency = [sorted(ids[n] for n in edges[node]) for node in nodes]
    levels = layers(adjacency)
    cycles = [group for level in levels for group in level
              if len(group)>1 or group[0] in adjacency[group[0]]]
    # Fold all dependencies of an SCC before any of its consumers.
    fingerprints = {}
    for level in levels:
        for group in level:
            local = set(group)
            own = [(str(nodes[i][0]),contexts[nodes[i][1]],stamps.get(nodes[i][0]),sorted(external[nodes[i]].items()),sorted(candidates.get(nodes[i],{}).items()),
                    tuple((str(n[0]),kind) for n,kind in sorted(edges[nodes[i]].items()))) for i in group]
            children = sorted({fingerprints[j] for i in group for j in adjacency[i] if j not in local})
            digest = sha256(repr((own,children)).encode()).hexdigest()
            fingerprints.update(dict.fromkeys(group,digest))
    rows = []
    for i,node in enumerate(nodes):
        path,profile = node
        info = facts[path]
        rows.append(dict(file=str(path),profile=profile,module=info.module,interface=info.exported,
                         edges=[[ids[n],kind] for n,kind in sorted(edges[node].items())],
                         headerUnits={name:ids[dest] for name,_ in info.header_units
                                      if (dest:=(resolve(path,name[1:-1],name[0]=='"',profile),profile)) in ids},
                         stamp=stamps.get(path),signature=fingerprints[i],
                         resolvedExternal=external[node],externalHeaders=sorted(missing[node]),externalImports=sorted(unresolved[i]),
                         headerCandidates=candidates.get(node,{})))
    entries = [ids[seeds[entry]]] if entry else [ids[seeds[p]] for p in start if facts[p].entry]
    return dict(nodes=rows,roots=[ids[seeds[p]] for p in start],entries=entries,levels=levels,
                contexts=[dict(vars(env),includes=list(map(str,env.includes))) for env in contexts],
                cycles=cycles,errors=errors,
                duplicateModules={m:sorted(ids[n] for n in group) for m,group in providers.items() if len(group)>1},
                directives={str(p):[stamps.get(p),vars(facts[p])] for p in sorted(facts)},
                filesRead=len(facts)-reused,filesReused=reused,peakScheduled=peak)
