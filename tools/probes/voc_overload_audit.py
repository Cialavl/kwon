"""Check the original set-valued cases without changing the raw coordinate metric."""
import argparse
from collections import Counter
import csv
import gzip
import json
from voc_adjudicate import key,physical,point,csv_rows
from voc_f12 import OUT,ROOT,relative,sources
from voc_overloads import candidates,load,traced


def audit(run,baseline):
    frozen = {key(row):row for row in csv_rows(baseline,'overlap.csv')}
    rows = {key(row):row for row in csv_rows(run,'overlap.csv')}
    cases = {f:c for f in sources() if (c:=candidates(load(f)))}
    witnesses,_ = traced(cases)
    if set(rows)!=set(frozen):
        raise ValueError('raw comparison sites changed')
    known = {(f,l+1,c+1,w) for f,sites in cases.items() for l,c,w in sites}
    if known!=set(frozen):
        raise ValueError('candidate groups differ from frozen cohort')
    counts = Counter()
    methods = Counter()
    changes = Counter()
    for file in sources():
        name = relative(file)+'.json.gz'
        with gzip.open(baseline/name) as stream:
            old = json.load(stream)
        with gzip.open(run/name) as stream:
            new = json.load(stream)
        if old['sha']!=new['sha'] or len(old['rows'])!=len(new['rows']):
            raise ValueError(name)
        for a,b in zip(old['rows'],new['rows']):
            if a[:4]!=b[:4]:
                raise ValueError((name,a[:4],b[:4]))
            if a[4:]!=b[4:]:
                if (file,*a[:3]) not in frozen:
                    raise ValueError(('changed outside cohort',name,a[:4]))
                changes[a[4]+' -> '+b[4]]+=1
    with (run/'verified-results.csv').open('w',encoding='utf-8-sig',newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(['文件','行','列','名称','结论','依据','原始落点数','本次目标','完整 Clang 候选','源码','逐目标证据'])
        for site,row in rows.items():
            file,l,c,w = site
            evidence = witnesses[file][l-1,c-1,w]
            expected = {(p,a+1,b+1) for p,a,b in evidence}
            actual = {point(hit) for hit in json.loads(row[7])}
            original = {point(hit) for hit in json.loads(row[8])}
            if original!={point(hit) for hit in json.loads(frozen[site][8])}:
                raise ValueError(('raw candidates changed',site))
            if not actual or not actual<=original or actual!=expected or not all(physical(h,w) for h in actual):
                status = '待复核'
            else:
                status = '唯一落点' if len(expected)==1 else '多实例'
            counts[status]+=1
            kinds = sorted({e['method'] for examples in evidence.values() for e in examples})
            methods.update(kinds)
            proof = [[relative(p),a+1,b+1,examples] for (p,a,b),examples in sorted(evidence.items())]
            writer.writerow([*row[:4],status,' + '.join(kinds),len(original),*row[7:10],
                             json.dumps(proof,ensure_ascii=False)])
    result = dict(cases=len(frozen),counts=counts,methods=methods,changes=changes,
                  outside_changes=0,baseline=baseline.name)
    (run/'overload-audit.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(result)
    if counts['待复核']:
        raise ValueError('unverified locations')


if __name__=='__main__':
    cli = argparse.ArgumentParser()
    cli.add_argument('run')
    cli.add_argument('--baseline',default='round13')
    args = cli.parse_args()
    audit(OUT/args.run,OUT/args.baseline)
