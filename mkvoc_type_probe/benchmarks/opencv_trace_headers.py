"""Run the regular OpenCV F12 engine for all built headers with a staged source delta.
The full runner can continue on the installed sources only if their SHA256 matches.
"""
from opencv_built import *
import opencv_built

DELTA=('cpp_header_index.py','cpp_live_branches.py','cpp_expansion_links.py')

def revision(stage):
    bench=Path(opencv_built.__file__).resolve().parent
    root=bench.parent
    files={p.name:p for p in root.glob('*.py')}
    if stage:
        for k in DELTA:files[k]=stage/k
    paths=[bench/'opencv_built.py',bench/'opencv_built_llvm.py',bench/'opencv_oracle.py',
           root/'ast_frontend/worker.cjs',*(files[k] for k in sorted(files,key=lambda name:Path(name)))]
    return hashlib.sha256(pack([(p.name,sha(p)) for p in paths]).encode()).hexdigest()

def start(stage,label):
    if stage:sys.path.insert(0,str(stage))
    init('kwon',label)
    import cpp_live_branches,cpp_header_index,cpp_expansion_links
    if stage and any(Path(m.__file__).parent!=stage for m in (cpp_live_branches,cpp_header_index,cpp_expansion_links)):
        raise RuntimeError('Unexpected code loaded')

def headers(label,stage,jobs,prefix):
    import csv
    db=connect()
    version=revision(stage)
    with (HOME/(prefix+'-files.csv')).open(encoding='utf-8-sig',newline='') as stream:
        included={e['path'] for e in csv.DictReader(stream) if e['role']=='included'}
    if db.execute('select build from identity').fetchone()!=(seal(),):raise ValueError('Stale input')
    with db:
        db.execute("insert or ignore into passes(label,engine,digest) values(?,'kwon',?)",(label,version))
        if db.execute("select digest from passes where label=?",(label,)).fetchone()!=(version,):raise ValueError('Changed code')
    todo=[r for r in db.execute('select id,path,sha,n from files f where not exists(select 1 from runs where label=? and file=f.id) order by n desc',(label,)) if r[1] in included]
    print('Header sources',len(included),'queue',len(todo),'sha256',version,flush=True)
    t=time.perf_counter()
    total=0
    with ProcessPoolExecutor(jobs,initializer=start,initargs=(stage,label)) as pool:
        jobs=[pool.submit(job,r) for r in todo]
        for k,future in enumerate(as_completed(jobs),1):
            n,errors,failure=future.result()
            if failure or errors:raise RuntimeError(failure or errors)
            total+=n
            if k<3 or k%25==0 or k==len(todo):print(k,len(todo),total,round(time.perf_counter()-t,1),flush=True)
    if version!=revision(stage) or db.execute('select build from identity').fetchone()!=(seal(),):raise ValueError('Input changed')
    done={p for p,n,s in db.execute('select f.path,f.n,r.n from files f join runs r on r.file=f.id and label=?',(label,)) if n==s}
    if not included<=done:raise ValueError('Incomplete header pass')

if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('--label',required=True)
    cli.add_argument('--prefix',default='activity092')
    cli.add_argument('--stage',type=Path)
    cli.add_argument('-j',type=int,default=5)
    opt=cli.parse_args()
    headers(opt.label,opt.stage.resolve() if opt.stage else None,opt.j,opt.prefix)
