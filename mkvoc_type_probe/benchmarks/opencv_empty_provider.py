"""Run the extension's source-only navigation on an isolated, static checkout."""
import atexit
from opencv_empty import BASE,Path
from cpp_source_navigation import Workspace

def setup():
    global ws
    ws=Workspace(BASE)
    atexit.register(ws.close)

def run(path,text,sites):
    doc=ws.open(path,text)
    result=[]
    for sid,off,line,col,word,role in sites:
        hits=doc.request('definition',line-1,col-1) or []
        targets=[]
        extra={}
        for hit in hits:
            p=Path(hit['path'])
            if p not in ws.allowed:raise ValueError('Outside workspace: '+str(p))
            pos=hit['range']['start']
            a=[p.relative_to(BASE).as_posix(),pos['line']+1,pos['character']+1]
            if a not in targets:targets.append(a)
            if hit.get('kwonCondition'):extra['condition']=hit['kwonCondition']
            if hit.get('kwonEvidence'):extra['from']=hit['kwonEvidence']
        state='single' if len(targets)==1 else 'multi' if targets else 'missing'
        if targets==[[path.relative_to(BASE).as_posix(),line,col]]:state='self'
        result.append((sid,state,targets,extra))
    return result,dict(errors=doc.errors,headers=len(doc.inputs),bindings=len(doc.links))
