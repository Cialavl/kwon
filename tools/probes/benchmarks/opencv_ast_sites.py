"""Capture per-site editor AST diagnostics and their source context on frozen OpenCV files."""
from opencv_built import *
import opencv_built as suite
from collections import defaultdict
from semantic_server import Project

def one(item):
    fid,name,digest,count,group,old,initial=item
    path=SRC/name
    text=read(path,digest)
    project=Project(suite.parser,'',immutable=True)
    project.local_modules.select((str(BUILD),'Release',''),str(SRC))
    project.local_modules.sources[SRC]=suite.index
    unit=project.change(str(path),text,1)
    opened=len(unit.tree.diagnostics)
    if initial!=old or check_all:
        for line,col in suite.db.execute('select line,col from sites where file=? order by off',(fid,)):
            project.request(dict(op='definition',path=str(path),version=1,line=line-1,character=col-1))
            if check_all:break
            if not check_all and len(unit.tree.diagnostics)==old:break
        if check_all and not count:project.request(dict(op='buildActivity',path=str(path),version=1,line=0,character=0))
    tree=unit.tree
    return (fid,name,group,initial,old,opened,len(tree.diagnostics),len(tree.root.children),
            getattr(tree,'editor_frontend',tree.version),tree.diagnostics)

def begin(tag,check):
    global check_all
    check_all=check
    suite.init('kwon',tag)

def scan(tag,jobs,check,retry):
    db=connect()
    if db.execute('select build from identity').fetchone()!=(seal(),):raise ValueError('Changed input')
    todos=db.execute("""select f.id,f.path,f.sha,f.n,json_extract(r.meta,'$.group'),
         json_extract(k.meta,'$.diagnostics_end'),json_extract(k.meta,'$.diagnostics')
         from files f join runs r on f.id=r.file and r.label='llvm092' join runs k on f.id=k.file and
         k.label=case when json_extract(r.meta,'$.group')='header' then 'kwon092spell' else 'kwon092final' end
         where json_extract(k.meta,'$.diagnostics_end')>0 or json_extract(k.meta,'$.diagnostics')>0
         order by json_extract(k.meta,'$.diagnostics_end') desc""").fetchall()
    if retry:
        history=sqlite3.connect((HOME/(retry+'.sqlite3')).as_uri()+'?mode=ro',uri=True)
        failures={r[0] for r in history.execute('select id from files where remaining>0')}
        todos=[r for r in todos if r[0] in failures]
    output=HOME/(tag+'.sqlite3')
    if output.exists():raise ValueError(output)
    out=sqlite3.connect(output)
    out.execute('create table files(id integer primary key,name text,role text,initial int,old int,opened int,remaining int,children int,frontend text,errors text)')
    start=time.perf_counter()
    with ProcessPoolExecutor(jobs,initializer=begin,initargs=(tag,check)) as pool:
        for n,t in enumerate(as_completed([pool.submit(one,row) for row in todos]),1):
            *row,diagnostics=t.result()
            with out:out.execute('insert into files values(?,?,?,?,?,?,?,?,?,?)',(*row,json.dumps(diagnostics,ensure_ascii=False)))
            if n%50==0 or n==len(todos):print(n,len(todos),round(time.perf_counter()-start,1),flush=True)
    print(out.execute('select role,count(*),sum(old),sum(opened),sum(remaining),sum(old!=remaining) from files group by role').fetchall())

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('tag')
    p.add_argument('-j',type=int,default=10)
    p.add_argument('--after-index',action='store_true')
    p.add_argument('--retry')
    args=p.parse_args()
    scan(args.tag,args.j,args.after_index,args.retry)
