"""Measure the actual Kwon buffer parser + per-file symbol table without build settings."""
import argparse, atexit, csv, gc, hashlib, json, time
from concurrent.futures import ProcessPoolExecutor,as_completed
from collections import Counter
from pathlib import Path
from opencv_inputs import OUT,SRC,save,inputs as load_inputs
from cpp_ast import Parser
from cpp_symbols import Unit
from cpp_environment import environment,extract

def init(root,arguments,auto=False):
    global worker,base,profile,inventory
    from cpp_source_context import SourceIndex
    inventory=SourceIndex(root) if auto else None
    worker=Parser()
    atexit.register(worker.close)
    base=root
    profile=extract(arguments,root,root/'build/compile_commands.json') if arguments else None

def process(row):
    start=time.perf_counter()
    result=dict(path=row['path'],group=row['group'],lines=row['lines'],unit=row['unit'])
    try:
        file=base/row['path']
        data=file.read_bytes()
        if hashlib.sha256(data).hexdigest()!=row['sha256']:raise ValueError('Changed input')
        if not profile and environment(file).build:raise ValueError('Unexpected build context')
        text=data.decode('utf-8-sig')
        env=inventory.profile(file,text=text) if inventory else profile
        tree=worker.parse(text,file,env)
        unit=Unit(tree,file)
        result.update(nodes=sum(1 for _ in tree.root.walk()),declarations=len(unit.declarations),
                      diagnostics=tree.diagnostics,headers=len(tree.headers),external=len(tree.external_headers))
        del unit,tree
    except Exception as exc:
        result.update(error=type(exc).__name__+': '+str(exc)[:470])
    result['ms']=round((time.perf_counter()-start)*1000,3)
    if row['bytes']>120000:gc.collect()
    return result

def run(jobs,configured,auto=False):
    inputs=load_inputs(configured)
    root=SRC if configured else Path(inputs['source'])
    folder=OUT/('auto' if auto else 'configured' if configured else 'source')
    folder.mkdir(parents=True,exist_ok=True)
    rows=sorted(inputs['files'],key=lambda r:-r['bytes'])
    started=time.perf_counter()
    counts=Counter()
    errors=[]
    messages=Counter()
    per_group={}
    latencies=[]
    with ProcessPoolExecutor(jobs,initializer=init,initargs=(root,inputs['arguments'] if configured else None,auto)) as pool, \
            (folder/'buffers.jsonl').open('w',encoding='utf8') as out,\
            (folder/'diagnostics.csv').open('w',encoding='utf-8-sig',newline='') as diag:
        wr=csv.writer(diag)
        wr.writerow(['file','line','column','category','message'])
        futures=[pool.submit(process,r) for r in rows]
        for t in as_completed(futures):
            row=t.result()
            print(json.dumps(row,ensure_ascii=False),file=out,flush=True)
            latencies.append(row['ms'])
            diags=row.get('diagnostics',[])
            if 'error' in row:errors.append(row)
            for d in diags:
                wr.writerow([row['path'],*d['span'][:2],d['category'],d['message']])
                messages[d['message']]+=1
            values=dict(files=1,lines=row['lines'],trees=int('nodes' in row),nodes=row.get('nodes',0),
                        declarations=row.get('declarations',0),diagnostics=len(diags),
                        affected=int(bool(diags)),clean=int(not diags and 'error' not in row))
            counts.update(values)
            per_group.setdefault(row['group'],Counter()).update(values)
            if counts['files']%100==0 or counts['files']<5:
                print('buffers',counts['files'],'failed',len(errors),'diagnostics',counts['diagnostics'],'s',round(time.perf_counter()-started,1),flush=True)
    elapsed=time.perf_counter()-started
    latencies.sort()
    summary=dict(root=str(root),auto=auto,configured=configured,snapshot=inputs['digest'],workers=jobs,
                 seconds=round(elapsed,3),totals=counts,groups=per_group,exceptions=errors,
                 p95_ms=latencies[(len(rows)*95+99)//100-1],common=messages.most_common(16))
    save(folder/'buffers.json',summary)
    print('Total',counts,'errors',len(errors),'seconds',round(elapsed,2))

if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('--jobs',type=int,default=6)
    mode=cli.add_mutually_exclusive_group()
    mode.add_argument('--auto',action='store_true')
    mode.add_argument('--configured',action='store_true')
    args=cli.parse_args()
    run(args.jobs,args.configured,args.auto)
