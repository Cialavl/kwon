"""Exercise the fast binding parser in isolation, before any compiler or editor tree request."""
from opencv_built import *
import opencv_built as suite
import run_version
from semantic_server import Project

def one(row):
    i,name,hash_,n,old,group=row
    p=SRC/name
    project=Project(suite.parser,'',immutable=True)
    project.local_modules.select((str(BUILD),'Release',''),str(SRC))
    project.local_modules.sources[SRC]=suite.index
    start=time.perf_counter()
    u=project.change(str(p),read(p,hash_),1)
    t=u.binding_tree
    assert t is u.tree and not getattr(t,'editor_frontend',None)
    return i,name,group,old,len(t.diagnostics),len(u.declarations),sum(1 for _ in t.root.walk()),round(time.perf_counter()-start,3),pack(t.diagnostics),pack(t.adaptations),pack(getattr(t,'context_notes',[]))

def selected(db,args):
    data=configured_data(db)
    todos=db.execute("""select f.id,f.path,f.sha,f.n,json_extract(r.meta,'$.binding_diagnostics'),json_extract(a.meta,'$.group')
            from files f join runs r on r.file=f.id and r.label='kwon093final'
            join runs a on a.file=f.id and a.label='llvm092' order by 5 desc,f.id""").fetchall()
    if len(todos)!=data['files'] or any(row[4] is None or row[5] is None for row in todos):
        raise ValueError('Missing OpenCV reference or build classification')
    if args.retry:
        retry=sqlite3.connect((HOME/(args.retry+'.sqlite3')).as_uri()+'?mode=ro',uri=True)
        try:
            keys={r[0]:r[1] for r in retry.execute('select id,name from files where remaining>0')}
        finally:retry.close()
        todos=[r for r in todos if r[0] in keys]
        if {r[0]:r[1] for r in todos}!=keys:raise ValueError('Retry file set does not match project')
    elif not args.all:todos=[r for r in todos if r[4]]
    if not todos:raise ValueError('Empty selection')
    data.update(protocol='opencv-binding-v1',scope='all' if args.all else 'subset',
                selected=len(todos),selection=run_version.digest(todos))
    return todos,data

def main(args):
    if args.retry and args.all:raise ValueError('Choose either --all or --retry')
    for name in (args.label,args.retry):
        if name is not None and not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,79}',name):
            raise ValueError('Use a simple run label')
    out=HOME/(args.label+'.sqlite3')
    db=connect()
    todos,data=selected(db,args)
    stamp=run_version.measurement('opencv-fast',data)
    out.touch(exist_ok=False)
    dest=sqlite3.connect(out)
    with dest:
        dest.execute('BEGIN IMMEDIATE')
        run_version.register(dest,args.label,stamp)
        dest.execute('create table files(id primary key,name,role,old,remaining,symbols,nodes,seconds,errors,adaptations,notes)')
    start=time.perf_counter()
    print('Files',len(todos),flush=True)
    with ProcessPoolExecutor(args.j,initializer=suite.init,initargs=('kwon',args.label)) as pool:
        tasks={pool.submit(one,row):row for row in todos}
        for n,t in enumerate(as_completed(tasks),1):
            try:row=t.result()
            except Exception:
                print(tasks[t],flush=True)
                raise
            with dest:dest.execute('insert into files values (?,?,?,?,?,?,?,?,?,?,?)',row)
            if n%100==0:print(n,round(time.perf_counter()-start,1),flush=True)
    if sorted(r[0] for r in todos)!=[r[0] for r in dest.execute('select id from files order by id')]:
        raise ValueError('Incomplete file coverage')
    final=run_version.measurement('opencv-fast',selected(db,args)[1],save=False)
    run_version.finish(dest,args.label,final,full=args.all)
    print(dest.execute('select role,count(*),sum(old),sum(remaining),sum(remaining>0),sum(symbols) from files group by role').fetchall())
    print('Elapsed',round(time.perf_counter()-start,1))
    dest.close()
    db.close()

if __name__=='__main__':
    a=argparse.ArgumentParser()
    a.add_argument('label')
    a.add_argument('--retry')
    a.add_argument('--all',action='store_true')
    a.add_argument('-j',type=int,default=12)
    main(a.parse_args())
