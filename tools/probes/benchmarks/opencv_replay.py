"""Rerun whole OpenCV files, including previously correct sites, in a new pass."""
import argparse, hashlib, sys, time
from concurrent.futures import ProcessPoolExecutor, wait, FIRST_COMPLETED
import opencv_full as full
from opencv_sites import connect, MAN, HOME, Path

def setup(folder,label):
    if folder:sys.path.insert(0,folder)
    full.init('kwon',label)

def digest(folder):
    import opencv_full
    root=Path(opencv_full.__file__).resolve().parent
    h=hashlib.sha256()
    for f in (Path(opencv_full.__file__),root/'opencv_sites.py',root/'opencv_inputs.py',
              root/'opencv_provider.py',*sorted(root.parent.glob('*.py'))):
        if folder and f.parent==root.parent and (Path(folder)/f.name).is_file():
            f=Path(folder)/f.name
        h.update(f.name.encode()+b'\0'+f.read_bytes())
    return h.hexdigest()

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('label')
    parser.add_argument('--against', default='kwon089')
    parser.add_argument('--overlay')
    parser.add_argument('-j', type=int, default=3)
    parser.add_argument('--follow',type=int)
    parser.add_argument('--file',action='append')
    parser.add_argument('--all',action='store_true')
    a=parser.parse_args()
    db=connect()
    folder=str(Path(a.overlay).resolve()) if a.overlay else None
    key=(a.label,digest(folder),MAN['digest'])
    with db:db.execute('INSERT OR IGNORE INTO passes(name,digest,snapshot) VALUES(?,?,?)',key)
    if db.execute('SELECT name,digest,snapshot FROM passes WHERE name=?',(a.label,)).fetchone()!=key:
        raise ValueError('Cannot reuse pass for different inputs or code')
    total=db.execute("SELECT count(*) FROM files WHERE scope='cpp'").fetchone()[0]
    pending={}
    done_files={x[0] for x in db.execute('SELECT file FROM runs WHERE pass=?',(a.label,))}
    start=time.monotonic()
    with ProcessPoolExecutor(a.j,initializer=setup,initargs=(folder,a.label)) as pool:
        while True:
            if digest(folder)!=key[1]:raise RuntimeError('Source changed during replay')
            complete=db.execute("SELECT count(*) FROM compared WHERE engine=? and oracle='reference1'",(a.against,)).fetchone()[0]
            query="SELECT id,path,sha,n FROM files WHERE scope='cpp'"
            params=()
            if not a.file and not a.all:
                query+=""" AND id IN (SELECT DISTINCT s.file FROM comparisons c CROSS JOIN sites s ON s.id=c.site
                    WHERE c.engine=? AND c.oracle='reference1' AND c.evidence='ref' AND c.result NOT IN ('exact','same_usr'))"""
                params=(a.against,)
            items=[row for row in db.execute(query+' ORDER BY n DESC',params)
                if row[0] not in done_files and (not a.file or any(x in row[1] for x in a.file))]
            if items:print('replay',len(items),'files',sum(x[3] for x in items),'queries',flush=True)
            pending={pool.submit(full.one,item):item for item in items}
            while pending:
                finished,_=wait(pending,return_when=FIRST_COMPLETED)
                for result in finished:
                    item=pending.pop(result)
                    path,n,error=result.result()
                    if error:raise RuntimeError(path+' '+error)
                    done_files.add(item[0])
                if len(done_files)%20==0 or not pending:
                    print('done',len(done_files),'seconds',round(time.monotonic()-start,1),flush=True)
            if not a.follow or complete==total:break
            time.sleep(a.follow)

if __name__=='__main__':main()
