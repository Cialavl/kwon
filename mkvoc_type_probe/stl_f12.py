"""Exercise editor definition requests and compare complete physical destination sets."""
import argparse
import atexit
from collections import Counter,defaultdict
from concurrent.futures import ProcessPoolExecutor,as_completed
import gc
import hashlib
import json
from pathlib import Path
import time
import traceback

from cpp_ast import Parser
from semantic_server import Project
from stl_reference import OUT,REF,save
from cpp_dependencies import worker_budget

parser = None


def test(task):
    global parser
    name,folder,subset,reference = task
    reference_bytes = (reference/name).read_bytes()
    rec = json.loads(reference_bytes)
    path = Path(rec['path'])
    text = path.read_text(encoding='utf-8-sig',errors='replace')
    files = {Path(p):i for i,p in enumerate(rec['paths'])}
    checks = defaultdict(Counter)
    changes = {(l,c):original for l,c,w,original,choice,reason in rec.get('decisions',())}
    raw = Counter()
    failed = []
    errors = []
    if parser is None:
        parser = Parser()
        parser.__enter__()
        atexit.register(parser.__exit__,None,None,None)
    project = Project(parser,'')
    start = time.monotonic()
    try:
        project.change(str(path),text,1)
        fatal = None
    except Exception:
        fatal = traceback.format_exc()
        errors.append(fatal)
    for line,col,word,group,expected in rec['rows']:
        if subset is not None and (line,col) not in subset:
            continue
        status = 'error'
        actual = []
        if fatal is None:
            try:
                result = project.request(dict(op='definition',path=str(path),version=1,
                    line=line,character=col+(len(word)//2))) or []
                for hit in result:
                    dest = Path(hit['path'])
                    pt = hit['range']['start']
                    actual.append((files.setdefault(dest,len(files)),pt['line'],pt['character']))
                actual = [list(x) for x in sorted(set(actual))]
                if actual==expected:
                    status = 'match'
                elif not actual:
                    status = 'missing'
                elif any(t in expected for t in actual):
                    status = 'set'
                else:
                    status = 'wrong'
            except Exception:
                if len(errors)<3:
                    errors.append(traceback.format_exc())
        checks[group][status] += 1
        raw['match' if actual==changes.get((line,col),expected) else 'different'] += 1
        if status!='match':
            failed.append([line,col,word,group,expected,actual,status])
    save(folder/name,dict(path=str(path),paths=list(map(str,files)),checks=checks,raw=raw,
                          reference_sha256=hashlib.sha256(reference_bytes).hexdigest(),
                          scope='full' if subset is None else 'previous',
                          differences=failed,errors=errors))
    gc.collect()
    return path.name,checks,len(failed),round(time.monotonic()-start,2)


def main():
    from stl_history import backend_digest,stl_stamp
    from run_version import same_run
    cli = argparse.ArgumentParser()
    cli.add_argument('run')
    cli.add_argument('--jobs',type=int,default=5)
    cli.add_argument('--only',nargs='+')
    cli.add_argument('--previous')
    cli.add_argument('--resume',action='store_true')
    cli.add_argument('--reviewed',action='store_true')
    args = cli.parse_args()
    full = not (args.only or args.previous or args.resume)
    version = stl_stamp(OUT) if full and args.reviewed else None
    build = backend_digest()
    folder = OUT/args.run
    info = json.loads((OUT/'manifest.json').read_bytes())
    tasks = []
    for row in info['files']:
        name = row['name']
        path = Path(row['path'])
        if args.only and path.name not in args.only:
            continue
        if path.stat().st_mtime_ns!=row['time'] or path.stat().st_size!=row['size']:
            raise RuntimeError('Changed header '+str(path))
        if args.resume and (folder/name).is_file():
            continue
        subset = None
        if args.previous:
            old = json.loads((OUT/args.previous/name).read_bytes())
            subset = {(r[0],r[1]) for r in old['differences']}
            if not subset:
                continue
        tasks.append((name,folder,subset,OUT/'reviewed' if args.reviewed else REF))
    start = time.monotonic()
    with ProcessPoolExecutor(max_workers=worker_budget(args.jobs)) as pool:
        futures = {pool.submit(test,t):t[0] for t in tasks}
        for i,future in enumerate(as_completed(futures)):
            label,counts,n,elapsed = future.result()
            if n or i%20==0:
                print(i+1,label,n,elapsed,flush=True)
    totals = defaultdict(Counter)
    raw = Counter()
    count = 0
    for row in info['files']:
        file = folder/row['name']
        if file.is_file():
            rec = json.loads(file.read_bytes())
            raw.update(rec['raw'])
            for group,checks in rec['checks'].items():
                totals[group].update(checks)
            count += 1
    print(count,'files',totals,'seconds',round(time.monotonic()-start,1))
    if build!=backend_digest():
        raise RuntimeError('Backend or SDK index changed during F12 queries')
    if version:
        same_run(version,stl_stamp(OUT,save=False))
    save(folder/'counts.json',dict(files=count,results=totals,raw=raw,backend=build,
                                  complete=full,version=version))
    if not args.only and not args.previous:
        expected = (json.loads((OUT/'review.json').read_bytes())['targets']
                    if args.reviewed else info['counts'])
        if count!=len(info['files']) or {g:v.total() for g,v in totals.items()}!=expected:
            raise RuntimeError('Incomplete header or reference coverage')
        if any(v['match']*1000<v.total()*999 for v in totals.values()):
            raise SystemExit(1)


if __name__=='__main__':
    main()
