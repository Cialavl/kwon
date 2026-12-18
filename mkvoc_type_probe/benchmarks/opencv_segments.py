"""Query ranges in parallel, always loading the entire unchanged TU. Check overlapping requests."""
import argparse,sys,time,json,hashlib,math
from concurrent.futures import ProcessPoolExecutor,as_completed
import opencv_full as full
from opencv_replay import digest,setup
from opencv_sites import BASE,HOME,MAN,Path,connect,text_of
WING=4

def segment(item):
    label,file,path,sha,part,start,stop=item
    db=full.db
    text=text_of(path,sha)
    lo=max(0,start-WING)
    sites=db.execute("""SELECT id,off,line,col,word,role FROM sites
                     WHERE file=? ORDER BY off LIMIT ? OFFSET ?""",(file,stop+WING-lo,lo)).fetchall()
    rows,info=full.run(BASE/path,text,sites)
    if [s[0] for s in sites]!=[r[0] for r in rows] or text_of(path,sha)!=text:
        raise ValueError('Site set changed')
    with db:
        db.executemany("INSERT INTO segments VALUES(?,?,?,?,?,?,?,?)",
           ((label,file,part,lo+i,sid,state,full.compact(targets),full.compact(extra))
            for i,(sid,state,targets,extra) in enumerate(rows)))
    return part,len(rows),info

def main():
    p=argparse.ArgumentParser()
    p.add_argument('label')
    p.add_argument('file')
    p.add_argument('--overlay')
    p.add_argument('--parts',type=int,default=24)
    p.add_argument('-j',type=int,default=7)
    a=p.parse_args()
    folder=str(Path(a.overlay).resolve()) if a.overlay else None
    db=connect()
    label=a.label
    f,sha,n=db.execute("SELECT id,sha,n FROM files WHERE path=? AND scope='cpp'",(a.file,)).fetchone()
    fp=digest(folder)
    db.executescript("""
    CREATE TABLE IF NOT EXISTS segment_config(pass TEXT,file INT,parts INTEGER,runner TEXT,PRIMARY KEY(pass,file)) WITHOUT ROWID;
    CREATE TABLE IF NOT EXISTS segments(pass TEXT,file INT,part INT,seq INT,site INT,state TEXT,targets TEXT,details TEXT,
                                        PRIMARY KEY(pass,file,part,seq)) WITHOUT ROWID;
    """)
    code=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    with db:
        db.execute("INSERT OR IGNORE INTO passes(name,digest,snapshot) VALUES(?,?,?)",(label,fp,MAN['digest']))
        db.execute('INSERT OR IGNORE INTO segment_config VALUES(?,?,?,?)',(label,f,a.parts,code))
        if db.execute("SELECT digest,snapshot FROM passes WHERE name=?",(label,)).fetchone()!=(fp,MAN['digest']):
            raise ValueError('Different implementation')
        if db.execute('SELECT parts,runner FROM segment_config WHERE pass=? AND file=?',(label,f)).fetchone()!=(a.parts,code):
            raise ValueError('Different ranges')
    if db.execute('SELECT 1 FROM runs WHERE pass=? AND file=?',(label,f)).fetchone():return
    from cpp_inactive import DIRECTIVE
    import bisect
    t=text_of(a.file,sha)
    controls=[m.start() for m in DIRECTIVE.finditer(t)]
    offsets=[r[0] for r in db.execute('SELECT off FROM sites WHERE file=? ORDER BY off',(f,))]
    # Large numbers of conditional arms are usually more expensive than simple tokens.
    costs=[i+180*bisect.bisect_right(controls,x) for i,x in enumerate(offsets)]
    cuts=[0]+[bisect.bisect_left(costs,i*costs[-1]/a.parts) for i in range(1,a.parts)]+[n]
    done={r[0] for r in db.execute('SELECT DISTINCT part FROM segments WHERE pass=? AND file=?',(label,f))}
    started=time.perf_counter()
    with ProcessPoolExecutor(a.j,initializer=setup,initargs=(folder,label)) as pool:
        jobs=[pool.submit(segment,(label,f,a.file,sha,i,start,end)) for i,(start,end) in
              enumerate(zip(cuts,cuts[1:])) if i not in done and end>start]
        for task in as_completed(jobs):print(task.result(),flush=True)
    if digest(folder)!=fp:raise ValueError('Code changed')
    data={}
    for seq,sid,state,targets,extra in db.execute("SELECT seq,site,state,targets,details FROM segments WHERE pass=? AND file=?",(label,f)):
        entry=(sid,state,targets,extra)
        if data.setdefault(seq,entry)!=entry:raise ValueError('Inconsistent overlap '+str(sid))
    expected=[r[0] for r in db.execute('SELECT id FROM sites WHERE file=? ORDER BY off',(f,))]
    if len(data)!=n or [data[i][0] for i in range(n)]!=expected:raise ValueError('Missing sites')
    notes={'errors':sum(r[1]=='error' for r in data.values()),'parts':a.parts,'overlap':WING,'checked':True}
    with db:
        db.executemany("INSERT INTO results VALUES(?,?,?,?,?)",((label,*r) for r in data.values()))
        db.execute("INSERT INTO runs VALUES(?,?,?,?,?)",(label,f,n,round(time.perf_counter()-started,2),full.compact(notes)))
    print(n,notes)

if __name__=='__main__':main()
