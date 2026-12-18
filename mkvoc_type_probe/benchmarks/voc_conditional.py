"""Verify inactive declarations by querying the compiler in their own branch."""
from pathlib import Path
import json,sys,argparse,csv
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from benchmarks.voc_reference import init,paired_consumer,sha,cc,ROOT,OUT,load

def inspect(p,tu,code,args):
    rows=set()
    skipped=cc.skipped(tu,p)
    for view,selected in cc.contexts(tu,p,code,args,skipped):
        if selected is None:continue
        for tok,cur in cc.annotated(view):
            loc=tok.location
            if loc.line not in selected or not 1<=cur._kind_id<=39:continue
            if cur.location!=loc or cur.spelling!=tok.spelling:continue
            if cur.get_definition() and cur.get_definition().location!=loc:continue
            col=cc.utf16(cc.line_at(p,loc.line),loc.column,tok.spelling)
            if col is not None:rows.add((loc.line,col+1,tok.spelling))
    return sorted(rows)

if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('reference')
    ap.add_argument('--base',required=True)
    args=ap.parse_args()
    out=OUT/args.reference
    init(out)
    folder=OUT/args.base
    manifest=json.loads((out/'manifest.json').read_bytes())
    assert manifest==json.loads((folder/'manifest-sha256.json').read_bytes())
    with (folder/'reference-issues.csv').open(encoding='utf-8-sig')as records:
        names={r['file'] for r in csv.DictReader(records) if r['state']=='missing-unbound'}
    results={}
    for f in sorted(names):
        p=ROOT/f
        if not any(s.startswith(('#if','#else','#elif')) for s in map(str.lstrip,cc.source(p).splitlines())):continue
        assert sha(p)==manifest[f]
        rows=cc.collect(p,True,True,visitor=inspect,consumer=paired_consumer(p))
        if rows:results[f]=rows
    (out/'conditional-declarations.json').write_text(json.dumps(results),encoding='utf8')
    print(len(results),sum(map(len,results.values())))
