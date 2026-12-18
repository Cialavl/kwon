"""Rerun all F12 corpora using a single immutable Kwon backend and AST worker."""
from collections import Counter,defaultdict
from hashlib import sha256
import json
from pathlib import Path
import sys

import cpp17_compare as old
from cpp17_reference import sources
from cpp_environment import environment
from cpp_ast import Parser
import modern_compare as modern
import modern_meta_reference as meta
from semantic_server import Project
from standard_corpus import CASES,MODES,OUTPUT,STD,reference,root

HERE = Path(__file__).resolve().parent
LANGUAGE = {17:'201703L',20:'202002L',23:'202302L'}


def read(file):
    return json.loads(file.read_bytes())


def write(file,value):
    file.write_text(json.dumps(value,ensure_ascii=False,indent=1),encoding='utf8')


def fingerprint():
    pkg = HERE.parent/'build/mkvoc_type_probe/ast/node_modules/cxx-frontend'
    backend = [p for p in HERE.glob('*.py') if not p.name.startswith(('standard_','modern_','cpp17_'))
               and not p.name.endswith('_verify.py')]
    files = [*backend,HERE/'ast_frontend/worker.cjs',*HERE.glob('vscode/*.js'),
             HERE/'vscode/package.json',pkg/'package.json',*pkg.rglob('*.js'),*pkg.rglob('*.wasm')]
    std = HERE.parent/'build/mkvoc_type_probe/ifc/std.ifc'
    if std.is_file():
        files.append(std)
    digests = {p.relative_to(HERE.parent).as_posix():sha256(p.read_bytes()).hexdigest() for p in sorted(files)}
    return dict(kwon=read(HERE/'vscode/package.json')['version'],frontend=read(pkg/'package.json')['version'],
                sha256=sha256(json.dumps(digests,sort_keys=True).encode()).hexdigest(),files=digests)


def check_mode(path,mode):
    settings = environment(path)
    if not settings.build or settings.language!=LANGUAGE[mode]:
        raise ValueError(f'Wrong compilation profile for C++{mode}: {path} {settings}')


def legacy(parser,out):
    counts = Counter()
    for name in sources():
        check_mode(old.ROOT/name,17)
    for part in ('dev','holdout'):
        old.evaluate(parser,part,out)
        current = read(out/f'{part}-stats.json')
        prior = read(old.OUTPUT/'confirmed'/f'{part}-stats.json')
        if current['digest']!=prior['digest'] or current['exceptions']:
            raise ValueError(f'C++17 {part} reference drift or execution failure')
        counts.update(current['summary'])
    return counts


def views(parser,out):
    for path in modern.FILES+modern.EXTRA:
        check_mode(path,modern.standard(path))
    parts = ['dev','holdout','extra']
    for part in parts:
        modern.evaluate(parser,out,part)
    modern.summarize(out,parts)
    current = read(out/'summary.json')
    prior = read(modern.ROOT/'release/summary.json')
    results = current['coverage']['files']
    if current['inputs']!=prior['inputs'] or results['kwon_failed'] or results['query_errors']:
        raise ValueError('C++20/23 reference drift or execution failure')
    return current


def outcome(pred,expected):
    return ('correct' if pred==[expected] else 'miss' if not pred else
            'multiple' if len(pred)>1 else 'wrong')


def shared(parser,out):
    # Keep all 27 documents open in one project. Different modes see identical
    # bytes, separate compile databases and different paths in the editor.
    project = Project(parser,'')
    totals = {m:defaultdict(Counter) for m in MODES}
    manifest,errors,details = {},[],{}
    for name in CASES:
        original = STD/'tests'/name/'test.cpp'
        raw = original.read_bytes()
        manifest[name] = sha256(raw).hexdigest()
        for mode in MODES:
            folder = reference(mode,name)
            path = root(mode)/original.relative_to(STD)
            check_mode(path,mode)
            if path.read_bytes()!=raw:
                raise ValueError(str(path))
            for engine in ('msvc','clang'):
                log = read(folder/(engine+'.json'))
                if log['status'] or log['digest']!=manifest[name] or not any(
                        arg in (f'/std:c++{mode}',f'-std=c++{mode}') for arg in log['command']):
                    raise ValueError(f'Invalid {engine} reference for {name} {mode}')
            if 'error' in read(folder/'sbr.json'):
                raise ValueError(f'Missing MSVC evidence for {name} {mode}')
            project.change(str(path),raw.decode('utf-8-sig'),1)
    for name in CASES:
        src = STD/'tests'/name/'test.cpp'
        refs = {m:{site:t for site,t,_,_ in modern.evidence(src,out=reference(m,name))}
                for m in MODES}
        details[name] = {m:defaultdict(Counter) for m in MODES}
        for site in sorted(set().union(*refs.values())):
            line,col,symbol = site
            common = [refs[m].get(site,{}).get('union') for m in MODES]
            for m in MODES:
                if site not in refs[m]:
                    continue
                path = root(m)/src.relative_to(STD)
                pred = modern.query(project,path,line,col,root=root(m))
                metrics = refs[m][site].copy()
                if 'union' in metrics:
                    sub = 'same_target' if len(set(common))==1 else 'other_sites'
                    metrics[sub] = metrics['union']
                wrong = {}
                for metric,dest in metrics.items():
                    status = 'ambiguous' if metric.endswith('_ambiguous') else outcome(pred,dest)
                    totals[m][metric][status] += 1
                    details[name][m][metric][status] += 1
                    if status!='correct':
                        wrong[metric] = dest
                if wrong:
                    errors.append([m,name,line,col,symbol,wrong,pred])
    write(out/'shared-errors.json',errors)
    write(out/'shared-files.json',details)
    return dict(sources=manifest,documents=len(project.index.units),totals=totals)


def reflection(parser,out):
    path = meta.BASE/'reference.json'
    data = read(path)
    for file,h in data['files'].items():
        if sha256((meta.ROOT/file).read_bytes()).hexdigest()!=h:
            raise ValueError(f'Changed reflection input {file}')
    for p in meta.FILES:
        for engine in ('msvc','clang'):
            info = read(meta.BASE/p.stem/(engine+'.json'))
            if info['status'] or info['digest']!=data['files'][p.relative_to(meta.ROOT).as_posix()]:
                raise ValueError(f'Invalid reference {engine} {p}')
    project = Project(parser,'')
    paths = sorted({r[0] for r in data['rows']})
    files,errors,totals = {},[],defaultdict(Counter)
    for file in paths:
        p = meta.ROOT/file
        check_mode(p,23)
        unit = project.change(str(p),p.read_text(encoding='utf-8-sig'),1)
        files[file] = dict(diagnostics=Counter(d['category'] for d in unit.tree.diagnostics),
                           counts=defaultdict(Counter))
    for file,line,col,name,ms,cc in data['rows']:
        expected = modern.comparison_targets(ms,cc)
        hits = modern.query(project,meta.ROOT/file,line,col,root=meta.ROOT)
        wrong = {}
        for key,dest in expected.items():
            status = 'ambiguous' if key.endswith('_ambiguous') else outcome(hits,dest)
            files[file]['counts'][key][status] += 1
            totals[key][status] += 1
            if status!='correct':
                wrong[key] = dest
        if wrong:
            errors.append([file,line,col,name,wrong,hits])
    write(out/'meta-errors.json',errors)
    write(out/'meta-files.json',files)
    return dict(digest=sha256(path.read_bytes()).hexdigest(),files=len(paths),totals=totals)


def run(out):
    out.mkdir(parents=True,exist_ok=True)
    before = fingerprint()
    with Parser() as parser:
        comparison = shared(parser,out)
        worker = parser._proc
        meta_result = reflection(parser,out)
        previous = legacy(parser,out/'abseil')
        newer = views(parser,out/'stl')
        if parser._proc is not worker or worker.poll() is not None or before!=fingerprint():
            raise RuntimeError('Backend or worker changed during comparison')
    write(out/'summary.json',dict(version=before,shared=comparison,abseil=previous,stl=newer,
                                 reflection=meta_result))
    print('Kwon',before['kwon'],before['sha256'])
    for m,row in comparison['totals'].items():
        print(m,{k:dict(row[k]) for k in ('msvc','clang','union','same_target')})
    print('Abseil',dict(previous))


if __name__=='__main__':
    if len(sys.argv)!=2 or not sys.argv[1].isidentifier():
        raise SystemExit('usage: standard_matrix.py LABEL')
    run(OUTPUT/sys.argv[1])
