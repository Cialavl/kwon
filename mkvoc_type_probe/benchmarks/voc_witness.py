"""Second pass: resolve spelling tokens, macro arguments and instantiations.
Inputs are the fresh source manifest and the queried coordinates. No editor
destinations are read. Keep constructor owners distinct from exact matches.
"""
from pathlib import Path
import sys,csv,json,re,hashlib,subprocess,argparse
from collections import defaultdict,Counter
from concurrent.futures import ThreadPoolExecutor,as_completed
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from benchmarks.voc_reference import init,paired_consumer,write,load,sha,cc,ROOT,OUT

def run(folder,name,events):
    path=ROOT/name
    fn=folder/'queries'/(name+'.json.gz')
    inputs=load(fn)
    required={(l-1,c-1,w) for l,c,w in inputs['sites']}
    assert sha(path)==inputs['sha']
    init(folder)
    def visit(file,tu,code,args):
        current=defaultdict(set)
        def add(k,hit,label):
            if not hit:return
            p,y,x,*extra=hit
            if (file,*k[:2])==(p,y,x):return
            current[k].add((cc.relative(p),y+1,x+1,label))
        def gather(view,selected):
            for tok,cursor in cc.annotated(view):
                loc=tok.location
                if selected is not None and loc.line not in selected:continue
                word=tok.spelling
                col=cc.utf16(cc.line_at(file,loc.line),loc.column,word)
                k=(loc.line-1,col,word)
                if k not in required:continue
                ref=cursor.referenced
                if not ref:continue
                label='token' if selected is None else 'conditional'
                for node in (ref,ref.canonical,ref.get_definition()):
                    if node:add(k,cc.destination(node,word,{}),label)
                if ref._kind_id==24:
                    owner=ref.semantic_parent
                    if owner:
                        add(k,cc.destination(owner,word,{}),'constructor-owner')
                        add(k,cc.destination(owner.canonical,word,{}),'constructor-owner')
                if ref._kind_id in (2,4,31,32,36,20):
                    decl=ref.type.get_canonical().get_declaration()
                    if decl and decl._kind_id in (2,4,31,32):
                        add(k,cc.destination(decl,word,{}),'canonical-type')
        if any(a<l+1<b for a,b in cc.skipped(tu,file) for l,c,w in required):
            for view,selected in cc.contexts(tu,file,code,args,cc.skipped(tu,file)):
                if selected is None or any(l+1 in selected for l,c,w in required):gather(view,selected)
        else:gather(tu,None)
        lines={y+1 for y,x,w in required if not current.get((y,x,w))}
        if lines and events:
            instances={}
            cc.instance_references(tu,file,lines,instances)
            for k,v in instances.items():
                if k in required and len(v)==1:add(k,next(iter(v)),'instance')
        return [[y+1,x+1,w,sorted(hits)]for(y,x,w),hits in current.items()]
    rows=cc.collect(path,True,True,visitor=visit,consumer=paired_consumer(path))
    assert sha(path)==inputs['sha']
    write(folder/'witness'/(name+'.json.gz'),dict(sha=inputs['sha'],rows=rows,events=events))
    return len(required),len(rows)

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('reference')
    ap.add_argument('--base',required=True)
    ap.add_argument('--jobs',type=int,default=3)
    ap.add_argument('--one')
    ap.add_argument('--basic',action='store_true')
    a=ap.parse_args()
    folder=OUT/a.reference
    if a.one:
        print(json.dumps(run(folder,a.one,not a.basic)))
        return
    manifest=json.loads((folder/'manifest.json').read_bytes())
    assert manifest==json.loads((OUT/a.base/'manifest-sha256.json').read_bytes())
    sites=defaultdict(list)
    with (OUT/a.base/'reference-issues.csv').open(encoding='utf-8-sig') as inp:
        for r in csv.DictReader(inp):
            sites[r['file']].append((int(r['line']),int(r['column']),r['identifier']))
    for f,queries in sites.items():
        write(folder/'queries'/(f+'.json.gz'),dict(sha=manifest[f],sites=queries))
    def job(f):
        cmd=[sys.executable,'-E','-s','-B','-X','utf8',__file__,a.reference,'--base',a.base,'--one',f]
        for options in ([],['--basic']):
            try:
                out=subprocess.run(cmd+options,capture_output=True,timeout=210)
                if not out.returncode:return [f,*json.loads(out.stdout.splitlines()[-1]),not options]
                err=str(out.stderr[-320:])
            except Exception as exc:err=str(exc)
        return [f,err]
    files=sorted((f for f in sites if not (folder/'witness'/(f+'.json.gz')).exists()),key=lambda f:-len(sites[f]))
    stats=Counter()
    with ThreadPoolExecutor(a.jobs) as pool,(folder/'witness.jsonl').open('a',encoding='utf8')as stream:
        for future in as_completed(pool.submit(job,f)for f in files):
            info=future.result()
            print(json.dumps(info),file=stream,flush=True)
            if len(info)==4:stats.update(files=1,checked=info[1],bound=info[2])
            else:stats['failures']+=1
    print(stats)
    return int(bool(stats['failures']))
if __name__=='__main__':sys.exit(main())
