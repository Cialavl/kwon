"""Actual definition requests over an immutable, hash-checked checkout."""
import atexit,time,os,traceback
from functools import lru_cache
from opencv_sites import HOME,BASE,Path
from cpp_ast import Parser
from cpp_source_context import SourceIndex
from semantic_server import Project
import cpp_workspace_cache as cache
import cpp_header_index

def setup():
    global parser,index
    parser=Parser()
    atexit.register(parser.close)
    index=SourceIndex(BASE)
    cache.INDEX=HOME/'cache'/f'worker-{os.getpid()}.sqlite3'

@lru_cache(maxsize=32768)
def dest(name):
    p=Path(name)
    return p.relative_to(BASE).as_posix() if p.is_relative_to(BASE) else str(p)

def run(path,text,sites):
    project=Project(parser,'',immutable=True)
    project.local_modules.sources[BASE]=index
    project.local_modules.workspace=BASE
    # All sites in this file belong to one physical snapshot. Skip polling
    # the same directories between queries, without modifying the resolver.
    start=time.perf_counter()
    unit=project.change(str(path),text,1)
    info=dict(open=round(time.perf_counter()-start,3),diagnostics=len(unit.tree.diagnostics))
    req=dict(op='definition',path=str(path),version=1)
    rows=[]
    errors=0
    for sid,off,line,col,word,role in sites:
        req.update(line=line-1,character=col-1)
        sym=unit.declarations.get(off)
        extras={}
        if sym:extras['decl']=sym.kind
        try:
            hits=project.request(req) or []
            results=[]
            for hit in hits:
                point=hit['range']['start']
                item=[dest(hit['path']),point['line']+1,point['character']+1]
                if item not in results:results.append(item)
                if hit.get('kwonCondition'):extras['condition']=hit['kwonCondition']
                if hit.get('expansion'):extras['expansion']=hit['expansion']
            status='single' if len(results)==1 else 'multi' if results else 'missing'
            if results==[[dest(str(path)),line,col]]:status='self'
        except Exception as e:
            errors+=1
            status='error'
            results=[]
            extras['error']=str(e)[:180]
            if errors==1:info['error']=traceback.format_exc()[-650:]
        rows.append((sid,status,results,extras))
    info.update(errors=errors,query=round(time.perf_counter()-start-info['open'],3))
    return rows,info
