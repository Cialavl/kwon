"""Full LLVM pass. Share only the chosen compilation input, never an F12 answer."""
import csv
from opencv_built import *
from opencv_built_llvm import oracle,options,runtime,point,path_of,lines,skipped,profiles
from opencv_build_scope import commands,TRACE
from cpp_build_inventory import build_inputs,select,Choice

def plan(db):
    files={SRC/name:i for i,name in db.execute('select id,path from files')}
    actual={i:(Path(r['directory'])/r['file'],observed) for i,r,observed in commands(files)}
    owned={p for p,_ in actual.values()}
    proof={(p,f) for p,observed in actual.values() for f in observed}
    index,version,log=build_inputs(SRC,(str(BUILD),'Release',''))
    tasks={}
    for path,f in files.items():
        if path in owned:tasks[f]=('direct',None)
        else:
            match=select(SRC,index,version,path,'',log)
            if isinstance(match,Choice):
                if (match.source,f) not in proof:raise ValueError('No MSVC witness '+str(path))
                tasks[f]=('header',str(match.source))
            elif match=='unobserved':tasks[f]=('outside',None)
            else:raise ValueError(path)
    if len(proof)!=sum(len(paths) for _,paths in actual.values()):
        print('Repeated include across commands for the same source',flush=True)
    print('Contexts',Counter(kind for kind,_ in tasks.values()),flush=True)
    return tasks

def header_ref(path,text,sites,owner):
    _,ci,index=runtime()
    flags,kind=options(owner)
    if kind!='direct':raise ValueError((owner,kind))
    tu=index.parse(str(owner),args=flags,unsaved_files=[(str(path),text)],options=513)
    errors=[d for d in tu.diagnostics if d.severity>=3]
    entries={}
    visits=0
    for event in tu.get_includes():
        if not event.include:continue
        entered=path_of(event.include.name)
        if entered==path:visits+=1
        if event.source and path_of(event.source.name)==path:
            entries.setdefault(event.location.line,[]).append([relative(entered),1,1])
    meta=dict(profile='header',owner=relative(owner),errors=len(errors),visits=visits,
              examples=[d.spelling[:200] for d in errors[:4]])
    if not visits:return [(sid,'not_included',[],None) for sid,*_ in sites],meta
    file=tu.get_file(str(path))
    disabled=skipped(tu,ci,file)
    source=text.split('\n')
    def anchor(cursor,word):
        pos=cursor.location
        if not pos.file:return
        dst=path_of(pos.file.name)
        if str(dst).startswith('\\\\'):return
        body=source if dst==path else lines(dst)
        if not 1<=pos.line<=len(body):return
        line=body[pos.line-1]
        x=point(line,pos.column)
        tail=line.encode('utf-16-le')[x*2:].decode('utf-16-le',errors='replace')
        if not tail.startswith(word) or re.match(r'\w',tail[len(word):]):return
        return [relative(dst),pos.line,x+1]
    def look(l,c,w,role):
        if l in disabled:return 'inactive',[],None
        if role=='include':
            files=entries.get(l,[])
            if files and all(x==files[0] for x in files):return 'ref',files[:1],['include','']
            return 'unresolved',[],None
        row=source[l-1]
        prefix=row.encode('utf-16-le')[:2*(c-1)].decode('utf-16-le')
        pos=ci.SourceLocation.from_position(tu,file,l,len(prefix.encode())+1)
        cur=ci.Cursor.from_location(tu,pos)
        if cur._kind_id==501:return 'declaration',[],['macro','']
        ref=cur.referenced
        if not ref:return 'unresolved',[],None
        if ref._kind_id==49:return 'overload_unresolved',[],None
        loc=anchor(ref,w)
        if not loc:return 'unresolved',[],None
        if loc==[relative(path),l,c]:return 'declaration',[],[ref._kind_id,'']
        if 1<=cur._kind_id<=40:return 'recovery',[loc],[ref._kind_id,cur._kind_id]
        hits=[loc]
        if ref._kind_id in (2,3,4,5,8,21,24,25,26,30,31,32):
            impl=ref.get_definition()
            if impl and ref.get_usr() and impl.get_usr()==ref.get_usr():
                other=anchor(impl,w)
                if other and other!=loc:hits.append(other)
        return 'ref',hits,[ref._kind_id,'']
    results=[]
    for sid,off,l,c,w,role in sites:
        state,dsts,info=look(l,c,w,role)
        if errors and state=='ref':state='partial'
        results.append((sid,state,dsts,info))
    return results,meta

def init():
    global read_db
    read_db=sqlite3.connect((HOME/'results.sqlite3').as_uri()+'?mode=ro',uri=True,timeout=120)

def compute(item):
    i,name,digest,n,group,parent=item
    t=time.perf_counter()
    p=SRC/name
    text=read(p,digest)
    points=read_db.execute('select id,off,line,col,word,role from sites where file=? order by off',(i,)).fetchall()
    records,meta=header_ref(p,text,points,Path(parent)) if parent else oracle(p,text,points)
    if len(records)!=n or [v[0] for v in records]!=[v[0] for v in points]:raise ValueError(name)
    meta['group']=group
    if group=='outside':meta['profile']='outside'
    if sha(p)!=digest:raise ValueError(name)
    return i,round(time.perf_counter()-t,3),meta,[(sid,state,pack(targets),pack(extra)) for sid,state,targets,extra in records]

def stamp():
    return hashlib.sha256(pack([fingerprint('llvm'),sha(Path(__file__)),sha(TRACE),sha(BUILD/'.ninja_log')]).encode()).hexdigest()

def run_ref(tag,jobs,mode):
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,79}',tag):
        raise ValueError('Use a simple batch label')
    db=connect()
    if db.execute('select build from identity').fetchone()!=(seal(),):raise ValueError('Snapshot changed')
    key=stamp()
    tasks=plan(db)
    selection=[name for i,name in db.execute('select id,path from files') if mode and tasks[i][0] in mode]
    if mode and not selection:raise ValueError('Empty reference selection')
    measured=version(db,'llvm',save=True,filters=selection,backend=key)
    with db:
        db.execute('BEGIN IMMEDIATE')
        previous=db.execute('select engine,digest from passes where label=?',(tag,)).fetchone()
        run_version.register(db,tag,measured,resume=previous is not None)
        db.execute('insert or ignore into passes(label,engine,digest) values(?,?,?)',(tag,'llvm',key))
        if previous and previous!=('llvm',key):raise ValueError('New label required')
    done={x for x, in db.execute('select file from runs where label=?',(tag,))}
    todo=[(i,name,h,n,*tasks[i]) for i,name,h,n in db.execute('select id,path,sha,n from files order by n desc')
          if i not in done and (not mode or tasks[i][0] in mode)]
    print('Queue',len(todo),flush=True)
    t=time.perf_counter()
    with ProcessPoolExecutor(jobs,initializer=init) as pool:
        futures=[pool.submit(compute,task) for task in todo]
        for k,future in enumerate(as_completed(futures),1):
            i,secs,meta,records=future.result()
            with db:
                db.executemany('insert into results values(?,?,?,?,?)',((tag,*record) for record in records))
                db.execute('insert into runs values(?,?,?,?,?)',(tag,i,len(records),secs,pack(meta)))
            if k<4 or k%50==0 or k==len(todo):print(k,len(todo),round(time.perf_counter()-t,1),flush=True)
    if key!=stamp() or db.execute('select build from identity').fetchone()!=(seal(),):raise ValueError('Inputs changed')
    if not mode:coverage(db,tag)
    final=version(db,'llvm',save=False,filters=selection,backend=stamp())
    run_version.finish(db,tag,final,full=not mode)

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('-j',type=int,default=4)
    p.add_argument('--label',default='llvm092')
    p.add_argument('--mode',action='append')
    args=p.parse_args()
    run_ref(args.label,args.j,args.mode)
