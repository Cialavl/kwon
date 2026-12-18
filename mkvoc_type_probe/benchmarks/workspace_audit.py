"""Reconcile a live full mkvoc scan without mixing changed source coordinates.

The base run is kept intact. Reuse only byte-identical sources and recheck
module destinations and header paths against the current disk manifest.
"""
import argparse,csv,gzip,hashlib,json,re,sys,shutil
from functools import lru_cache
from pathlib import Path
from collections import Counter,defaultdict
from types import SimpleNamespace
from concurrent.futures import ProcessPoolExecutor,as_completed
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from voc_f12 import ROOT,OUT,sources,relative,init,run_one
from cpp_header_index import INCLUDE,include_at
from cpp_navigation import file_modules
from cpp_environment import environment,system_roots,database,extract
from voc_report import category

def read(p):
    with gzip.open(p,'rt',encoding='utf8') as stream:return json.load(stream)

def snapshot():
    return {relative(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in sources()}

def reconcile(base,out,jobs):
    out.mkdir(exist_ok=True,parents=True)
    before=snapshot()
    checkpoint=out/'start-sha256.json'
    first=checkpoint if checkpoint.is_file() else base/'start-sha256.json'
    previous=json.loads(first.read_bytes()) if first.exists() else {}
    changed={k for k in previous.keys()|before.keys() if previous.get(k)!=before.get(k)}
    # A changed dependency invalidates every transitive user, including misses.
    providers={}
    edges=defaultdict(set)
    for name in before:
        p=ROOT/name
        for mod,role,hit in file_modules(p,p.stat().st_mtime_ns):
            if role=='interface':providers[mod]=name
            else:edges[name].add(mod)
    while True:
        new={n for n,mods in edges.items() if n not in changed and any(providers.get(m) in changed for m in mods)}
        if not new:break
        changed.update(new)
    affected=[]
    for name,sha in before.items():
        f=out/(name+'.json.gz')
        src=f if f.exists() else base/(name+'.json.gz')
        binding=OUT/'bindings'/(name+'.json')
        if (src.is_file() and name not in changed and
            (not binding.exists() or src.stat().st_mtime_ns>=binding.stat().st_mtime_ns)):
            info=read(src)
            invalid=any((f in changed or not (ROOT/f).is_file()) for f in
                        {h[0] for row in info['rows'] for h in row[5]})
            if info['sha']==sha and not invalid and not info['errors'] and not info['diagnostics']:
                if src!=f:
                    f.parent.mkdir(parents=True,exist_ok=True)
                    shutil.copy2(src,f)
                continue
        affected.append(ROOT/name)
    print('sources',len(before),'refresh',len(affected),flush=True)
    if affected:
        with ProcessPoolExecutor(max_workers=jobs,initializer=init) as pool:
            for task in as_completed(pool.submit(run_one,p,out) for p in sorted(affected,key=lambda f:-f.stat().st_size)):
                try:print(task.result(),flush=True)
                except FileNotFoundError:
                    if before==snapshot():raise
    checkpoint.write_text(json.dumps(before),encoding='utf8')
    if before!=snapshot():return False
    (out/'manifest-sha256.json').write_text(json.dumps(before,indent=2),encoding='utf8')
    return True

@lru_cache(maxsize=1)
def other_search_roots():
    ninja=ROOT.parent/'build/voc-ninja/build.ninja'
    rows=database(ninja,ninja.stat().st_mtime_ns)
    result={d for args,folder,_ in rows.values() for d in extract(args,folder,ninja).includes}
    result.update(Path('C:/Program Files (x86)/Intel/oneAPI/mkl').glob('*/include'))
    return result

def header_reference(p,label):
    # No active object rule. Check all recorded include directories. Use
    # consuming translation units for competing SDKs, never the F12 output.
    if Path(label).anchor or '..' in Path(label).parts:return
    choices={(d/label).resolve() for d in other_search_roots() if (d/label).is_file()}
    if len(choices)>1:
        selected=set()
        for q in p.parent.glob('*.cpp'):
            if not re.search(r'(?m)^\s*#\s*include\s*"'+re.escape(p.name)+'"',q.read_text(encoding='utf-8-sig')):continue
            hit=next(((d/label).resolve() for d in environment(q).includes if (d/label).is_file()),None)
            if hit:selected.add(hit)
        if selected:choices=selected
    if len(choices)==1:return choices.pop()

def headers(p,text):
    unit=SimpleNamespace(path=str(p),tree=SimpleNamespace(text=text),compile_profile=environment(p))
    start=0
    for line,s in enumerate(text.split('\n'),1):
        m=INCLUDE.match(s)
        if m:
            label=m[1] or m[2]
            paths=[Path(h['path']) for h in include_at(unit,start+m.start(1 if m[1] else 2)+1) or []]
            roots=([p.parent] if m[1] else [])+list(unit.compile_profile.includes)+list(system_roots())
            target=next(((d/label).resolve() for d in roots if (d/label).is_file()),None)
            if not target:target=header_reference(p,label)
            paths=[q.resolve() for q in paths]
            status=('pass' if paths==[target] else 'different') if target else ('unknown' if paths else 'missing')
            if status=='missing' and '..' in Path(label).parts:
                status='absent_relative_file'
            if status=='missing' and re.search(r'(?ms)^\s*#ifdef\s+_WIN32\s*$[^#]*(?:#include[^\n]*\n[^#]*)*#else\b(?:(?!#\s*(?:if|else|endif)).)*\Z',text[:start]):
                # Require an independent preprocessing trace on the same bytes.
                links=OUT/'bindings'/(relative(p)+'.json')
                if links.exists():
                    record=json.loads(links.read_bytes())
                    if (record.get('digest')==hashlib.sha256(text.encode()).hexdigest() and
                            any(a<line<b for a,b in record.get('inactive',[]))):
                        status='inactive_windows'
            yield (relative(p),line,label,status,str(target or ''),' | '.join(map(str,paths)))
        start+=len(s)+1

def audit(out):
    manifest=json.loads((out/'manifest-sha256.json').read_bytes())
    if manifest!=snapshot():raise RuntimeError('Inputs have changed. Reconcile before audit.')
    providers=defaultdict(list)
    for name in manifest:
        p=ROOT/name
        if p.suffix.lower() in ('.cppm','.ixx','.mpp','.ccm','.cxxm'):
            for mod,role,hit in file_modules(p,p.stat().st_mtime_ns):
                if role=='interface':
                    at=hit['range']['start']
                    providers[mod].append((p,at['line']+1,at['character']+1))
    totals=Counter()
    modules=[]
    includes=[]
    failures=[]
    for name,sha in manifest.items():
        p=ROOT/name
        info=read(out/(name+'.json.gz'))
        if sha!=info['sha']:raise RuntimeError('Stale source '+name)
        totals.update(files=1,lines=info['lines'],errors=len(info['errors']),diagnostics=info['diagnostics'])
        text=p.read_text(encoding='utf-8-sig')
        lines=text.splitlines()
        includes.extend(headers(p,text))
        for l,c,word,kind,status,hits in info['rows']:
            if kind in ('decl','directive','body','function'):continue
            totals[status]+=1
            if kind=='module':
                real=[(ROOT/f,y,x) for f,y,x,*_ in hits]
                ref=providers.get(word,[])
                if not ref and len(real)==1 and not real[0][0].is_relative_to(ROOT) and real[0][0].is_file():
                    dest=real[0][0]
                    for mod,role,hit in file_modules(dest,dest.stat().st_mtime_ns):
                        if mod==word and role=='interface':
                            at=hit['range']['start']
                            ref.append((dest,at['line']+1,at['character']+1))
                state='pass' if len(ref)==1 and real==ref else 'different' if ref else 'unknown' if real else 'missing'
                modules.append((name,l,word,state,str(ref),str(real)))
            if status in ('miss','self','error','check'):
                fragment=lines[l-1] if l<=len(lines) else ''
                typ=category(word,fragment,(l,c,word),{},[],set())
                failures.append((name,l,c,word,kind,status,typ,fragment[:190]))
    for filename,rows in [('modules',modules),('includes',includes),('unresolved',failures)]:
        with (out/(filename+'.csv')).open('w',encoding='utf-8-sig',newline='') as f:
            w=csv.writer(f)
            w.writerow(['file','line','word','status','expected','actual'] if filename!='unresolved' else
                       ['file','line','col','word','kind','status','classification','source'])
            w.writerows(rows)
    result=dict(totals=totals,modules=Counter(row[3] for row in modules),includes=Counter(row[3] for row in includes),
                unresolved=Counter(row[3] for row in failures).most_common(20))
    (out/'workspace.json').write_text(json.dumps(result,indent=2),encoding='utf8')
    print(result)
    if manifest!=snapshot():raise RuntimeError('Changed inputs during final audit')
    return int(any(totals[x] for x in ('errors','diagnostics')) or any(row[3]!='pass' for row in modules)
               or any(row[3] not in ('pass','inactive_windows') for row in includes))

if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('base')
    ap.add_argument('name')
    ap.add_argument('--report',action='store_true')
    ap.add_argument('--jobs',type=int,default=3)
    a=ap.parse_args()
    if a.name==a.base:ap.error('Keep original run separate')
    if not a.report:
        for _ in range(6):
            if reconcile(OUT/a.base,OUT/a.name,a.jobs):break
            print('Changed inputs, reconciling',flush=True)
        else:raise RuntimeError('Continuous source changes. No stable manifest.')
    sys.exit(audit(OUT/a.name))
