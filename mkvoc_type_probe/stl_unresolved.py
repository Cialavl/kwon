"""Exercise unscored usages without inventing a single correct destination."""
from collections import Counter
import argparse
from concurrent.futures import ProcessPoolExecutor,as_completed
import gc
import json
from pathlib import Path
import time

from cpp_ast import Parser
from cpp_clang_api import runtime
from semantic_server import Project
from stl_reference import OUT,profile,source,SPECIAL,save
import voc_clang


def probe(task):
    file,path,records,folder = task
    results = []
    counts = Counter()
    with Parser() as parser:
        project = Project(parser,'')
        project.change(str(path),path.read_text(encoding='utf-8-sig',errors='replace'),1)
        for line,col,word,kind in records:
            try:
                hits = project.request(dict(op='definition',path=str(path),version=1,
                                           line=line,character=col+len(word)//2)) or []
                actual = [[h['path'],h['range']['start']['line'],h['range']['start']['character']] for h in hits]
                status = 'has_location' if hits else 'no_location'
            except Exception as error:
                status,actual = 'error',[str(error)]
            counts[status] += 1
            results.append([line,col,word,kind,status,actual])
    save(folder/file,dict(path=str(path),counts=counts,rows=results))
    gc.collect()
    return file,counts


def main():
    from stl_history import backend_digest,stl_stamp
    from run_version import same_run
    cli = argparse.ArgumentParser()
    cli.add_argument('--folder',default='unverified')
    from cpp_dependencies import worker_budget
    cli.add_argument('--jobs',type=int,default=3)
    args = cli.parse_args()
    folder = OUT/args.folder
    version = stl_stamp(OUT)
    build = backend_digest()
    voc_clang.dlls,voc_clang.ci,voc_clang.idx = runtime()
    tu,errors = profile(source())
    if errors:
        raise RuntimeError(errors[:3])
    tasks = []
    manifest = json.loads((OUT/'manifest.json').read_bytes())
    excluded = Counter()
    for info in manifest['files']:
        file = info['name']
        data = json.loads((OUT/'reviewed'/file).read_bytes())
        path = Path(info['path'])
        view = profile('#include <'+path.name+'>\n')[0] if path.name in SPECIAL else tu
        inactive = {l for a,b in voc_clang.skipped(view,path) for l in range(a-1,b)}
        rows = []
        for line,col,word,kind in data['unresolved']:
            if line in inactive:
                excluded['skipped'] += 1
            elif kind in ('CXX_METHOD','PREPROCESSING_DIRECTIVE'):
                excluded[kind] += 1
            else:
                rows.append([line,col,word,kind])
        if rows:
            tasks.append((file,path,rows,folder))
    start = time.monotonic()
    total = Counter()
    with ProcessPoolExecutor(max_workers=worker_budget(args.jobs)) as pool:
        futures = [pool.submit(probe,t) for t in sorted(tasks,key=lambda t:-len(t[2]))]
        for i,f in enumerate(as_completed(futures)):
            file,counts = f.result()
            total.update(counts)
            if i%10==0:
                print(i,file,total,round(time.monotonic()-start,1),flush=True)
    print(total,excluded)
    if build!=backend_digest():
        raise RuntimeError('Backend or SDK index changed during supplemental queries')
    same_run(version,stl_stamp(OUT,save=False))
    save(folder/'summary.json',dict(queried=total,excluded=excluded,backend=build,version=version))


if __name__=='__main__':
    main()
