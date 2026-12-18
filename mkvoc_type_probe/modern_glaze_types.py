"""Separate direct call result types from F12 declaration coordinates."""
from collections import defaultdict,Counter
import re
import subprocess
import sys
from modern_glaze import BASE,ROOT,FILES,HEADERS,read,write,prepare,meta
from cpp_symbols import at_utf16
from standard_matrix import Project,Parser

# Only exact, directly spelled built-in value results. Aliases, references,
# member invocations, overloaded operators and dependent results are not compared.
SCALARS = set('void bool char int short long float double'.split()) | {
    'long long','unsigned int','unsigned long','unsigned long long','unsigned short',
    'unsigned char','signed char','long double'}
TYPE = re.compile(rb"\s+'([^']+)'")
CALL = re.compile(rb"\bCallExpr 0x[0-9a-f]+ ")
INDENT = re.compile(rb'^[ |\x60-]*')


def gather(path,sites):
    """Match an ordinary CallExpr with the callee DeclRefExpr at the same start."""
    out = BASE/path.stem
    cmd = ['clang.exe','-x','c++','-std=c++23','-fno-rtti','-isystem',str(meta.VC/'include'),
           '-I'+str(ROOT/'include'),'-I'+str(ROOT/'tests'),'-fsyntax-only','-w',
           '-fno-color-diagnostics','-Xclang','-ast-dump',str(path)]
    if cmd!=read(out/'clang.json')['command']:
        raise ValueError('Clang profile drift')
    mapping = {str(p).replace('\\','/').lower().encode():p.relative_to(ROOT).as_posix()
               for p in FILES+HEADERS}
    lines = {f:(ROOT/f).read_bytes().splitlines() for f in mapping.values()}
    owner,ln = None,0
    calls,types = {},defaultdict(set)
    with subprocess.Popen(cmd,cwd=out,stdout=subprocess.PIPE) as proc:
        for text in proc.stdout:
            if not owner and ROOT.name.encode() not in text:
                continue
            loc = meta.RANGE.search(text)
            if not loc:
                continue
            pts = []
            for token in loc.groups():
                if not token:
                    pts.append(None)
                    continue
                if token.startswith(b'col:'):
                    col = int(token[4:])
                else:
                    prefix,num,col = token.rsplit(b':',2)
                    if prefix!=b'line':
                        owner = mapping.get(prefix.replace(b'\\',b'/').lower())
                    ln,col = int(num),int(col)
                pts.append((owner,ln,col))
            if not owner or not pts[0] or not pts[0][0]:
                calls.clear()
                continue
            depth = INDENT.match(text).end()
            while calls and next(reversed(calls))>=depth:
                calls.popitem()
            head = text[:loc.start()]
            if CALL.search(head):
                ty = TYPE.match(text,loc.end())
                if ty and not any(w in text[ty.end():] for w in (b' lvalue',b' xvalue')):
                    calls[depth] = pts[0],ty[1].decode('utf8','replace')
            elif b'DeclRefExpr ' in head and calls:
                start,ty = calls[next(reversed(calls))]
                if start!=pts[0]:
                    continue
                ref = meta.REF.search(text,loc.end())
                if not ref or ref[1]!=b'Function':
                    continue
                f,l,c = pts[1] or pts[0]
                if not f or not 0<l<=len(lines[f]):
                    continue
                line = lines[f][l-1]
                if not line.startswith(ref[3],c-1):
                    continue
                site = f,l,1+len(line[:c-1].decode('utf8').encode('utf-16-le'))//2,ref[3].decode()
                if site in sites:
                    types[site].add(ty)
        if proc.wait():
            raise ValueError(path)
    write(out/'call-types.json',[[list(k),sorted(v)] for k,v in sorted(types.items())])
    print(path.stem,len(types),flush=True)


def compare(data):
    all_types = defaultdict(set)
    for path in FILES:
        for site,kinds in read(BASE/path.stem/'call-types.json'):
            all_types[tuple(site)].update(kinds)
    selected = {k:next(iter(v)) for k,v in all_types.items() if len(v)==1 and v<=SCALARS}
    rows = []
    with Parser() as parser:
        project = Project(parser,'')
        docs = {f:project.change(str(ROOT/f),(ROOT/f).read_text(encoding='utf-8-sig'),1) for f in data['documents']}
        for site,expected in sorted(selected.items()):
            f,l,c,n = site
            u = docs[f]
            offset = at_utf16(u.tree,l-1,c-1)
            call = next((node.parent.parent for node in u.node_at(offset) if node.kind=='NameId'
                         and node.name==n and node.start==offset and node.parent.kind=='IdExpression'
                         and node.parent.role=='baseExpression' and node.parent.parent.kind=='CallExpression'),None)
            observed = None
            error = None
            if call:
                try:
                    observed = project.bind.display(project.bind.expression(u,call))
                except Exception as exc:
                    error = type(exc).__name__+': '+str(exc)[:120]
            else:
                error = 'no matching call AST'
            rows.append(dict(site=site,expected=expected,actual=observed,error=error))
    counts = Counter('missing' if not r['actual'] else 'correct' if r['actual']==r['expected'] else 'different' for r in rows)
    print('collected',len(all_types),'selected',len(selected),dict(counts),Counter(selected.values()))
    write(BASE/'types.json',dict(collected=len(all_types),counts=counts,rows=rows))
    prepare()


if __name__=='__main__':
    prepare()
    data = read(BASE/'reference.json')
    if sys.argv[1]=='compare':
        compare(data)
    else:
        sites = {tuple(x['site']) for x in data['cases'] if 'noExplicitArgs' in x['targets']}
        for f in FILES[int(sys.argv[1])::3]:
            gather(f,sites)
