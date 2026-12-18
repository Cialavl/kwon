"""Read-only OpenCV inputs for Kwon pressure tests. Never run the project."""
from collections import Counter
import argparse
import hashlib
import json
from pathlib import Path
import sys
import time
from fixed_corpus import ROOT, catalog, root_for, check_origin, paths

sys.path.insert(0,str(ROOT/'mkvoc_type_probe'))
NAME = 'opencv-5.1.0'
OUT = ROOT/'build/mkvoc_type_probe/functional'/NAME
SRC = OUT/'workspace'
DB = SRC/'build/compile_commands.json'
SDK = Path('C:/Cpp_Libs/mt/lib/Release/opencv/include')
EXT = {'.cc','.cpp','.cxx','.h','.hh','.hpp','.hxx','.inc','.ipp','.inl'}
TU = {'.cc','.cpp','.cxx'}


def save(path,data):
    data=json.dumps(data,ensure_ascii=False,indent=2).encode('utf8')
    if path.is_file() and path.read_bytes()==data:return
    path.parent.mkdir(exist_ok=True,parents=True)
    path.write_bytes(data)


def group(p):
    if set(p.parts)&{'3rdparty','third_party','thirdparty'}:return 'thirdparty'
    if set(p.parts)&{'test','tests','perf','benchmark','benchmarks','samples','tools','examples','doc','docs'}:
        return 'test_example'
    return 'other'


def inputs(configured=False):
    key='inputs.json' if configured else 'source-inputs.json'
    return json.loads((OUT/key).read_bytes())


def source_dirs(root):
    return (root/'include',*sorted(p for p in root.glob('modules/*/include') if p.is_dir()))


def prepare(configured):
    entry=catalog()[NAME]
    base=root_for(entry)
    check_origin(entry,base)
    files=sorted(paths(base),key=lambda p:p.relative_to(base).as_posix())
    sha=hashlib.sha256()
    manifest=[]
    for p in files:
        rel=p.relative_to(base)
        data=p.read_bytes()
        digest=hashlib.sha256(data)
        sha.update(rel.as_posix().encode('utf8')+b'\0'+digest.digest())
        if p.suffix.lower() not in EXT:continue
        manifest.append(dict(path=rel.as_posix(),sha256=digest.hexdigest(),bytes=len(data),
                     lines=data.count(b'\n')+int(bool(data) and not data.endswith(b'\n')),group=group(rel),
                     unit=p.suffix.lower() in TU))
    if len(files)!=entry['files'] or sha.hexdigest()!=entry['sha256']:
        raise ValueError(('Input changed',len(files),sha.hexdigest()))
    print('Verified',len(files),sha.hexdigest())
    save(OUT/'source-inputs.json',dict(revision=entry['revision'],digest=entry['sha256'],
         locked=len(files),files=manifest,source=str(base)))
    print('C++',len(manifest),sum(r['lines'] for r in manifest),'TU',sum(r['unit'] for r in manifest))
    if not configured:return
    for row in manifest:
        rel=Path(row['path'])
        data=(base/rel).read_bytes()
        if hashlib.sha256(data).hexdigest()!=row['sha256']:raise ValueError(rel)
        dest=SRC/rel
        if not dest.resolve().is_relative_to(SRC.resolve()):raise ValueError(dest)
        if dest.exists():
            if dest.read_bytes()!=data:raise ValueError('Copy differs '+str(rel))
        else:
            dest.parent.mkdir(parents=True,exist_ok=True)
            dest.write_bytes(data)
    existing={p.relative_to(SRC).as_posix() for p in SRC.rglob('*') if p.suffix.lower() in EXT and p.is_file()}
    if existing!={r['path'] for r in manifest}:raise ValueError('Unexpected sources in copy')
    inc=[SRC/'include',*sorted((SRC/'modules').glob('*/include')),SRC/'modules/core/src',SRC/'modules/ts/src']
    inc=[p for p in inc if p.is_dir()]
    common=['cl.exe','/std:c++17','/DNDEBUG','/DNOMINMAX','/DWIN32','/D_WINDOWS',
            *('/I'+str(p) for p in inc),'/external:I'+str(SDK),'/external:I'+str(SDK/'opencv2')]
    # Include source headers before the installed SDK. No actual command execution.
    commands=[dict(file=str(SRC/r['path']),directory=str(SRC),arguments=common+[str(SRC/r['path'])])
              for r in manifest if r['unit']]
    save(DB,commands)
    save(OUT/'inputs.json',dict(revision=entry['revision'],digest=entry['sha256'],locked=len(files),files=manifest,
          arguments=common,profile='C++17 Windows synthetic, no target-specific build macros',source=str(base)))
    print('C++',len(manifest),sum(r['lines'] for r in manifest),'TU',len(commands),'headers',len(inc))


def graph(jobs):
    from cpp_dependencies import scan
    for reuse in (False,True):
        start=time.perf_counter()
        data=scan(DB,SRC,jobs,prior=prior if reuse else None)
        elapsed=time.perf_counter()-start
        nodes=data['nodes']
        missing=Counter(h for r in nodes for h in r['externalHeaders'])
        stats=dict(seconds=round(elapsed,3),roots=len(data['roots']),nodes=len(nodes),filesRead=data['filesRead'],
                   reused=data['filesReused'],depth=len(data['levels']),cycles=len(data['cycles']),
                   edges=sum(len(r['edges']) for r in nodes),external=sum(len(r['resolvedExternal']) for r in nodes),
                   missing=sum(missing.values()),unique_missing=len(missing),errors=data['errors'])
        print(stats)
        if not reuse:
            first=stats
            save(OUT/'graph.json',data)
            prior=json.loads((OUT/'graph.json').read_bytes())
        else:
            if [(r['file'],r['signature']) for r in nodes]!=[(r['file'],r['signature']) for r in prior['nodes']]:
                raise ValueError('Dependency graph changed')
            save(OUT/'dependencies.json',dict(first=first,repeat=stats,workers=jobs,missing=dict(missing.most_common())))


if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('--configured',action='store_true',help='Also prepare a synthetic control and scan its graph')
    args=cli.parse_args()
    prepare(args.configured)
    if args.configured:graph(8)
