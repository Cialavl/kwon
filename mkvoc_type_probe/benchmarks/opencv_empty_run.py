"""Resume completed file transactions on the empty project snapshot."""
import argparse,hashlib,sys,time,json,traceback
from concurrent.futures import ProcessPoolExecutor,as_completed
from opencv_empty import BASE,HOME,Path,connect,load
def initialize(engine,label):
    global db,run,name
    name=label
    db=connect()
    if engine=='llvm':
        from opencv_empty_oracle import run
    else:
        from opencv_empty_provider import run,setup
        setup()

def encode(v):return json.dumps(v,ensure_ascii=False,separators=(',',':')) if v else None

def task(args):
    fid,path,sha,n=args
    start=time.perf_counter()
    try:
        text=load(path,sha)
        sites=db.execute('select id,off,line,col,word,role from sites where file=? order by off',(fid,)).fetchall()
        result,details=run(BASE/path,text,sites)
        assert len(result)==n and [x[0] for x in sites]==[x[0] for x in result]
        assert text==load(path,sha)
        rows=[(name,s,state,encode(targets),encode(info)) for s,state,targets,info in result]
        with db:
            db.executemany('insert into results values(?,?,?,?,?)',rows)
            db.execute('insert into runs values(?,?,?,?,?)',(name,fid,n,round(time.perf_counter()-start,3),encode(details)))
        return n,None
    except Exception:return 0,(path,traceback.format_exc()[-1200:])

def digest(engine):
    root=Path(__file__).parent
    scripts=[Path(__file__),root/'opencv_empty.py',root.parent/'cpp_clang_api.py']
    if engine=='llvm':scripts.extend([root/'opencv_empty_oracle.py',root/'opencv_oracle.py'])
    else:scripts.extend([root/'opencv_empty_provider.py',*sorted(root.parent.glob('*.py'))])
    h=hashlib.sha256()
    for f in scripts:h.update(f.name.encode()+b'\0'+f.read_bytes())
    return h.hexdigest()

def main():
    cli=argparse.ArgumentParser()
    cli.add_argument('engine',choices=['llvm','kwon'])
    cli.add_argument('name')
    cli.add_argument('-j',type=int,default=7)
    cli.add_argument('--file',action='append',default=[])
    cli.add_argument('--list',type=Path)
    args=cli.parse_args()
    db=connect()
    manifest=json.loads((HOME/'snapshot.json').read_bytes())
    if db.execute('select digest from snapshot').fetchone()!=(manifest['digest'],):raise ValueError('snapshot')
    k=digest(args.engine)
    with db:db.execute('insert or ignore into passes(name,digest) values(?,?)',(args.name,k))
    if db.execute('select digest from passes where name=?',(args.name,)).fetchone()!=(k,):raise ValueError('New code requires a separate pass')
    items=db.execute("""select id,path,sha,n from files where not exists(select 1 from runs where pass=? and file=id) order by n desc""",(args.name,)).fetchall()
    if args.file:items=[i for i in items if any(x in i[1] for x in args.file)]
    if args.list:
        names=set(args.list.read_text('utf8').splitlines())
        items=[i for i in items if i[1] in names]
    start=time.monotonic()
    print(args.name,len(items),sum(r[-1] for r in items),flush=True)
    errors=total=0
    with ProcessPoolExecutor(args.j,initializer=initialize,initargs=(args.engine,args.name)) as pool:
        jobs=[pool.submit(task,r) for r in items]
        for i,future in enumerate(as_completed(jobs),1):
            n,error=future.result()
            if error:
                print(error,flush=True)
                errors+=1
            total+=n
            if i%200==0 or i==len(items):print(i,total,errors,round(time.monotonic()-start,2),flush=True)
    if errors:raise SystemExit(1)
    if digest(args.engine)!=k:raise ValueError('Code changed during run')

if __name__=='__main__':main()
