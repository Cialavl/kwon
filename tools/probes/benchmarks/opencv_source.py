"""Exercise native Kwon graph discovery and literal navigation with no database."""
import csv,hashlib,time
from collections import Counter
from types import SimpleNamespace
from pathlib import Path
from opencv_inputs import OUT,inputs,save
from cpp_source_context import SourceIndex
from cpp_header_index import include_at
from cpp_dependencies import scan
from cpp_environment import environment

def graph(root):
    prior=None
    stats=[]
    for _ in range(2):
        start=time.perf_counter()
        result=scan(None,root,8,prior=prior)
        nodes=result['nodes']
        summary=dict(seconds=round(time.perf_counter()-start,3),roots=len(result['roots']),
                     nodes=len(nodes),files=len(result['directives']),reused=result['filesReused'],
                     profiles=len(result['contexts']),errors=result['errors'],depth=len(result['levels']),
                     cycles=len(result['cycles']),edges=sum(len(n['edges']) for n in nodes),
                     external=sum(len(n['resolvedExternal']) for n in nodes),
                     missing=sum(len(n['externalHeaders']) for n in nodes),
                     ambiguous=sum(len(n['headerCandidates']) for n in nodes))
        print(summary,flush=True)
        stats.append(summary)
        if prior:
            assert [(n['file'],n['signature']) for n in nodes]==[(n['file'],n['signature']) for n in prior['nodes']]
        else:save(OUT/'auto/graph.json',result)
        prior=result
    save(OUT/'auto/dependencies.json',stats)

def headers(root,x):
    inventory=SourceIndex(root)
    units={}
    result=Counter()
    digests={r['path']:r['sha256'] for r in x['files']}
    with (OUT/'source-includes.csv').open(encoding='utf-8-sig') as f,(OUT/'auto/includes.csv').open('w',encoding='utf-8-sig',newline='') as out:
        w=csv.writer(out)
        w.writerow(['file','line','name','target','status','hits'])
        for row in csv.DictReader(f):
            p=root/row['path']
            if p not in units:
                data=p.read_bytes()
                assert hashlib.sha256(data).hexdigest()==digests[row['path']]
                assert not environment(p).build
                text=data.decode('utf-8-sig')
                units[p]=SimpleNamespace(path=str(p),tree=SimpleNamespace(text=text),compile_profile=inventory.profile(p,text=text),source_index=inventory)
            u=units[p]
            num=int(row['line'])
            start=0
            for i in range(1,num):start=u.tree.text.index('\n',start)+1
            pos=u.tree.text.index(row['include'],start)
            hits=[Path(h['path']) for h in include_at(u,pos) or []]
            if not row['target']:status='unverified_hit' if hits else 'unverified_miss'
            elif hits==[root/row['target']]:status='exact'
            else:status='different' if hits else 'missing'
            result[status]+=1
            w.writerow([row['path'],num,row['include'],row['target'],status,'|'.join(map(str,hits))])
    print(result,flush=True)
    save(OUT/'auto/includes.json',result)

if __name__=='__main__':
    x=inputs()
    root=Path(x['source'])
    (OUT/'auto').mkdir(parents=True,exist_ok=True)
    graph(root)
    headers(root,x)
