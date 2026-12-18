"""Measure Kwon syntax, declaration binding and node coverage on original snippets."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
import re
import sys
from time import perf_counter

from corpus import ROOT,OUT,read,samples,source,write
sys.path.insert(0,str(ROOT/'mkvoc_type_probe'))
from cpp_ast import Parser
from cpp_symbols import Unit,Index


PKG = ROOT/'build/mkvoc_type_probe/ast/node_modules/cxx-frontend'
KINDS = PKG/'dist/dts/ASTKind.d.ts'
BACKEND = ROOT/'mkvoc_type_probe'


def version():
    code = [BACKEND/p for p in ('cpp_ast.py','cpp23_syntax.py','cpp_environment.py',
            'cpp23_tokens.py','cpp23_phases.py','cpp23_projection.py','cpp23_directives.py',
            'cpp_symbols.py','cpp_navigation.py','ast_frontend/worker.cjs','cppreference/analyze.py')]
    return sha256(b''.join(p.read_bytes() for p in [*code,PKG/'package.json',KINDS,
                                                    PKG/'dist/wasm/cxx-js.wasm'])).hexdigest()


def source_checks(tree):
    """Count structural problems even when the parser emitted no diagnostics."""
    failures = Counter()
    first = {}
    def issue(name,n):
        label = name+' '+n.kind
        failures[label] += 1
        first.setdefault(label,dict(line=n.line,start=n.start,end=n.end,slot=n.role,
                                    parent=n.parent.kind if n.parent else None,
                                    text=n.text[:64],name=n.attrs.get('identifierLoc')))
    for n in tree.root.walk():
        if not 0<=n.start<=n.end<=len(tree.text):
            issue('invalid',n)
        if n.parent and not n.parent.start<=n.start<=n.end<=n.parent.end:
            issue('outside',n)
        if n.parent and n.start==n.end:
            issue('empty',n)
        if n.kind=='NameId' and n.name and n.name!=n.expanded:
            issue('spelling',n)
    return dict(issues=failures,first=first)


def analyze(parser,path):
    data = path.read_bytes()
    row = dict(sha256=sha256(data).hexdigest())
    try:
        tree = parser.parse(data.decode('utf-8-sig'),path)
        kinds = Counter(n.kind for n in tree.root.walk())
        categories = Counter(d['category'] for d in tree.diagnostics)
        syntax = [d for d in tree.diagnostics if d['category'] not in ('include','warning')]
        row.update(kinds=kinds,ranges=source_checks(tree),diagnostics=categories,syntax=len(syntax),recovered=tree.recovered_ranges,
                   first=syntax[:3],adaptations=tree.adaptations,nodes=sum(kinds.values()))
        unit = Unit(tree,path)
        index = Index()
        index.units[str(path)] = unit
        index.rebind()
        row.update(symbols=len(unit.declarations),imports=sorted(unit.imports),module=unit.module)
    except Exception as exc:
        row['error'] = f'{type(exc).__name__}: {str(exc)[:400]}'
    return row


def run(files,dest,jobs=4):
    digest = version()
    results = {}
    if dest.exists():
        saved = read(dest)
        if saved['version']==digest:
            results = {k:r for k,r in saved['results'].items() if k in files and
                       r['sha256']==sha256(files[k].read_bytes()).hexdigest() and 'error' not in r}
    pending = sorted(set(files)-results.keys())
    def group(keys):
        with Parser(timeout=8) as parser:
            return {key:analyze(parser,files[key]) for key in keys}
    start = perf_counter()
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for offset in range(0,len(pending),1000):
            batch = pending[offset:offset+1000]
            for part in pool.map(group,[batch[i::jobs] for i in range(jobs)]):
                results.update(part)
            print('Kwon',len(results),'errors',sum('error' in r for r in results.values()),
                  round(perf_counter()-start,1),'s',flush=True)
            if version()!=digest:
                raise ValueError('Backend changed during analysis')
            write(dest,dict(version=digest,results=dict(sorted(results.items()))))
    return results


def inventory():
    return set(re.findall(r'^\s*(\w+) = \d+',KINDS.read_text(encoding='utf8'),re.M))


def clean(row):
    return not row.get('error') and not row['syntax']


if __name__=='__main__':
    results = run({k:source(k) for k in samples()},OUT/'analysis.json')
    all_kinds = inventory()
    seen = {n for row in results.values() if clean(row) for n in row['kinds']}
    print('Observed kinds',len(seen & all_kinds),'of',len(all_kinds))
    print('Unobserved',sorted(all_kinds-seen))
