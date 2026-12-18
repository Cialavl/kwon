"""Versioned, local, recoverable index. No data is read from the test history."""
import hashlib,json,sqlite3,zlib,sys
from threading import local,RLock
from pathlib import Path
from functools import lru_cache
from cpp_ast import Tree,WORKER
from cpp_environment import SNAPSHOT
from cpp_build_context import revision

INDEX=SNAPSHOT/'workspace'/'kwon-index.sqlite3'
def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()

@lru_cache(None)
def grammar():
    return digest(''.join(hashlib.sha256(p.read_bytes()).hexdigest() for p in
        [WORKER,*sorted(Path(__file__).parent.glob('cpp*.py'))]))

def encode(data):
    return zlib.compress(json.dumps(data,ensure_ascii=False,default=str).encode(),2)

def decode(value):
    return json.loads(zlib.decompress(value))

_session=local()
_writer=RLock()

def connection(path):
    if getattr(_session,'path',None)==path:return _session.db
    path.parent.mkdir(parents=True,exist_ok=True)
    db=sqlite3.connect(path,timeout=1)
    db.execute('PRAGMA journal_mode=WAL')
    db.executescript("""
    CREATE TABLE IF NOT EXISTS generations(context TEXT PRIMARY KEY, version INTEGER, fingerprint TEXT, payload BLOB);
    CREATE TABLE IF NOT EXISTS units(context TEXT, path TEXT, digest TEXT, tree BLOB, symbols BLOB,
        PRIMARY KEY(context,path));
    CREATE TABLE IF NOT EXISTS bindings(context TEXT, path TEXT, digest TEXT, records BLOB,
        PRIMARY KEY(context,path));
    """)
    _session.db=db
    _session.path=path
    return db

def optional(default=None):
    def wrap(fn):
        def call(*args):
            try:return fn(*args)
            except (OSError,sqlite3.Error,zlib.error,ValueError,TypeError,KeyError,IndexError) as exc:
                print('Workspace cache:',exc,file=sys.stderr)
                return default
        return call
    return wrap

def store():
    return connection(INDEX)

@optional()
def publish(target,records,watch):
    if target.incomplete:return
    key=repr(target.key)
    payload=dict(files=list(target.files),modules=records,commands={str(p):repr(v) for p,v in target.profiles.items()},
                 maps={str(p):m for p,m in target.artifacts.items()},requires={str(p):v for p,v in target.dependencies.items()},
                 inputs=[(f,v) for f,v in watch.items()])
    blob=encode(payload)
    stamp=hashlib.sha256(blob).hexdigest()
    db=store()
    with _writer,db:
        db.execute("""INSERT INTO generations VALUES(?,1,?,?)
        ON CONFLICT(context) DO UPDATE SET version=version+1, fingerprint=excluded.fingerprint,
          payload=excluded.payload WHERE fingerprint<>excluded.fingerprint""",(key,stamp,blob))

@optional()
def previous(key,watch):
    row=store().execute('SELECT payload FROM generations WHERE context=?',(repr(key),)).fetchone()
    if not row:return
    data=decode(row[0])
    if any(revision(Path(p))!=(tuple(v) if v else None) for p,v in data['inputs']):return
    return data

@optional()
def tree(context,path,text):
    row=store().execute('SELECT tree FROM units WHERE context=? AND path=? AND digest=?',
                        (context,str(path),digest(text))).fetchone()
    if not row:return
    raw=decode(row[0])
    if raw['headers'] or raw.get('external_headers'):return
    return Tree(str(path),text,raw)

@optional()
def save(context,path,unit):
    if unit.tree.headers or unit.tree.external_headers or getattr(unit.tree,"include_watch",None):return
    db=store()
    symbols=[(s.name,s.kind,i) for i,s in unit.declarations.items()]
    with _writer,db:
        db.execute('INSERT OR REPLACE INTO units VALUES(?,?,?,?,?)',
            (context,str(path),digest(unit.tree.text),encode(unit.binding_tree.snapshot()),encode(symbols)))

@optional()
def links(context,path,key):
    row=store().execute('SELECT records FROM bindings WHERE context=? AND path=? AND digest=?',
                        (context,str(path),key)).fetchone()
    if row:return decode(row[0])

@optional()
def remember(context,path,key,records):
    db=store()
    with _writer,db:db.execute('INSERT OR REPLACE INTO bindings VALUES(?,?,?,?)',(context,str(path),key,encode(records)))
