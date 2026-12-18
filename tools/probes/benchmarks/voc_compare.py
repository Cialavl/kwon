"""Reconcile a fresh scan against separately collected spelling references.
Keep incomplete cases visible; fail when a manifest changes. No historical rows.
"""
from pathlib import Path
from functools import lru_cache
from collections import Counter,defaultdict
import argparse,csv,gzip,hashlib,json,sys,re
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from voc_f12 import ROOT,OUT,relative,sources
from voc_report import NOT_REF,category
from cpp_navigation import source_roots

def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def read(p):
    with gzip.open(p,'rt',encoding='utf8')as stream:return json.load(stream)
@lru_cache(None)
def normalize(name):
    p=ROOT/name
    for sdk,src in source_roots():
        if p.is_relative_to(src):
            other=sdk/p.relative_to(src)
            if other.exists() and sha(other)==sha(p):p=other
    return str(p).casefold()
def coord(t):
    return normalize(t[0]),t[1],t[2]
@lru_cache(1024)
def lines(path):return (ROOT/path).read_text(encoding='utf-8-sig',errors='replace').splitlines()
@lru_cache(20000)
def ns(path,y,x,word):
    row=lines(path)[y-1]
    pos=len(row.encode('utf-16-le')[:2*(x-1)].decode('utf-16-le'))
    if row[pos:pos+len(word)]!=word:return
    for m in re.finditer(r'\bnamespace\s+([\w:]+)\s*\{',row):
        if m.start(1)<=pos<m.end(1):return row[m.start(1):pos+len(word)]
def check(found,exp,k,w):
    if len(found)!=1:return 'ambiguous'
    t=found[0]
    if any(coord(a)==coord(t) for a in exp):return 'exact'
    if k==46:
        owner=ns(*t,w)
        if owner and any(ns(*a,w)==owner for a in exp):return 'namespace'
    return 'different'

def compare(folder,reference,partial=False):
    manifest=json.loads((folder/'manifest-sha256.json').read_bytes())
    assert manifest==json.loads((reference/'manifest.json').read_bytes())
    if manifest!={relative(p):sha(p) for p in sources()}:raise ValueError('Live inputs changed')
    counts=Counter()
    variants=Counter()
    missing=Counter()
    issues=[]
    files=0
    for name,digest in manifest.items():
        probe=reference/'reference'/(name+'.json.gz')
        if partial and not probe.exists():continue
        oracle=read(probe)
        measured=read(folder/(name+'.json.gz'))
        assert measured['sha']==oracle['sha']==digest
        files+=1
        refs={(y,x,w):(cat,exp,k) for y,x,w,cat,exp,k in oracle['rows']}
        for y,x,w,role,status,hits in measured['rows']:
            if role in NOT_REF or role=='module':continue
            text=lines(name)[y-1]
            category0=category(w,text,(y,x,w),{},[],set())
            tag,expected,k=refs.get((y,x,w),('reference',[],0))
            actual=[h[:3] for h in hits]
            if category0 in ('attribute','ms-extension') and not expected:state=category0
            elif tag=='declaration' and not expected:state='declaration'
            elif not actual:state='missing' if expected else 'missing-unbound'
            elif status in ('self','error','check'):state=status
            elif not expected:state='unverified'
            else:state=check(actual,expected,k,w)
            counts[state]+=1
            if state not in ('exact','namespace','attribute','ms-extension','declaration'):
                issues.append((name,y,x,w,state,k,json.dumps(actual,ensure_ascii=False),json.dumps(expected,ensure_ascii=False),text[:240]))
                if state=='different':variants[(w,k)]+=1
                if state.startswith('missing'):missing[w]+=1
    print(files,counts,flush=True)
    print('differences',variants.most_common(23))
    print('missing',missing.most_common(18))
    if partial:return
    with (folder/'reference-issues.csv').open('w',encoding='utf-8-sig',newline='')as stream:
        writer=csv.writer(stream)
        writer.writerow(['file','line','column','identifier','state','cursor','actual','compiler','snippet'])
        writer.writerows(issues)
    result=dict(files=files,status=counts,source=reference.name)
    (folder/'reference.json').write_text(json.dumps(result,indent=2),encoding='utf8')
if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('folder')
    ap.add_argument('reference')
    ap.add_argument('--partial',action='store_true')
    a=ap.parse_args()
    compare(OUT/a.folder,OUT/a.reference,a.partial)