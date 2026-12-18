"""Isolated OpenCV corpus. Only project inputs, never historical resolution data."""
from pathlib import Path
import sys,hashlib,json,os,sqlite3,time
from opencv_inputs import OUT,inputs,save
from fixed_corpus import paths
from cpp23_tokens import tokenize
from opencv_sites import points
HOME=OUT/'empty'
BASE=HOME/'src'
MAN=inputs()
ORIGINAL=Path(MAN['source'])
VENDOR={'3rdparty','third_party','third-party','thirdparty','vendor','external','_deps'}
def own(path):
    return not (VENDOR.intersection(x.lower() for x in path.parts) or path.name in ('ts_gtest.h','ts_gtest.cpp'))

def connect():
    db=sqlite3.connect(HOME/'source.sqlite3',timeout=120)
    db.executescript("""PRAGMA journal_mode=WAL;PRAGMA synchronous=NORMAL;PRAGMA foreign_keys=ON;PRAGMA busy_timeout=120000;""")
    return db

def load(path,sha):
    raw=(BASE/path).read_bytes()
    if hashlib.sha256(raw).hexdigest()!=sha:raise ValueError('Modified file '+path)
    return raw.decode('utf-8-sig',errors='replace').replace('\r\n','\n')

def prepare():
    files={r['path']:r for r in MAN['files'] if own(Path(r['path']))}
    allfiles=set(files)
    for folder,dirs,names in os.walk(ORIGINAL):
        base=Path(folder)
        dirs[:]=[d for d in dirs if not d.startswith('.') and d not in ('build','out')
                 and not (base/d).is_symlink() and not (base/d).is_junction() and own((base/d).relative_to(ORIGINAL))]
        for name in names:
            if name=='CMakeLists.txt' or name.endswith(('.cmake','.h.in','.hpp.in')):
                allfiles.add((base/name).relative_to(ORIGINAL).as_posix())
    HOME.mkdir(parents=True,exist_ok=True)
    manifest=[]
    for name in sorted(allfiles):
        file=ORIGINAL/name
        if file.is_symlink() or not file.resolve().is_relative_to(ORIGINAL):raise ValueError(file)
        raw=file.read_bytes()
        sha=hashlib.sha256(raw).hexdigest()
        if name in files and sha!=files[name]['sha256']:raise ValueError(name)
        target=BASE/name
        if target.exists():
            if target.read_bytes()!=raw:raise ValueError('Existing copy differs: '+name)
        else:
            target.parent.mkdir(exist_ok=True,parents=True)
            target.write_bytes(raw)
        manifest.append((name,sha))
    unexpected={p.relative_to(BASE).as_posix() for p in BASE.rglob('*') if p.is_file()}-allfiles
    if unexpected:raise ValueError(unexpected)
    digest=hashlib.sha256(json.dumps(manifest).encode()).hexdigest()
    print('verified',len(files),len(manifest),digest,flush=True)
    db=connect()
    db.executescript("""
    CREATE TABLE IF NOT EXISTS snapshot(digest TEXT PRIMARY KEY);
    CREATE TABLE IF NOT EXISTS files(id INTEGER PRIMARY KEY,path TEXT UNIQUE,sha TEXT,lines INT,n INT);
    CREATE TABLE IF NOT EXISTS sites(id INTEGER PRIMARY KEY,file INTEGER,off INTEGER,line INTEGER,col INTEGER,word TEXT,role TEXT,UNIQUE(file,off));
    CREATE TABLE IF NOT EXISTS passes(name TEXT PRIMARY KEY,digest TEXT,started TEXT DEFAULT CURRENT_TIMESTAMP);
    CREATE TABLE IF NOT EXISTS runs(pass TEXT,file INTEGER,n INTEGER,seconds REAL,meta TEXT,PRIMARY KEY(pass,file));
    CREATE TABLE IF NOT EXISTS results(pass TEXT,site INTEGER,state TEXT,targets TEXT,info TEXT,PRIMARY KEY(pass,site)) WITHOUT ROWID;
    """)
    if db.execute("select * from snapshot").fetchall() not in ([],[(digest,)]):raise ValueError('Snapshot changed')
    db.execute('INSERT OR IGNORE INTO snapshot VALUES(?)',(digest,))
    done=dict(db.execute('SELECT path,sha FROM files'))
    for i,name in enumerate(sorted(files),1):
        sha=files[name]['sha256']
        if done.get(name)==sha:continue
        text=load(name,sha)
        rows=list(points(text))
        db.execute('INSERT INTO files VALUES(?,?,?,?,?)',(i,name,sha,files[name]['lines'],len(rows)))
        db.executemany('INSERT INTO sites VALUES(?,?,?,?,?,?,?)',((i*10000000+a,i,a,l,c,w,r) for a,l,c,w,r in rows))
        if i%60==0:db.commit()
    db.commit()
    print(db.execute('SELECT count(*),sum(lines),sum(n) FROM files').fetchone())
    save(HOME/'snapshot.json',dict(digest=digest,source=MAN['revision'],files=manifest))

if __name__=='__main__':prepare()
