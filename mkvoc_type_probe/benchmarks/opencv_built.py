"""OpenCV configured full F12 benchmark. Run only after the MSVC build succeeds."""
import sys,os,json,time,sqlite3,hashlib,argparse,traceback,atexit,re
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor,as_completed
from collections import Counter
from functools import lru_cache
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'mkvoc_type_probe'))
import run_version
SRC=ROOT/'codebuild'
OUT=ROOT/'build/opencv-5.1.0'
BUILD=OUT/'release'
COMMANDS=BUILD/'compile_commands.json'
HOME=OUT/'f12'
EMPTY=ROOT/'build/mkvoc_type_probe/functional/opencv-5.1.0/empty'
SNAP='2f1f9ebacb62a7ee5d0dc96faa8b90e05c3e90efaad4d9fc8e826cc1adf51b7b'

def pack(o):return json.dumps(o,ensure_ascii=False,separators=(',',':')) if o else None
def sha(f):return hashlib.sha256(f.read_bytes()).hexdigest()
def connect():
    HOME.mkdir(exist_ok=True,parents=True)
    db=sqlite3.connect(HOME/'results.sqlite3',timeout=120,uri=True)
    db.executescript('PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL; PRAGMA foreign_keys=ON;')
    return db

def read(path,expected):
    b=path.read_bytes()
    if hashlib.sha256(b).hexdigest()!=expected:raise ValueError(f'Changed file: {path}')
    return b.decode('utf-8-sig',errors='replace').replace('\r\n','\n')

def seal():
    files=[COMMANDS,BUILD/'CMakeCache.txt',BUILD/'cvconfig.h',BUILD/'opencv2/opencv_modules.hpp']
    files+=sorted(f for f in BUILD.rglob('*') if f.is_file() and f.suffix.lower() in {'.h','.hpp','.inl','.inc','.ipp'})
    src=sorted((p.relative_to(SRC).as_posix(),sha(p)) for p in SRC.rglob('*') if p.is_file() and
               p.suffix.lower() in {'.h','.cpp','.cc','.cxx','.hh','.hpp','.ipp','.inl','.inc','.cmake','.hxx','.c','.cl'})
    return hashlib.sha256(pack([src,[(str(f),sha(f)) for f in files],os.environ.get('INCLUDE','')]).encode()).hexdigest()

def prepare():
    if not (BUILD/'bin/opencv_core510.dll').is_file() or not (BUILD/'bin/opencv_test_core.exe').is_file():
        raise ValueError('Built core and test targets required')
    db=connect()
    db.executescript("""
      CREATE TABLE IF NOT EXISTS identity(snapshot TEXT,build TEXT);
      CREATE TABLE IF NOT EXISTS passes(label TEXT PRIMARY KEY,engine TEXT,digest TEXT,started TEXT DEFAULT CURRENT_TIMESTAMP);
      CREATE TABLE IF NOT EXISTS runs(label TEXT,file INTEGER,n INTEGER,seconds REAL,meta TEXT,PRIMARY KEY(label,file)) WITHOUT ROWID;
      CREATE TABLE IF NOT EXISTS results(label TEXT,site INTEGER,state TEXT,targets TEXT,meta TEXT,PRIMARY KEY(label,site)) WITHOUT ROWID;
      CREATE TABLE IF NOT EXISTS files(id INTEGER PRIMARY KEY,path TEXT UNIQUE,sha TEXT,lines INTEGER,n INTEGER);
      CREATE TABLE IF NOT EXISTS sites(id INTEGER PRIMARY KEY,file INTEGER,off INTEGER,line INTEGER,col INTEGER,word TEXT,role TEXT,UNIQUE(file,off));
    """)
    db.execute("ATTACH DATABASE ? AS frozen",((EMPTY/'source.sqlite3').as_uri()+'?mode=ro',))
    if db.execute('SELECT digest FROM frozen.snapshot').fetchone()!=(SNAP,):raise ValueError('Snapshot changed')
    files=dict(db.execute('select path,sha from frozen.files'))
    for path,h in files.items():read(SRC/path,h)
    from opencv_inputs import EXT
    from opencv_empty import own
    actual={p.relative_to(SRC).as_posix() for p in SRC.rglob('*')
            if p.suffix.lower() in EXT and own(p.relative_to(SRC)) and p.is_file()}
    extra=sorted(actual-files.keys())
    if extra:print('Additional sources',len(extra),extra[:6],flush=True)
    state=(SNAP,seal())
    row=db.execute('select * from identity').fetchone()
    if row and state!=row:raise ValueError('Use a separate database for changed inputs')
    if not row:
        with db:
            db.execute('insert into identity values(?,?)',state)
            db.execute('insert into files select id,path,sha,lines,n from frozen.files')
            db.execute('insert into sites select id,file,off,line,col,word,role from frozen.sites')
            if extra:
                from opencv_sites import points
                fid=db.execute('select max(id) from files').fetchone()[0]
                for name in extra:
                    fid+=1
                    h=sha(SRC/name)
                    src=read(SRC/name,h)
                    data=list(points(src))
                    db.execute('insert into files values(?,?,?,?,?)',(fid,name,h,len(src.splitlines()),len(data)))
                    db.executemany('insert into sites values(?,?,?,?,?,?,?)',((fid*10000000+o,fid,o,l,c,w,r) for o,l,c,w,r in data))
    db.execute('DETACH DATABASE frozen')
    print('Ready',state,db.execute('select count(*),sum(lines),sum(n) from files').fetchone(),flush=True)

@lru_cache(maxsize=60000)
def relative(name):
    p=Path(os.path.abspath(name))
    if p.is_relative_to(SRC):return p.relative_to(SRC).as_posix()
    if p.is_relative_to(BUILD):return '@build/'+p.relative_to(BUILD).as_posix()
    return str(p)

def init(engine,tag):
    global db,label,runner,parser,index
    db=connect()
    label=tag
    if engine=='kwon':
        from cpp_ast import Parser
        from cpp_source_context import SourceIndex
        import cpp_workspace_cache
        cpp_workspace_cache.INDEX=HOME/'cache'/f'{tag}-{os.getpid()}.sqlite3'
        parser=Parser()
        atexit.register(parser.close)
        index=SourceIndex(SRC)
        runner=kwon
    else:
        from opencv_built_llvm import oracle
        runner=oracle

def kwon(path,text,sites):
    from semantic_server import Project
    project=Project(parser,'',immutable=True)
    project.local_modules.select((str(BUILD),'Release',''),str(SRC))
    project.local_modules.sources[SRC]=index
    started=time.perf_counter()
    unit=project.change(str(path),text,1)
    profile=getattr(unit,'compile_profile',None)
    info={'open':round(time.perf_counter()-started,3),'diagnostics':len(unit.tree.diagnostics),
          'database':bool(profile and profile.build),'language':profile.language if profile else '',
          'origin':profile.origin if profile else '', 'errors':0}
    req=dict(op='definition',path=str(path),version=1)
    if getattr(unit,'header_variants',()):
        project.request(dict(req,op='tokens',line=0,character=0))
        project.request(dict(req,op='poll',line=0,character=0))
    rows=[]
    for sid,off,line,col,word,role in sites:
        req.update(line=line-1,character=col-1)
        targets=[]
        notes={}
        try:
            for hit in project.request(req) or ():
                pos=hit['range']['start']
                target=[relative(hit['path']),pos['line']+1,pos['character']+1]
                if target not in targets:targets.append(target)
                if hit.get('kwonCondition'):notes['condition']=hit['kwonCondition']
                if hit.get('kwonTargets'):notes['targets']=hit['kwonTargets']
                if hit.get('expansion'):notes['expansion']=hit['expansion']
            state='multi' if len(targets)>1 else 'single' if targets else 'missing'
            if targets==[[relative(path),line,col]]:state='self'
        except Exception:
            state='error'
            targets=[]
            info['errors']+=1
            info.setdefault('error',traceback.format_exc()[-700:])
        rows.append((sid,state,targets,notes))
    if not sites:
        project.request(dict(op='buildActivity',path=str(path),version=1,line=0,character=0))
    # Exercise the same request as the shipped AST viewer. The selected
    # range bounds the payload, but the summary covers the entire tree.
    pos=dict(line=sites[0][2]-1,character=sites[0][3]-1) if sites else dict(line=0,character=0)
    view=project.request(dict(req,op='editorAst',**pos,range=dict(start=pos,end=pos)))
    summary=view['summary']
    if not view['nodes'] or summary['diagnostics']!=unit.tree.diagnostics:raise ValueError('Incomplete editor AST')
    info['diagnostics_end']=len(summary['diagnostics'])
    info.update(frontend=summary['frontend'],viewer=True,
                binding_diagnostics=len(unit.binding_tree.diagnostics),
                nodes=summary['nodes'],
                context_notes=getattr(unit.tree,'context_notes',[]),
                issues=unit.tree.diagnostics[:12])
    parent=getattr(unit,'header_parent',None)
    route=getattr(unit,'build_route',None)
    info.update(owner=relative(parent[0]) if parent else None,
                contexts=route.count if parent and hasattr(route,'source') else 0,target=getattr(route,'target',None),
                outside=route=='unobserved',verified=bool(getattr(unit,'header_verified',False)),
                visits=getattr(unit,'header_visits',0),
                excluded=sorted(getattr(unit,'header_inactive',())),
                varying=sorted(getattr(unit,'header_varying',())),
                variants=[(name,sorted(skipped)) for name,skipped,*_ in getattr(unit,'variant_views',())])
    return rows,info

def job(item):
    fid,name,h,n=item
    start=time.perf_counter()
    try:
        p=SRC/name
        text=read(p,h)
        sites=db.execute('select id,off,line,col,word,role from sites where file=? order by off',(fid,)).fetchall()
        result,meta=runner(p,text,sites)
        if len(result)!=n or [s[0] for s in sites]!=[r[0] for r in result]:raise ValueError('Position mismatch')
        if sha(p)!=h:raise ValueError('Source changed')
        rows=[(label,sid,state,pack(targets),pack(extra)) for sid,state,targets,extra in result]
        with db:
            db.executemany('insert into results values(?,?,?,?,?)',rows)
            db.execute('insert into runs values(?,?,?,?,?)',(label,fid,n,round(time.perf_counter()-start,3),pack(meta)))
        return n,meta['errors'],None
    except Exception:
        return 0,0,(name,traceback.format_exc()[-1700:])

def fingerprint(engine):
    folder=Path(__file__).resolve().parent
    code=[Path(__file__),folder/'opencv_built_llvm.py',folder/'opencv_oracle.py',
          folder.parent/'ast_frontend/worker.cjs',folder.parent/'ast_frontend/requirements-syntax.txt',*sorted(folder.parent.glob('*.py'))]
    return hashlib.sha256(pack([(p.name,sha(p)) for p in code]).encode()).hexdigest()

def configured_data(db):
    data=run_version.cv_data(db)
    if data['build']!=seal():raise ValueError('Build or source changed. Use another dataset.')
    data['build_logs']={p.name:sha(p) if p.is_file() else None
                        for p in (OUT/'build.log',BUILD/'.ninja_log')}
    return data

def version(db,engine,*,save,filters=(),backend=None):
    data=configured_data(db)
    sites=hashlib.sha256()
    for row in db.execute('SELECT id,file,off,line,col,word,role FROM sites ORDER BY id'):
        sites.update(run_version.encoded(row)+b'\n')
    scope=sorted(set(filters)) if filters else 'all'
    if filters and not set(scope).issubset(r[0] for r in db.execute('select path from files')):
        raise ValueError('Unknown OpenCV input in --file')
    data.update(protocol='opencv-f12-v1',points=sites.hexdigest(),scope=scope)
    return run_version.measurement('opencv-f12',data,engine=engine,backend=backend or fingerprint(engine),save=save)

def run(engine,tag,jobs,filters):
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,79}',tag):
        raise ValueError('Use a simple batch label')
    db=connect()
    stamp=version(db,engine,save=True,filters=filters)
    key=stamp['program']['backend']
    with db:
        db.execute('BEGIN IMMEDIATE')
        previous=db.execute('select engine,digest from passes where label=?',(tag,)).fetchone()
        run_version.register(db,tag,stamp,resume=previous is not None)
        db.execute('insert or ignore into passes(label,engine,digest) values(?,?,?)',(tag,engine,key))
        if db.execute('select engine,digest from passes where label=?',(tag,)).fetchone()!=(engine,key):
            raise ValueError('Changed engine. Set another run label.')
    todo=db.execute('select * from (select id,path,sha,n from files) f where not exists(select 1 from runs r where r.file=f.id and label=?) order by n desc',(tag,)).fetchall()
    if filters:todo=[r for r in todo if r[1] in filters]
    count=len(todo)
    print(tag,'queued',count,'sites',sum(r[3] for r in todo),'workers',jobs,flush=True)
    start=time.perf_counter()
    total=errors=fail=0
    with ProcessPoolExecutor(jobs,initializer=init,initargs=(engine,tag)) as pool:
        futures=[pool.submit(job,r) for r in todo]
        for i,f in enumerate(as_completed(futures),1):
            n,e,message=f.result()
            if message:
                fail+=1
                print(message,flush=True)
            total+=n
            errors+=e
            if i<=4 or i%50==0 or i==count:
                print(i,count,total,errors,fail,round(time.perf_counter()-start,1),flush=True)
    if fail:raise RuntimeError('Incomplete file set')
    if key!=fingerprint(engine):raise ValueError('Engine changed during run')
    if not filters:
        coverage(db,tag)
    run_version.finish(db,tag,version(db,engine,save=False,filters=filters),full=not filters)

def coverage(db,tag):
    done=db.execute('select count(*),sum(n) from runs where label=?',(tag,)).fetchone()
    expected=db.execute('select count(*),sum(n) from files').fetchone()
    rows=db.execute('select count(*) from results where label=?',(tag,)).fetchone()[0]
    if done!=expected or rows!=done[1]:raise ValueError((tag,done,expected,rows))
    print('Completed',tag,*done,flush=True)

if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('action',choices=('prepare','kwon','llvm'))
    cli.add_argument('--label')
    cli.add_argument('-j',type=int,default=8)
    cli.add_argument('--file',action='append',default=[])
    args=cli.parse_args()
    if args.action=='prepare':prepare()
    else:run(args.action,args.label or args.action+'1',args.j,args.file)
