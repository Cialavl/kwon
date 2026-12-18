from pathlib import Path
from modern_frontends import CL,VC,run_msvc
from modern_sbr import anchors,decode
from modern_clang import RANGE,DECL,REF,MEMBER,IDENT
from collections import Counter,defaultdict
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import subprocess
import json

BASE = Path(__file__).resolve().parents[1]/'build/meta23'
ROOT = Path('C:/Cpp_Libs/llvm/cpp-reflection-c01c947de5bbc27f8d3b824420cefb3364df9fdb')
FILES = [ROOT/'test'/name for name in ('main.cpp','test_properties.cpp')]
PROFILE = ['/I'+str(ROOT/'include'),'/DNOMINMAX','/DUNICODE']


def sbr(path):
    out = BASE/path.stem
    result = run_msvc(path,mode=23,out=out,profile=PROFILE)
    print(path.name,'MSVC',result['status'],result['diagnostics'][:440],flush=True)
    if result['status']:
        return []
    _,decls,refs = decode((out/'msvc.sbr').read_bytes(),path,root=ROOT,headers=True)
    rows = set()
    for file,line,ordinal in refs:
        for target,at,name,kind,generated in decls.get(ordinal,()):
            if target==file and at==line:
                continue
            src = anchors(file,ROOT).get((line,name),())
            dst = anchors(target,ROOT).get((at,name),())
            if len(src)==len(dst)==1:
                rows.add((file,line,src[0],name,target,at,dst[0],kind,generated))
    (out/'sbr.json').write_text(json.dumps(sorted(rows)),encoding='utf8')
    return sorted(rows)


def extract(stream,declarations=None,functions=None):
    # Clang's text dump uses byte columns and abbreviates repeated locations.
    files = {str(p).replace('\\','/').lower().encode():p.relative_to(ROOT).as_posix()
             for p in [*ROOT.rglob('*.hpp'),*FILES]}
    lines = {f:(ROOT/f).read_bytes().splitlines() for f in files.values()}
    owner,ln = None,0
    decls,uses = {},set()
    for text in stream:
        if not owner and ROOT.name.encode() not in text:
            continue
        loc = RANGE.search(text)
        if not loc:
            continue
        pts = []
        bounds = []
        for token in loc.groups():
            if not token:
                pts.append(None)
                bounds.append(None)
                continue
            if token.startswith(b'col:'):
                col = int(token[4:])
            else:
                prefix,num,col = token.rsplit(b':',2)
                if prefix!=b'line':
                    owner = files.get(prefix.replace(b'\\',b'/').lower())
                ln,col = int(num),int(col)
            bounds.append((owner,ln))
            point = None
            if owner and 0<ln<=len(lines[owner]):
                line = lines[owner][ln-1]
                name = IDENT.match(line,col-1)
                if name:
                    utf16 = 1+len(line[:col-1].decode('utf-8-sig').encode('utf-16-le'))//2
                    word = name[0].decode()
                    if utf16 in anchors(owner,ROOT).get((ln,word),()):
                        point = owner,ln,utf16,word
            pts.append(point)
        header = text[:loc.start()]
        if pts[2] and b'Decl ' in header:
            decl = DECL.search(header)
            if decl and b' implicit ' not in text:
                decls[decl[2]] = (*pts[2],decl[1].decode())
                if declarations is not None:
                    declarations.add(decls[decl[2]])
                if (functions is not None and decl[1] in (b'FunctionDecl',b'CXXMethodDecl')
                        and bounds[0] and bounds[1] and bounds[0][0]==bounds[1][0]==pts[2][0]):
                    functions.add((pts[2][0],bounds[0][1],bounds[1][1],*pts[2][1:]))
        elif b'DeclRefExpr ' in header or b'MemberExpr ' in header:
            if b'DeclRefExpr ' in header:
                ref = REF.search(text,loc.end())
                if not ref:
                    continue
                target,name = ref[2],ref[3].decode()
            else:
                ref = MEMBER.search(text,loc.end())
                if not ref:
                    continue
                target,name = ref[2],ref[1].decode()
            for site in (pts[1],pts[0]):
                if site and site[3]==name:
                    uses.add((site,target))
                    break
    rows = set()
    for site,key in uses:
        dest = decls.get(key)
        if dest and dest[3]==site[3] and dest[:3]!=site[:3]:
            rows.add((*site,*dest[:3],dest[4],False))
    return sorted(rows)


def clang_command(path):
    return ['clang.exe','-x','c++','-std=c++23','-isystem',str(VC/'include'),
            '-I'+str(ROOT/'include'),'-DNOMINMAX','-DUNICODE','-fsyntax-only','-w',
            '-fno-color-diagnostics','-Xclang','-ast-dump',str(path)]


def clang(path):
    out = BASE/path.stem
    cmd = clang_command(path)
    log = out/'clang.json'
    digest = sha256(path.read_bytes()).hexdigest()
    if log.exists():
        old = json.loads(log.read_bytes())
        if old['command']==cmd and old['digest']==digest:
            return old['rows']
    with (out/'clang.log').open('wb') as err:
        proc = subprocess.Popen(cmd,cwd=out,stdout=subprocess.PIPE,stderr=err)
        rows = extract(proc.stdout)
        status = proc.wait()
    print(path.name,'Clang',status,len(rows),flush=True)
    report = dict(status=status,command=cmd,digest=digest,rows=rows if status==0 else [])
    log.write_text(json.dumps(report),encoding='utf8')
    return report['rows']


def declaration_audit():
    """Capture declaration coordinates from Clang only. Do not alter the original reference."""
    reference = (BASE/'reference.json').read_bytes()
    for file,digest in json.loads(reference)['files'].items():
        if sha256((ROOT/file).read_bytes()).hexdigest()!=digest:
            raise ValueError(f'Changed input {file}')
    coords,functions = set(),set()
    for path in FILES:
        out = BASE/path.stem
        cached = json.loads((out/'clang.json').read_bytes())
        cmd = clang_command(path)
        if cached['status'] or cached['command']!=cmd:
            raise ValueError(f'Clang profile mismatch for {path}')
        with subprocess.Popen(cmd,cwd=out,stdout=subprocess.PIPE) as proc:
            rows = extract(proc.stdout,coords,functions)
            if proc.wait() or [list(r) for r in rows]!=cached['rows']:
                raise ValueError(f'Clang reference mismatch for {path}')
    data = dict(digest=sha256(reference).hexdigest(),declarations=sorted(coords),
                functions=sorted(functions))
    (BASE/'declaration-sites.json').write_text(json.dumps(data,indent=1),encoding='utf8')


def collect(path):
    return sbr(path),clang(path)


def prepare():
    BASE.mkdir(parents=True,exist_ok=True)
    with ThreadPoolExecutor(2) as pool:
        pairs = list(pool.map(collect,FILES))
    records = {}
    config = []
    for p in [*FILES,*ROOT.rglob('*.hpp')]:
        records[p.relative_to(ROOT).as_posix()] = sha256(p.read_bytes()).hexdigest()
        config.append(dict(file=str(p),directory=str(ROOT),arguments=[str(CL),'/std:c++23',*PROFILE,str(p)]))
    (BASE/'compile_commands.json').write_text(json.dumps(config),encoding='utf8')
    tables = []
    for collection in zip(*pairs):
        groups = defaultdict(set)
        for rows in collection:
            for row in rows:
                groups[tuple(row[:4])].add(tuple(row[4:]))
        tables.append(groups)
    ms,cc = tables
    cases = [[*site,sorted(ms[site]),sorted(cc[site])] for site in sorted(set(ms)|set(cc))]
    (BASE/'reference.json').write_text(json.dumps(dict(files=records,rows=cases),indent=1),encoding='utf8')
    print(len(cases),'sites')


if __name__=='__main__':
    prepare()
