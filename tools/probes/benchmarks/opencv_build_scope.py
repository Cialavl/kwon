"""Classify the fixed OpenCV project using the completed Ninja build; never run its commands."""
from opencv_built import *
from cpp_build_activity import inspect,target
from collections import defaultdict
import csv

TRACE=OUT/'build.log'
STATE=HOME/'activity-093final.sqlite3'

def commands(files):
    rows=json.loads(COMMANDS.read_bytes())
    objects={BUILD/s.split('\t')[3] for s in (BUILD/'.ninja_log').read_text().splitlines() if s.count('\t')>=4}
    byobj={Path(row['directory'])/row['output']:i for i,row in enumerate(rows)}
    if len(byobj)!=len(rows):raise ValueError('Ambiguous object paths')
    evidence=defaultdict(set)
    observed=set()
    names={os.path.normcase(str(p)):fid for p,fid in files.items()}
    current=None
    with TRACE.open(encoding='utf8',errors='replace') as f:
        for line in f:
            if line.startswith('['):
                m=re.match(r'\[\d+/\d+\] Building (?:CXX|C) object (.+)',line)
                current=byobj.get(BUILD/m[1].strip()) if m else None
                if current is not None:observed.add(current)
            elif current is not None and line.startswith(('注意: 包含文件:','Note: including file:')):
                path=os.path.normcase(os.path.normpath(line.split(':',2)[2].strip()))
                if path in names:evidence[current].add(names[path])
    if not any(evidence.values()):raise ValueError('Missing MSVC include evidence')
    tasks=[]
    for obj,i in byobj.items():
        row=rows[i]
        src=Path(row['directory'])/row['file']
        if src.suffix.lower() not in {'.cpp','.cc','.cxx','.c'}:continue
        if obj not in objects or not obj.is_file() or i not in observed:
            raise ValueError('Incomplete build evidence: '+str(obj))
        if src in files:evidence[i].add(files[src])
        if src not in files and not evidence[i] and not (src.is_relative_to(BUILD) and src.suffix=='.cpp'):continue
        tasks.append((i,row,evidence[i]))
    return tasks

def init_scope(names):
    global tracked
    tracked=names

def query(item):
    i,row,expected=item
    try:
        if row['file'].lower().endswith('.c'):
            return i,{},['C input outside C++ scope']
        result,errors=inspect(row,COMMANDS,tracked)
        return i,result,errors
    except Exception:
        return i,{},[traceback.format_exc()[-750:]]

def scope():
    db=sqlite3.connect(STATE)
    db.executescript("""
        CREATE TABLE IF NOT EXISTS version(digest TEXT);
        CREATE TABLE IF NOT EXISTS units(id INTEGER PRIMARY KEY,src TEXT,target TEXT,errors TEXT);
        CREATE TABLE IF NOT EXISTS observations(unit INTEGER,file INTEGER,msvc INTEGER,visits INTEGER,skipped TEXT,
                                              PRIMARY KEY(unit,file)) WITHOUT ROWID;
        CREATE INDEX IF NOT EXISTS by_file ON observations(file);
    """)
    return db

def fingerprint():
    base=Path(__file__).parent.parent
    paths=[TRACE,BUILD/'.ninja_log',COMMANDS,Path(__file__),*(base/name for name in
        ('cpp_build_activity.py','cpp_branch_instances.py','cpp_header_index.py','cpp_environment.py','cpp_include_paths.py'))]
    return hashlib.sha256(pack([sha(p) for p in paths]).encode()).hexdigest()

def collect(jobs,limit):
    db=connect()
    if db.execute('select build from identity').fetchone()!=(seal(),):raise ValueError('Snapshot changed')
    files={SRC/name:i for i,name in db.execute('select id,path from files')}
    plan=commands(files)
    info={i:(row,evidence) for i,row,evidence in plan}
    data=scope()
    version=fingerprint()
    stored=data.execute('select digest from version').fetchone()
    if not stored:
        with data:data.execute('insert into version values(?)',(version,))
    elif stored!=(version,):raise ValueError('Inputs changed. Keep the old DB and select a new --store.')
    done={r[0] for r in data.execute('select id from units')}
    todo=[r for r in plan if r[0] not in done]
    if limit:todo=todo[:limit]
    print('Plan',len(info),'complete',len(done),'scheduled',len(todo),'files with build evidence',
          len(set().union(*(v for _,v in info.values()))),flush=True)
    start=time.perf_counter()
    failures=0
    with ProcessPoolExecutor(jobs,initializer=init_scope,initargs=(files,)) as pool:
        for n,future in enumerate(as_completed([pool.submit(query,x) for x in todo]),1):
            i,observed,errors=future.result()
            row,expected=info[i]
            if errors:
                failures+=1
                if failures<4:print(row['file'],errors[:2],flush=True)
            pairs=[]
            for fid in set(observed)|expected:
                visits,skips=observed.get(fid,(0,None))
                pairs.append((i,fid,int(fid in expected),visits,None if skips is None else json.dumps(skips)))
            with data:
                data.execute('insert into units values(?,?,?,?)',(i,relative(row['file']),target(row),pack(errors)))
                data.executemany('insert into observations values(?,?,?,?,?)',pairs)
            if n<=3 or n%50==0 or n==len(todo):
                print(n,len(todo),'errors',failures,'seconds',round(time.perf_counter()-start,1),flush=True)
    if version!=fingerprint() or db.execute('select build from identity').fetchone()!=(seal(),):
        raise ValueError('Snapshot changed during analysis')
    if not limit and {i for i, in data.execute('select id from units')}!=set(info):
        raise ValueError('Missing translation units')
    print('integrity',data.execute('pragma quick_check').fetchone())

if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('-j',type=int,default=8)
    cli.add_argument('--limit',type=int,default=0)
    cli.add_argument('--store',type=Path,default=STATE)
    opt=cli.parse_args()
    STATE=opt.store
    collect(opt.j,opt.limit)
