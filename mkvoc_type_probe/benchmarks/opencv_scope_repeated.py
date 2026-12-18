"""Second pass over only unresolved repeated headers, preserving original observations."""
from opencv_build_scope import *
from cpp_build_activity import command_context
from cpp_branch_instances import instances
from cpp_clang_api import runtime
from cpp_header_index import compiler_args

def probe(task):
    i,row,items=task
    src=Path(row['directory'])/row['file']
    _,ci,index=runtime()
    tu=index.parse(str(src),args=compiler_args(src,command_context(row,COMMANDS)),options=513)
    if any(d.severity>=3 for d in tu.diagnostics):raise ValueError(src)
    views=instances(tu,ci,{p:n for f,p,n in items})
    return [(i,f,json.dumps(views[p]) if p in views else None) for f,p,n in items]

def main():
    db=connect()
    data=scope()
    key=fingerprint()
    if data.execute('select digest from version').fetchone()!=(key,) or db.execute('select build from identity').fetchone()!=(seal(),):
        raise ValueError('Stale input')
    files={i:SRC/name for i,name in db.execute('select id,path from files')}
    rows=json.loads(COMMANDS.read_bytes())
    tasks=defaultdict(list)
    for unit,file,n in data.execute('select unit,file,visits from observations where skipped is null and visits>1 and msvc'):
        tasks[unit].append((file,files[file],n))
    print(len(tasks),'affected units',flush=True)
    results=[]
    with ProcessPoolExecutor(8) as pool:
        for batch in pool.map(probe,[(i,rows[i],items) for i,items in tasks.items()]):results.extend(batch)
    if key!=fingerprint() or db.execute('select build from identity').fetchone()!=(seal(),):
        raise ValueError('Inputs changed')
    with data:
        data.execute('create table if not exists instances(unit integer,file integer,views text,primary key(unit,file)) without rowid')
        data.executemany('insert or replace into instances values (?,?,?)',results)
    print('resolved',sum(bool(v) for _,_,v in results),'of',len(results))

if __name__=='__main__':main()
