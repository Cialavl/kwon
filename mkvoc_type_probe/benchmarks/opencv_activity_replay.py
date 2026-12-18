"""Replay only prior divergences in the observed configuration(s) after a full scope scan."""
from opencv_build_scope import *
from cpp_source_context import SourceIndex
from cpp_ast import Parser
from semantic_server import Project
import cpp_workspace_cache

def start():
    global parser,index
    cpp_workspace_cache.INDEX=HOME/'cache'/f'retry-{os.getpid()}.sqlite3'
    parser=Parser()
    index=SourceIndex(SRC)
    atexit.register(parser.close)

def test(item):
    path,parent,requests=item
    project=Project(parser,'',immutable=True)
    project.local_modules.select((str(BUILD),'Release',''),str(SRC))
    project.local_modules.sources[SRC]=index
    p=SRC/path
    if parent:
        entry=SRC/parent
        project.change(str(entry),entry.read_text(encoding='utf-8-sig'),1)
        project.request(dict(op='buildActivity',path=str(entry),line=0,character=0,version=1))
    project.change(str(p),p.read_text(encoding='utf-8-sig'),1)
    output=[]
    for n,line,col in requests:
        req=dict(path=str(p),line=line-1,character=col-1,version=1)
        state=project.request(dict(op='buildActivity',**req))
        hits=project.request(dict(op='definition',**req)) or []
        actual=[[relative(h['path']),h['range']['start']['line']+1,h['range']['start']['character']+1] for h in hits]
        output.append((n,state['status'],relative(state['source']) if state.get('source') else '',
                       actual,[h['kwonCondition'] for h in hits if 'kwonCondition' in h]))
    return output

def rows(path):
    with (HOME/path).open(encoding='utf-8-sig',newline='') as f:
        yield from csv.DictReader(f)
def key(r):return (r['path'],r['line'],r['col'],r['word'])

def main(jobs,prefix='activity'):
    db=connect()
    a=scope()
    if db.execute('select build from identity').fetchone()!=(seal(),):raise ValueError('Changed inputs')
    names=dict(db.execute('select path,id from files'))
    contexts={key(r):r for r in rows('kwon1-contexts.csv')}
    tasks=defaultdict(list)
    checks={}
    for r in rows(prefix+'-review.csv'):
        if r['build_state']=='outside':continue
        path=r['path']
        physical={}
        if path.endswith('.cpp'):physical['']=None
        if key(r) in contexts:
            ctx=contexts[key(r)]
            for m in ('export','consumer'):
                if ctx[m+'_tu'] and ctx[m+'_dst']:physical[ctx[m+'_tu']]=json.loads(ctx[m+'_dst'])
        if not physical:
            for parent, in a.execute('''select src from units join observations on unit=id where file=?
                          and msvc and skipped is not null and errors is null and src not like '@build/%'
                          order by id''',(names[path],)):
                if parent in names:
                    physical[parent]=None
                    break
        if not physical:raise ValueError('No context '+path)
        for parent,target in physical.items():
            n=len(checks)
            checks[n]=(r,parent,target)
            tasks[path,parent].append((n,int(r['line']),int(r['col'])))
    print('Queries',len(checks),'files by context',len(tasks),flush=True)
    stats=defaultdict(Counter)
    actuals=defaultdict(set)
    start_time=time.perf_counter()
    with (HOME/(prefix+'-replay.csv')).open('w',encoding='utf-8-sig',newline='') as f:
        log=csv.writer(f)
        log.writerow(('path','line','col','word','old','parent','state','source','expected','actual','conditions','result'))
        with ProcessPoolExecutor(jobs,initializer=start) as pool:
            q=[pool.submit(test,(*k,v)) for k,v in tasks.items()]
            for num,item in enumerate(as_completed(q),1):
                for n,state,source,hits,conditions in item.result():
                    r,parent,target=checks[n]
                    expected=[target] if target else json.loads(r['reference'])
                    if parent and source!=parent:status='no_context'
                    elif state=='unknown':status='unknown'
                    elif state=='inactive':status='inactive'
                    elif not hits:status='missing'
                    elif len(hits)!=1 or hits[0] not in expected:status='different'
                    elif conditions:status='conditional'
                    else:status='matched'
                    stats[r['previous_review']][status]+=1
                    actuals[key(r)].add(status)
                    log.writerow([*key(r),r['previous_review'],parent,state,source,pack(expected),pack(hits),pack(conditions),status])
                if num%10==0 or num==len(q):print(num,len(q),round(time.perf_counter()-start_time,2),flush=True)
    if db.execute('select build from identity').fetchone()!=(seal(),):raise ValueError('Changed inputs')
    result=dict(cases=stats,sites=Counter('+'.join(sorted(labels)) for labels in actuals.values()))
    print(json.dumps(result))
    (HOME/(prefix+'-replay.json')).write_text(json.dumps(result,indent=2),encoding='utf8')

if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('--prefix',default='activity')
    cli.add_argument('-j',type=int,default=8)
    args=cli.parse_args()
    main(args.j,args.prefix)
