"""Resumable file transactions. Each pass owns only its own result rows."""
import argparse,hashlib,time,os,traceback,sys,gc
from concurrent.futures import ProcessPoolExecutor,wait,FIRST_COMPLETED
from collections import Counter
from opencv_sites import BASE,MAN,HOME,connect,text_of,schema,Path,json

def compact(value):
    return json.dumps(value,ensure_ascii=False,separators=(',',':')) if value else None

def fingerprint(engine):
    folder=Path(__file__).resolve().parent
    files=[Path(__file__),folder/'opencv_sites.py',folder/'opencv_inputs.py']
    if engine=='llvm':
        files+=[folder/'opencv_oracle.py',folder.parent/'cpp_clang_api.py']
    else:
        files+=[folder/'opencv_provider.py',*sorted(folder.parent.glob('*.py'))]
    sha=hashlib.sha256()
    for f in files:sha.update(f.name.encode()+b'\0'+f.read_bytes())
    return sha.hexdigest()

def init(engine,label):
    global run,db,passname
    db=connect()
    passname=label
    if engine=='llvm':
        from opencv_oracle import run
    else:
        from opencv_provider import run,setup
        setup()

def one(item):
    file,path,sha,n=item
    started=time.perf_counter()
    text=text_of(path,sha)
    sites=db.execute('SELECT id,off,line,col,word,role FROM sites WHERE file=? ORDER BY off',(file,)).fetchall()
    try:
        rows,info=run(BASE/path,text,sites)
        if len(rows)!=n or {r[0] for r in rows}!={s[0] for s in sites}:raise ValueError('Incomplete result '+path)
        if text_of(path,sha)!=text:raise ValueError('File changed')
    except Exception:
        return path,0,traceback.format_exc()[-1000:]
    data=[(passname,sid,state,compact(targets),compact(notes)) for sid,state,targets,notes in rows]
    elapsed=round(time.perf_counter()-started,3)
    with db:
        db.executemany('INSERT INTO results VALUES(?,?,?,?,?)',data)
        db.execute('INSERT INTO runs VALUES(?,?,?,?,?)',(passname,file,n,elapsed,compact(info)))
    if n>=1000:gc.collect()
    return path,n,None

def main():
    cli=argparse.ArgumentParser()
    cli.add_argument('engine',choices=['llvm','kwon'])
    cli.add_argument('passname')
    cli.add_argument('-j',type=int,default=6)
    cli.add_argument('--file',default='')
    cli.add_argument('--limit',type=int)
    args=cli.parse_args()
    db=connect()
    schema(db)
    engine=args.engine
    label=args.passname
    key=(label,fingerprint(engine),MAN['digest'])
    with db:db.execute('INSERT OR IGNORE INTO passes(name,digest,snapshot) VALUES(?,?,?)',key)
    if tuple(db.execute('SELECT name,digest,snapshot FROM passes WHERE name=?',(label,)).fetchone())!=key:
        raise ValueError('Pass already has different code or inputs')
    items=db.execute("""SELECT id,path,sha,n FROM files WHERE scope='cpp' AND path LIKE ? AND
       NOT EXISTS (SELECT 1 FROM runs WHERE pass=? AND file=files.id) ORDER BY (n>30000), (id*997)%4001""",
       ('%'+args.file+'%',label)).fetchall()[:args.limit]
    print(label,len(items),sum(x[3] for x in items),key[1],flush=True)
    if not items:return
    start=last=time.monotonic()
    count=total=failures=0
    with ProcessPoolExecutor(args.j,initializer=init,initargs=(engine,label)) as pool:
        remaining=iter(items)
        pending={}
        def add():
            item=next(remaining,None)
            if item:pending[pool.submit(one,item)]=item
        for _ in range(args.j*2):add()
        while pending:
            done,_=wait(pending,timeout=15,return_when=FIRST_COMPLETED)
            for task in done:
                item=pending.pop(task)
                path,n,error=task.result()
                if error:
                    print('failed',path,error,flush=True)
                    failures+=1
                else:
                    count+=1
                    total+=n
                if failures>=10 and not count:raise RuntimeError('Worker failure')
                add()
            now=time.monotonic()
            if now-last>=15 or not pending or count==1:
                print('files',count,'sites',total,'failed',failures,'seconds',round(now-start,1),flush=True)
                last=now
    if failures:raise SystemExit(1)

if __name__=='__main__':main()
