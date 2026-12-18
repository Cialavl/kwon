"""Separate read-only F12 oracle. Reparse each TU, never open Kwon's binding tables.
Use only the current source manifest. Use libclang cursors at the spelling
and exact declaration/definition coordinates, retaining diagnostics separately.
"""
from pathlib import Path
import sys,hashlib,json,gzip,subprocess,re,os,argparse,time
from concurrent.futures import ThreadPoolExecutor,as_completed
from collections import Counter
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from benchmarks.refresh_voc import stage,init,paired_consumer
import voc_clang as cc
from voc_f12 import OUT,ROOT,relative
from voc_report import category
from cpp23_tokens import LEXEME
from voc_f12 import KEYS

def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def load(f):
    with gzip.open(f,'rt',encoding='utf8') as stream:return json.load(stream)
def write(f,data):
    f.parent.mkdir(exist_ok=True,parents=True)
    with gzip.open(f.with_suffix('.part'),'wt',encoding='utf8',compresslevel=2) as out:json.dump(data,out,ensure_ascii=False)
    os.replace(f.with_suffix('.part'),f)
def read_sites(base,name):
    text=cc.source(ROOT/name)
    sites=[]
    for t in LEXEME.finditer(text):
        if t.lastgroup!='name' or t[0] in KEYS:continue
        start=text.rfind('\n',0,t.start())+1
        line=text[start:t.start()]
        if line.lstrip().startswith('#'):continue
        sites.append((0,len(line.encode('utf-16-le'))//2+1,t[0],t.start()))
    from bisect import bisect_right
    breaks=[m.start() for m in re.finditer('\n',text)]
    return json.loads((base/'start-sha256.json').read_bytes())[name],[(bisect_right(breaks,k)+1,c,w,'name') for _,c,w,k in sites]

def physical(ref,word):
    loc=ref.location
    if not loc.file:return
    p=Path(str(loc.file))
    line=loc.line-int(p in cc.files)
    p=cc.files.get(p,p)
    if not p.is_absolute() or line<=0 or not p.is_file():return
    row=cc.line_at(p,line)
    c=cc.utf16(row,loc.column,word)
    if c is not None:return (relative(p),line,c+1)

def measure(out,base,name):
    f=ROOT/name
    digest,sites=read_sites(base,name)
    assert sha(f)==digest
    init(out)
    def visit(file,tu,code,args):
        ci=cc.ci
        main=tu.get_file(str(file))
        lines=code.split('\n')
        rows=[]
        cache={}
        def destinations(ref,word):
            if not ref:return []
            k=(ref.hash,word)
            if k not in cache:
                targets=set()
                for node in (ref,ref.canonical,ref.get_definition()):
                    if node and (hit:=physical(node,word)):targets.add(hit)
                cache[k]=sorted(targets)
            return cache[k]
        for y,x,w,kind in sites:
            src=cc.line_at(f,y)
            tag=category(w,src,(y,x,w),{},[],set())
            col=len(src.encode('utf-16-le')[:2*(x-1)].decode('utf-16-le').encode())+1
            if lines[y-1].encode()[col-1:].startswith(w.encode()):
                loc=ci.SourceLocation.from_position(tu,main,y,col)
                cur=ci.Cursor.from_location(tu,loc)
                ref=cur.referenced
                if tag=='reference' and 1<=cur._kind_id<=39 and cur.spelling==w and cur.location==loc:
                    tag='declaration'
                targets=[t for t in destinations(ref,w) if t!=(name,y,x)]
                if not targets and tag=='reference' and ref and ref._kind_id==501:
                    targets=destinations(ref,ref.spelling)
                rows.append([y,x,w,tag,targets,cur._kind_id])
            else:rows.append([y,x,w,tag,[],0])
        errors=[str(d) for d in tu.diagnostics if d.severity>=3]
        return dict(sha=digest,rows=rows,errors=errors[:6],error_count=len(errors))
    if sites:
        data=cc.collect(f,True,True,visitor=visit,consumer=paired_consumer(f))
    else:data=dict(sha=digest,rows=[],errors=[],error_count=0)
    assert sha(f)==digest
    write(out/'reference'/(name+'.json.gz'),data)
    return len(sites),sum(bool(r[4])for r in data['rows']),data['error_count']

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('run')
    ap.add_argument('--base',required=True)
    ap.add_argument('--jobs',type=int,default=4)
    ap.add_argument('--one')
    ap.add_argument('--only',default='')
    a=ap.parse_args()
    out=OUT/a.run
    base=OUT/a.base
    if a.one:
        print(json.dumps(measure(out,base,a.one)))
        return
    frozen=json.loads((base/'start-sha256.json').read_bytes())
    for f,d in frozen.items():
        if sha(ROOT/f)!=d:raise RuntimeError('source changed '+f)
    if not (out/'interfaces/modules.json').exists():
        stage(out,[ROOT/f for f in frozen])
        (out/'manifest.json').write_text(json.dumps(frozen),encoding='utf8')
    if json.loads((out/'manifest.json').read_bytes())!=frozen:raise RuntimeError('manifest changed')
    def task(f):
        cmd=[sys.executable,'-E','-s','-B','-X','utf8',__file__,a.run,'--base',a.base,'--one',f]
        try:
            child=subprocess.run(cmd,capture_output=True,timeout=200)
            if child.returncode:return [f,child.returncode,child.stderr[-480:].decode('utf8','replace')]
            return [f,*json.loads(child.stdout.splitlines()[-1])]
        except Exception as e:return [f,-1,str(e)]
    jobs=[f for f in frozen if re.search(a.only,f) and not (out/'reference'/(f+'.json.gz')).exists()]
    jobs.sort(key=lambda f:-(ROOT/f).stat().st_size)
    counts=Counter()
    with ThreadPoolExecutor(a.jobs)as pool,(out/'measure.jsonl').open('a',encoding='utf8')as log:
        for i,fut in enumerate(as_completed(pool.submit(task,f)for f in jobs),1):
            rec=fut.result()
            print(json.dumps(rec,ensure_ascii=False),file=log,flush=True)
            if len(rec)!=4:counts['failed']+=1
            else:counts.update(files=1,sites=rec[1],targets=rec[2])
            if i%50==0:print(counts,flush=True)
    print(counts)
    return int(bool(counts['failed']))
if __name__=='__main__':sys.exit(main())