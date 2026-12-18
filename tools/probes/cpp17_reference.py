"""Freeze project-internal reference edges with clang's C++17 JSON AST."""
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess

OUTPUT = Path(__file__).resolve().parents[1]/'build/cpp17_compare'
ROOT = Path('C:/Cpp_Libs/llvm/abseil-cpp-20250814.1')
PROFILE = ['-x','c++','-std=c++17','-I.','-DNOMINMAX','-DWIN32_LEAN_AND_MEAN']
FLAGS = [*PROFILE,'-fsyntax-only','-w','-Xclang','-ast-dump=json',
         '-Xclang','-ast-dump-filter=absl']
EXCLUDED = re.compile('test|benchmark|mock|fuzz|_bench|example|status_matchers')


def sources():
    for p in sorted((ROOT/'absl').rglob('*.cc')):
        if not EXCLUDED.search(p.name):
            yield p.relative_to(ROOT).as_posix()


@lru_cache(maxsize=1000)
def data(path):
    return (ROOT/path).read_bytes()


def ast_objects(text):
    decoder = json.JSONDecoder()
    index = 0
    while index<len(text):
        if text[index].isspace():
            index += 1
            continue
        obj,index = decoder.raw_decode(text,index)
        yield obj


def file_name(value):
    if not value:
        return None
    path = Path(value)
    if path.is_absolute():
        if not path.is_relative_to(ROOT):
            return None
        path = path.relative_to(ROOT)
    return path.as_posix() if path.parts and path.parts[0]=='absl' else None


def anchor(path,loc,name):
    if not path or not name or not name.isidentifier() or 'offset' not in loc:
        return None
    offset = loc['offset']
    if data(path)[offset:offset+loc.get('tokLen',0)]!=name.encode():
        return None
    return offset


def extract(path,raw):
    decls,uses = {},[]
    counts = Counter()
    for root in ast_objects(raw):
        # Clang elides repeated file names inside a serialized declaration.
        # Only accept an anchor when the source token actually spells its name.
        main = file_name(root.get('loc',{}).get('file'))
        if not main:
            continue
        stack = [(root,main)]
        while stack:
            node,file = stack.pop()
            kind = node.get('kind','')
            loc = node.get('loc',{})
            if 'file' in loc:
                file = file_name(loc['file'])
            if kind.endswith('Decl') and 'name' in node and not node.get('isImplicit'):
                name = node['name']
                off = anchor(file,loc,name)
                if off is not None:
                    decls[node['id']] = (file,off,kind,name)
            if file==path and kind in ('DeclRefExpr','MemberExpr'):
                ref = node.get('referencedDecl',{})
                name = ref.get('name',node.get('name'))
                end = node.get('range',{}).get('end',{})
                if 'includedFrom' in end or ('file' in end and file_name(end['file'])!=path):
                    continue
                off = anchor(path,end,name)
                if off is None:
                    counts['indirect_or_nonidentifier'] += 1
                else:
                    uses.append((off,name,ref.get('id',node.get('referencedMemberDecl'))))
            stack.extend((child,file) for child in node.get('inner',()))
    groups = defaultdict(set)
    for off,name,ref in uses:
        target = decls.get(ref)
        if target and target[3]==name and target[:2]!=(path,off):
            groups[off].add(target)
        else:
            counts['no_project_anchor'] += 1
    rows = []
    for off,options in sorted(groups.items()):
        if len(options)==1:
            dst,at,kind,name = next(iter(options))
            rows.append([off,name,dst,at,kind])
        else:
            counts['ambiguous'] += 1
    return rows,dict(counts)


def analyze(path):
    dest = OUTPUT/'reference'/(path+'.json')
    if dest.is_file():
        previous = json.loads(dest.read_text(encoding='utf8'))
        if previous.get('flags')==FLAGS and previous['sha256']==sha256(data(path)).hexdigest():
            return previous
    cmd = ['clang.exe',*FLAGS,path]
    proc = subprocess.run(cmd,cwd=ROOT,capture_output=True,timeout=150)
    result = dict(path=path,flags=FLAGS,sha256=sha256(data(path)).hexdigest(),
                  split='holdout' if int(sha256(path.encode()).hexdigest(),16)%5==0 else 'dev',rows=[])
    if proc.returncode:
        result['error'] = proc.stderr.decode('utf8','replace')[:800]
    else:
        result['rows'],result['excluded'] = extract(path,proc.stdout.decode('utf8','replace'))
    dest.parent.mkdir(parents=True,exist_ok=True)
    dest.write_text(json.dumps(result,ensure_ascii=False),encoding='utf8')
    return result


if __name__=='__main__':
    OUTPUT.mkdir(parents=True,exist_ok=True)
    # Give Kwon only the same language flags and include root, no AST facts.
    records = [dict(file=str(p),directory=str(ROOT),arguments=['clang.exe',*PROFILE,str(p)])
               for p in ROOT.rglob('*') if p.suffix in ('.cc','.h')]
    (OUTPUT/'compile_commands.json').write_text(json.dumps(records),encoding='utf8')
    paths = sorted(sources())
    print('translation units',len(paths),flush=True)
    cases = []
    with ThreadPoolExecutor(4) as workers:
        for i,result in enumerate(workers.map(analyze,paths),1):
            cases.append(result)
            if i%10==0 or 'error' in result:
                print(i,result['path'],len(result['rows']),result.get('error','')[:120],flush=True)
    summary = dict(flags=FLAGS,clang=subprocess.check_output(['clang.exe','--version'],text=True).splitlines()[0],
                   files=len(paths),failed=[r['path'] for r in cases if 'error' in r],
                   empty=[r['path'] for r in cases if not r['rows'] and 'error' not in r],
                   counts={s:sum(len(r['rows']) for r in cases if r['split']==s)
                           for s in ('dev','holdout')})
    (OUTPUT/'reference.json').write_text(json.dumps(summary,indent=2),encoding='utf8')
    print(summary)
