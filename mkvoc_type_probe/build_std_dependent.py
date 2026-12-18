"""Bind dependent SDK expressions in their own header context, offline."""
from collections import Counter
from concurrent.futures import ProcessPoolExecutor,as_completed
import ctypes
import hashlib
import json
from pathlib import Path
import re
import time
from urllib.parse import unquote,urlsplit

from build_std_headers import PCH,MANIFEST,FOLDER
from cpp_clang_api import LLVM,runtime
from cpp_clangd_client import Client
from cpp_header_tokens import annotations,at,spelling,locations
from cpp_sdk_types import Types,name_of,physical,text,token

WORK = FOLDER/'dependent'
INDEX = FOLDER/'dependent.json'
IDENT = re.compile(rb'[a-zA-Z_]\w*')


def store(path,data):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data,ensure_ascii=False),encoding='utf8')
    tmp.replace(path)


def skipped(tu,path):
    _,ci,_ = runtime()
    class Ranges(ctypes.Structure):
        _fields_ = [('count',ctypes.c_uint),('ranges',ctypes.POINTER(ci.SourceRange))]
    api = ci.conf.lib
    api.clang_getSkippedRanges.restype = ctypes.POINTER(Ranges)
    data = api.clang_getSkippedRanges(tu,tu.get_file(str(path)))
    if not data:
        return set()
    try:
        return {i for r in data.contents.ranges[:data.contents.count] for i in range(r.start.line,r.end.line+1)}
    finally:
        api.clang_disposeSourceRangeList(data)


def queries(tu,path):
    inactive = skipped(tu,path)
    lines = path.read_bytes().removeprefix(b'\xef\xbb\xbf').replace(b'\r\n',b'\n').split(b'\n')
    info = annotations(tu,path,len(lines),len(lines[-1])+1)
    if not info:
        return
    cursors,positions = info
    for (line,col),i in positions.items():
        if line in inactive:
            continue
        cur = cursors[i]
        cur._tu = tu
        try:
            if cur.kind.is_preprocessing() or cur.kind.is_declaration():
                continue
            kind = cur.kind.name
        except ValueError:
            continue
        row = lines[line-1]
        tok = IDENT.match(row,col-1)
        if not tok:
            continue
        word = tok[0].decode()
        decl = cur.referenced
        if decl and decl.spelling.split('<')[0]==word and decl.kind.name not in ('TYPEDEF_DECL','USING_DECLARATION'):
            # ADL-only calls can have an empty overload set until instantiation.
            if decl.kind.name!='OVERLOADED_DECL_REF' or runtime()[1].conf.lib.clang_getNumOverloadedDecls(decl):
                continue
        c = len(row[:col-1].decode('utf8','replace').encode('utf-16-le'))//2
        yield line-1,c,word,kind


def prepare(info):
    _,ci,idx = runtime()
    tu = idx.parse(str(FOLDER/'standard.hpp'),args=info['args'],options=1)
    errors = [str(d) for d in tu.diagnostics if d.severity>=ci.Diagnostic.Error]
    if errors:
        raise RuntimeError(errors[:3])
    result = {}
    for name,stamp in info['inputs'].items():
        path = Path(name)
        if path.stat().st_mtime_ns!=stamp:
            raise ValueError('Outdated SDK '+name)
        rows = list(queries(tu,path))
        if rows:
            result[name] = rows
    return result


def local(uri):
    return Path(unquote(urlsplit(uri).path).lstrip('/'))


def probe(task):
    name,rows,args,flag,folder = task
    folder.mkdir(parents=True,exist_ok=True)
    path = Path(name)
    main = folder/'header.cpp'
    code = path.read_bytes()
    if folder.parent.name=='complete':
        code += ('\n#include "'+(FOLDER/'standard.hpp').as_posix()+'"\n').encode()
    main.write_bytes(code)
    store(folder/'compile_commands.json',[dict(file=str(main),directory=str(folder),
        arguments=[str(LLVM/'bin/clang++.exe'),*args,*flag,'-Wno-pragma-once-outside-header',str(main)])])
    client = Client(folder)
    try:
        errors = client.open(main)
        answers = []
        uri = main.as_uri()
        for l,c,w,k in rows:
            params = dict(textDocument=dict(uri=uri),position=dict(line=l,character=c+len(w)//2))
            hits = client.request('textDocument/definition',params) or []
            if not hits:
                continue
            syms = client.request('textDocument/symbolInfo',params) or []
            targets = []
            for hit in hits:
                pt = hit['range']['start']
                file = local(hit['uri'])
                dest = path if file==main else file
                if (dest,pt['line'],pt['character'])!=(path,l,c):
                    targets.append((str(dest),pt['line'],pt['character']))
            if targets:
                answers.append([l,c,w,k,targets,[(s.get('name'),s.get('usr')) for s in syms]])
        result = dict(path=name,errors=errors,answers=answers,requested=len(rows))
        store(folder/'response.json',result)
        return len(rows),len(answers),len(errors)
    finally:
        client.close()


def main():
    from build_sdk_members import generate
    from build_sdk_models import generate as models
    generate()
    models()
    info = json.loads(MANIFEST.read_bytes())
    WORK.mkdir(parents=True,exist_ok=True)
    listing = WORK/'requests-adl.json'
    if listing.exists() and listing.stat().st_mtime_ns>PCH.stat().st_mtime_ns:
        data = json.loads(listing.read_bytes())
    else:
        data = prepare(info)
        store(listing,data)
    print(len(data),'headers',sum(map(len,data.values())),'requests',flush=True)
    run(data,info['args'],['-D_ENABLE_STL_INTERNAL_CHECK=1'],WORK/'checked')
    bind(data,info)
    # Classes forward-declared in this header can be completed by a later
    # include in the translation unit. Query the original spelling again.
    bound = {site for site,_ in semantic(WORK/'checked',{Path(p) for p in data})}
    complete = {}
    for p,items in data.items():
        wanted = [item for item in items if item[3] in ('DECL_REF_EXPR','MEMBER_REF_EXPR','TYPE_REF',
                  'CALL_EXPR','CXX_STATIC_CAST_EXPR','CXX_FUNCTIONAL_CAST_EXPR','UNEXPOSED_EXPR')
                  and (Path(p),*item[:3]) not in bound]
        if wanted:
            complete[p] = wanted
    run(complete,info['args'],['-D_ENABLE_STL_INTERNAL_CHECK=1'],WORK/'complete')
    extra = {}
    for name,rows in data.items():
        unresolved = [row for row in rows if row[3] in ('COMPOUND_STMT','INVALID_FILE','UNEXPOSED_EXPR')]
        if unresolved:
            extra[name] = unresolved
    run(extra,info['args'],['-UNDEBUG','-D_DEBUG','-D_ENABLE_STL_INTERNAL_CHECK=1','-D_ANNOTATE_STL'],
        WORK/'debug')
    macro_bindings(data,info)
    publish(info,data)


def macro_bindings(data,info):
    cache = WORK/'expanded.json'
    if cache.exists() and cache.stat().st_mtime_ns>max(PCH.stat().st_mtime_ns,Path(__file__).stat().st_mtime_ns,
                                                      Path(__file__).with_name('cpp_sdk_types.py').stat().st_mtime_ns):
        return
    _,ci,idx = runtime()
    args = [*info['args'],'-UNDEBUG','-D_DEBUG','-D_ENABLE_STL_INTERNAL_CHECK=1','-D_ANNOTATE_STL']
    tu = idx.parse(str(FOLDER/'standard.hpp'),args=args,options=1)
    errors = [str(d) for d in tu.diagnostics if d.severity>=ci.Diagnostic.Error]
    if errors:
        raise RuntimeError(errors[:3])
    table = {}
    all_sites = {}
    types = Types(tu)
    def record(cur,sites):
        pos = spelling(cur.location)
        if cur._kind_id in (ci.CursorKind.MEMBER_REF_EXPR.value,ci.CursorKind.DECL_REF_EXPR.value):
            # In a dependent expression the cursor may point to the start
            # of the receiver, even for an argument passed through a macro.
            end = spelling(cur.extent.end)
            if end and end[:2] in macro_lines:
                name = name_of(cur)
                if name and (*end[:2],end[2]-len(name.encode()),name) in sites:
                    pos = (*end[:2],end[2]-len(name.encode()))
        if not pos or pos[:2] not in wanted_lines:
            return
        match = IDENT.match(text(pos[0])[pos[1]-1].encode(),pos[2]-1)
        if not match:
            return
        w = match[0].decode()
        site = sites.get((*pos,w))
        if not site or cur.kind.is_declaration():
            return
        ref = cur.referenced
        if not ref or ref.spelling!=w:
            # Do not turn an ordinary dependent expression into a macro
            # binding just because its line also has an enclosing statement.
            expansion = cur.location
            if (pos[:2] in macro_lines and expansion.file and
                    (Path(str(expansion.file)),expansion.line,expansion.column)!=pos and
                    cur.kind.name in ('MEMBER_REF_EXPR','DECL_REF_EXPR')):
                for p,l,c in types.resolve(cur,w):
                    if (str(p),l,c)!=site[:3]:
                        table.setdefault(site,set()).add((str(p),l,c))
            return
        for loc in locations(ref):
            hit = physical(loc,w)
            if hit:
                dest = (str(hit[0]),*hit[1:])
                if dest!=site[:3]:
                    table.setdefault(site,set()).add(dest)
                return
    macro_lines = {(Path(name),l+1) for name,items in data.items() for l,c,w,k in items
                    if k in ('COMPOUND_STMT','INVALID_FILE','LAMBDA_EXPR','UNEXPOSED_EXPR','BINARY_OPERATOR')}
    # Keep the original exact-expression coverage in addition to macro
    # arguments. A type-ref spelling can include a tag or namespace prefix.
    wanted_lines = {(Path(name),l+1) for name,items in data.items() for l,c,w,k in items}
    for name,queries in data.items():
        path = Path(name)
        lines = text(path)
        scopes = set()
        sites = {}
        for l,c,w,k in queries:
            if k not in ('COMPOUND_STMT','INVALID_FILE','UNEXPOSED_EXPR','CALL_EXPR','BINARY_OPERATOR','LAMBDA_EXPR',
                         'DECL_REF_EXPR','MEMBER_REF_EXPR','UNARY_OPERATOR','REQUIRES_EXPR','CONCEPT_SPECIALIZATION_EXPR'):
                continue
            col = token(path,l,c)[1]
            sites[path,l+1,col,w] = (name,l,c,w)
            cur = at(tu,path,lines,l+1,col)
            if cur is not None:
                scopes.add(cur)
        all_sites.update(sites)
        for scope in scopes:
            for cur in scope.walk_preorder():
                record(cur,sites)
    # Instantiations are not necessarily children of the source token's
    # cursor. Inspect the rest of the translation unit as well.
    expressions = {ci.CursorKind.MEMBER_REF_EXPR.value,ci.CursorKind.DECL_REF_EXPR.value,
                   ci.CursorKind.TYPE_REF.value,ci.CursorKind.TEMPLATE_REF.value,
                   ci.CursorKind.OVERLOADED_DECL_REF.value}
    for cur in tu.cursor.walk_preorder():
        if cur._kind_id not in expressions:
            continue
        record(cur,all_sites)
    print('Spelled macro tokens',len(table))
    store(cache,[[*s,sorted(v)]for s,v in table.items()])


def semantic(responses,files):
    for file in responses.glob('*/response.json'):
        doc = json.loads(file.read_bytes())
        path = Path(doc['path'])
        if doc['errors'] or path not in files:
            continue
        for l,c,w,kind,hits,symbols in doc['answers']:
            # A definition without a symbol identity can be a text-index guess.
            if not any(name==w and usr for name,usr in symbols):
                continue
            yield (path,l,c,w),[(Path(p),i,j) for p,i,j in hits]


def publish(info,queries):
    from build_std_witness import INDEX as WITNESS, main as instantiate
    from build_std_paths import INDEX as PATHS, prepare as paths
    from build_std_native import INDEX as NATIVE, prepare as browse
    from build_std_trees import INDEX as TREES, CHECKED, prepare as bodies
    from build_std_trees import EXTRA_TYPES,EXTRA_BODIES,EXTRA_CHECKED
    instantiate()
    paths()
    browse()
    bodies()
    files = {Path(p):i for i,p in enumerate(info['inputs'])}
    revision = PCH.stat().st_mtime_ns
    values = {}
    for profile in ('debug','complete','checked'):
        for site,hits in semantic(WORK/profile,files):
            values[site] = (profile,hits)
    for p,l,c,w,k,hits in json.loads((WORK/'types.json').read_bytes()):
        site = Path(p),l,c,w
        if site not in values or k=='checked':
            values[site] = ('ast-'+k,[(Path(j),a,b) for j,a,b in hits])
    for p,l,c,w,hits in json.loads((WORK/'expanded.json').read_bytes()):
        values[Path(p),l,c,w] = ('expanded',[(Path(j),a,b) for j,a,b in hits])
    pending = {(Path(p),l,c,w) for p,rows in queries.items() for l,c,w,k in rows}
    # Only the focused overload probes may refine a symbol already bound in
    # the generic header. Incidental calls in broad coverage examples must
    # not replace a generic symbol with a single sampled specialization.
    # Browse records have line granularity, so use them only for holes.
    specialized = {}
    for name,index in (('instance',WITNESS),('paths',PATHS),('browse',NATIVE),('body',TREES),
                       ('debug-body',CHECKED),('additional-type',EXTRA_TYPES),('additional-body',EXTRA_BODIES),
                       ('additional-checked',EXTRA_CHECKED)):
        observed = json.loads(index.read_bytes())
        if observed['pch']!=revision:
            raise ValueError('Mismatched SDK revision')
        for p,l,c,w,hits in observed['rows']:
            site = Path(p),l,c,w
            if site not in pending:
                continue
            # Keep the two concrete traversals separate. A direct member
            # inferred on the primary template can be hidden in a partial.
            if name=='additional-type':
                specialized[site] = {(Path(j),a,b) for j,a,b in hits}
            if name=='debug-body' and site in values and w in ('_Alloc_proxy','_Orphan_all','_Getcont'):
                # Checked iterators use a different base class. Require an
                # actual instantiation for this exact token under /D_DEBUG.
                prior,points=values[site]
                checked={(Path(j),a,b) for j,a,b in hits}
                if prior in ('paths','ast-member') and len(points)==len(checked)==1 and set(points)!=checked:
                    old=points[0][0]
                    other=next(iter(checked))[0]
                    if old==other and old.name=='xmemory':
                        values[site]=('iterator-profiles',sorted(set(points)|checked))
                        continue
            if name.startswith('additional-') and site in values:
                # /FR only names a line. Refine it when a fully instantiated
                # tree confirms every original destination and proves more.
                prior,points = values[site]
                extra = {(Path(j),a,b) for j,a,b in hits}
                if prior=='ast-member' and name=='additional-body' and specialized.get(site)==extra:
                    # Both the call-graph walk and full instantiated AST
                    # identified the specialization rather than the primary.
                    values[site] = (name,sorted(extra))
                elif ((prior=='paths' and name=='additional-type')
                      or (prior=='paths' and len(points)>1 and site not in specialized
                          and name=='additional-checked' and extra.isdisjoint(points))
                      or (prior=='body' and name=='additional-body')
                      or (prior=='debug-body' and name=='additional-checked')
                      or (prior.startswith('additional-') and name=='additional-checked' and set(points)<extra)):
                    # Sample count is not a bound on the number of template
                    # specializations. Preserve every typed witness, even
                    # when the first traversal already found several. For
                    # a polymorphic call in a checked-only expression the
                    # instantiated body may be the only new evidence.
                    if extra-set(points):
                        values[site] = (name,sorted(set(points)|extra))
                if prior=='browse' and name.endswith(('body','checked')):
                    concrete = [(Path(j),a,b) for j,a,b in hits]
                    if set(concrete)>set(points):
                        values[site] = (name,concrete)
                continue
            if site in values and values[site][0]!='ast-inferred' and name!='instance' and not (
                    name=='paths' and values[site][0]=='ast-member'):
                continue
            values[site] = (name,[(Path(j),a,b) for j,a,b in hits])
    records = []
    for (p,l,c,w),(kind,hits) in sorted(values.items()):
        points = set()
        for dest,i,j in hits:
            if dest not in files or (p,l,c)==(dest,i,j):
                continue
            rest,offset = token(dest,i,j)
            if re.match(re.escape(w)+r'\b',rest):
                points.add((files[dest],i+1,offset))
        if points:
            records.append([files[p],l+1,token(p,l,c)[1],w,sorted(points),kind])
    if not all(Path(p).stat().st_mtime_ns==stamp for p,stamp in info['inputs'].items()):
        raise ValueError('SDK changed during indexing')
    store(INDEX,dict(pch=revision,files=list(map(str,files)),records=records))
    print('SDK bindings',Counter(row[-1] for row in records))


def bind(data,info):
    if (WORK/'types.json').exists() and (WORK/'types.json').stat().st_mtime_ns>max(
            Path(__file__).with_name('cpp_sdk_types.py').stat().st_mtime_ns,PCH.stat().st_mtime_ns):
        return
    _,ci,idx = runtime()
    tu = idx.parse(str(FOLDER/'standard.hpp'),args=[*info['args'],'-D_ENABLE_STL_INTERNAL_CHECK=1'],options=1)
    errors = [str(d) for d in tu.diagnostics if d.severity>=ci.Diagnostic.Error]
    if errors:
        raise RuntimeError(errors[:3])
    types = Types(tu)
    print('partials',len(types.partials),'records',len(types.records),flush=True)
    rows = []
    for name,queries in data.items():
        path = Path(name)
        lines = text(path)
        for l,c,w,k in queries:
            col = token(path,l,c)[1]
            cur = at(tu,path,lines,l+1,col)
            if cur is None:
                continue
            hits = set()
            how = 'member'
            ref = cur.referenced
            if ref and ref.spelling==w:
                target = physical(ref.location,w)
                if target:
                    hits.add(target)
                    how = 'checked'
            if not hits:
                hits = types.resolve(cur,w)
            if not hits:
                hits = types.infer(cur,w,path,l,col)
                how = 'inferred'
            if not hits and k in ('CXX_FUNCTIONAL_CAST_EXPR','CXX_STATIC_CAST_EXPR'):
                # For a built-in C typedef Clang may omit the type reference
                # cursor. Require both the written name and canonical type.
                matches = {physical(d.location,w) for d in types.typedefs.get(w,())
                           if cur.type.spelling==w and d.type.get_canonical()==cur.type.get_canonical()}
                matches.discard(None)
                if len(matches)==1:
                    hits = matches
                    how = 'type'
            hits.discard((path,l,c))
            if hits:
                rows.append([name,l,c,w,how,[(str(p),ll,cc)for p,ll,cc in sorted(hits)]])
    store(WORK/'types.json',rows)
    print(Counter(r[4] for r in rows),flush=True)


def run(data,args,flags,root):
    tasks = []
    for name,rows in data.items():
        folder = root/(Path(name).name+'-'+hashlib.sha256(name.encode()).hexdigest()[:8])
        if not (folder/'response.json').is_file() or (folder/'response.json').stat().st_mtime_ns<PCH.stat().st_mtime_ns:
            tasks.append((name,rows,args,flags,folder))
    start = time.monotonic()
    total = Counter()
    with ProcessPoolExecutor(max_workers=5) as pool:
        jobs = [pool.submit(probe,t) for t in sorted(tasks,key=lambda t:-len(t[1]))]
        for i,f in enumerate(as_completed(jobs)):
            n,h,e = f.result()
            total.update(requested=n,returned=h,errors=e)
            if i%10==0:
                print(i,total,round(time.monotonic()-start,2),flush=True)
    print('complete',total,flush=True)


if __name__=='__main__':
    main()
