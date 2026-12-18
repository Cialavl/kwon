"""Independent Clang AST cross-check for the modern C++ navigation corpus."""
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess

from modern_frontends import ROOT,STD,VC,standard,flags,directory,selected

# Clang's textual AST compresses locations relative to the last printed file/line.
POINT = rb'(?:[A-Za-z]:[\\/][^<>,\r\n]+?:\d+:\d+|line:\d+:\d+|col:\d+)'
RANGE = re.compile(rb'<('+POINT+rb')(?:, ('+POINT+rb'))?>(?: ('+POINT+rb'))?')
DECL = re.compile(rb'(\w+Decl) (0x[0-9a-f]+) ')
REF = re.compile(rb" (\w+) (0x[0-9a-f]+) '([a-zA-Z_]\w*)'")
MEMBER = re.compile(rb' (?:\.|->)([a-zA-Z_]\w*) (0x[0-9a-f]+)')
IDENT = re.compile(rb'[a-zA-Z_]\w*')


def extract(path,stream):
    lines = path.read_bytes().splitlines()
    file = str(path).encode()
    suffix = path.name.encode()+b':'
    active,line = False,0
    decls,uses = {},set()
    for text in stream:
        if not active and suffix not in text:
            continue
        loc = RANGE.search(text)
        if not loc:
            continue
        points = []
        for token in loc.groups():
            if not token:
                points.append(None)
                continue
            if token.startswith(b'col:'):
                column = int(token[4:])
            else:
                owner,num,col = token.rsplit(b':',2)
                if owner!=b'line':
                    active = owner==file
                line,column = int(num),int(col)
            pts = None
            if active and 0<line<=len(lines):
                name = IDENT.match(lines[line-1],column-1)
                if name:
                    pts = line,column,name[0].decode()
            points.append(pts)
        if points[2] and b'Decl ' in text[:loc.start()]:
            match = DECL.search(text,0,loc.start())
            if match and b' implicit ' not in text:
                decls[match[2]] = (*points[2],match[1].decode())
        elif b'DeclRefExpr ' in text[:loc.start()] or b'MemberExpr ' in text[:loc.start()]:
            if b'DeclRefExpr ' in text[:loc.start()]:
                ref = REF.search(text,loc.end())
                if not ref:
                    continue
                target,name = ref[2],ref[3].decode()
            else:
                ref = MEMBER.search(text,loc.end())
                if not ref:
                    continue
                target,name = ref[2],ref[1].decode()
            for site in (points[1],points[0]):
                if site and site[2]==name:
                    uses.add((site,target))
                    break
    groups = defaultdict(set)
    for site,target in uses:
        dest = decls.get(target)
        if dest and dest[2]==site[2] and dest[:2]!=site[:2]:
            groups[site].add(dest)
    return [[*site,sorted(options)] for site,options in sorted(groups.items())]


def analyze(path,*,mode=None,out=None):
    mode = mode or standard(path)
    out = out or directory(path)
    digest = sha256(path.read_bytes()).hexdigest()
    log = out/'clang.json'
    command = ['clang.exe','-x','c++',f'-std=c++{mode}','-isystem',str(VC/'include'),
               '-I'+str(STD/'include'),*flags(path),'-fsyntax-only','-w','-fno-color-diagnostics',
               '-Xclang','-ast-dump',str(path)]
    if log.exists():
        old = json.loads(log.read_bytes())
        cached = old.get('digest')
        if (cached is None and (out/'msvc.json').exists()
                and (out/'msvc.json').stat().st_mtime_ns<=log.stat().st_mtime_ns):
            cached = json.loads((out/'msvc.json').read_bytes()).get('digest')
        if old['command']==command and cached==digest:
            return old
    with (out/'clang.log').open('wb') as err:
        proc = subprocess.Popen(command,cwd=ROOT,stdout=subprocess.PIPE,stderr=err)
        rows = extract(path,proc.stdout)
        status = proc.wait()
    result = dict(command=command,digest=digest,status=status,rows=rows if status==0 else [])
    log.write_text(json.dumps(result),encoding='utf8')
    return result


if __name__=='__main__':
    with ThreadPoolExecutor(2) as pool:
        for path,result in zip(selected(),pool.map(analyze,selected())):
            print(path.parent.name,result['status'],len(result['rows']),flush=True)
