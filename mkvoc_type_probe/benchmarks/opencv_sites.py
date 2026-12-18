"""Stable physical OpenCV query sites and immutable per-pass SQLite records."""
from pathlib import Path
import hashlib,sqlite3,json,time,bisect,re
from opencv_inputs import OUT,inputs
from fixed_corpus import paths
from cpp23_tokens import tokenize,KEYWORDS

HOME=OUT/'full'
DB=HOME/'symbols.sqlite3'
MAN=inputs()
BASE=Path(MAN['source'])

def connect():
    HOME.mkdir(exist_ok=True,parents=True)
    db=sqlite3.connect(DB,timeout=90)
    db.execute('PRAGMA journal_mode=WAL')
    db.execute('PRAGMA synchronous=NORMAL')
    db.execute('PRAGMA foreign_keys=ON')
    db.execute('PRAGMA busy_timeout=90000')
    return db

def schema(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS snapshot(digest TEXT PRIMARY KEY,revision TEXT,format INT);
    CREATE TABLE IF NOT EXISTS files(id INTEGER PRIMARY KEY,path TEXT UNIQUE,sha TEXT,lines INT,scope TEXT,n INT);
    CREATE TABLE IF NOT EXISTS sites(id INTEGER PRIMARY KEY,file INT REFERENCES files(id),off INT,
      line INT,col INT,word TEXT,role TEXT,UNIQUE(file,off));
    CREATE TABLE IF NOT EXISTS passes(name TEXT PRIMARY KEY,digest TEXT,snapshot TEXT,started TEXT DEFAULT CURRENT_TIMESTAMP);
    CREATE TABLE IF NOT EXISTS runs(pass TEXT REFERENCES passes(name),file INT REFERENCES files(id),count INT,
      seconds REAL,notes TEXT,PRIMARY KEY(pass,file));
    CREATE TABLE IF NOT EXISTS results(pass TEXT REFERENCES passes(name),site INT REFERENCES sites(id),state TEXT,
      targets TEXT,details TEXT,PRIMARY KEY(pass,site)) WITHOUT ROWID;
    """)
    version=(MAN['digest'],MAN['revision'],1)
    if db.execute('SELECT * FROM snapshot').fetchall() not in ([],[version]):raise ValueError('Different input set')
    db.execute('INSERT OR IGNORE INTO snapshot VALUES(?,?,?)',version)
    db.commit()

def text_of(path,sha):
    raw=(BASE/path).read_bytes()
    if hashlib.sha256(raw).hexdigest()!=sha:raise ValueError(path+' changed')
    return raw.decode('utf-8-sig',errors='replace').replace('\r\n','\n')

def points(text):
    starts=[0]+[m.end() for m in re.finditer('\n',text)]
    tokens=tokenize(text,pp=True)
    pp=''
    before=''
    for i,t in enumerate(tokens):
        word=t.value
        if t.category=='newline':
            pp=before=''
            continue
        prev,before=before,word
        if word=='#' and not prev:pp='#';continue
        if pp=='#':pp=word;continue
        if t.category=='header' and pp=='include':
            a=t.start+1
            word=word[1:-1]
            role='include'
        elif t.category=='name' and word not in KEYWORDS:
            a=t.start
            next_word=tokens[i+1].value if i+1<len(tokens) else ''
            if pp:role='macro_definition' if pp=='define' and prev=='define' else 'preprocessor'
            elif prev in ('.','->'):role='member'
            elif next_word=='(':role='call_like'
            elif prev=='::' or next_word=='::':role='qualified'
            else:role='name'
        else:continue
        line=bisect.bisect_right(starts,a)-1
        col=len(text[starts[line]:a].encode('utf-16-le'))//2
        yield a,line+1,col+1,word,role

def inventory():
    db=connect()
    schema(db)
    done=dict(db.execute('SELECT path,sha FROM files'))
    start=time.monotonic()
    for i,p in enumerate(sorted(paths(BASE),key=lambda p:p.relative_to(BASE).as_posix()),1):
        file=p.relative_to(BASE).as_posix()
        raw=p.read_bytes()
        sha=hashlib.sha256(raw).hexdigest()
        if file in done:
            if done[file]!=sha:raise ValueError(file)
            continue
        text=text_of(file,sha)
        scope={'.c':'c','.cu':'cuda'}.get(p.suffix.lower(),'cpp')
        rows=list(points(text))
        db.execute('INSERT INTO files VALUES(?,?,?,?,?,?)',(i,file,sha,text.count('\n')+int(bool(text) and not text.endswith('\n')),scope,len(rows)))
        db.executemany('INSERT INTO sites VALUES(?,?,?,?,?,?,?)',((i*10000000+a,i,a,l,c,w,r) for a,l,c,w,r in rows))
        if i%40==0:db.commit()
        if i%400==0:print(i,'files',round(time.monotonic()-start,1),flush=True)
    db.commit()
    for row in db.execute('SELECT scope,count(*),sum(lines),sum(n) FROM files GROUP BY scope'):print(row)
    print(db.execute("SELECT role,count(*) FROM sites JOIN files ON file=files.id WHERE scope='cpp' GROUP BY role").fetchall())
    db.close()

if __name__=='__main__':inventory()
