"""Compare the last source-only run with the preserved round-one inputs."""
import csv,json
from collections import Counter
from opencv_inputs import OUT,inputs,save

def read_rows(path):
    with path.open(encoding='utf-8-sig',newline='') as f:
        yield from csv.DictReader(f)

def diagnostics(folder,digest):
    manifest=json.loads((folder/'buffers.json').read_bytes())
    if manifest['snapshot']!=digest:raise ValueError('Source digest changed')
    counts=Counter()
    first={}
    for item in read_rows(folder/'diagnostics.csv'):
        counts[item['file']]+=1
        first.setdefault(item['file'],item['message'])
    if sum(counts.values())!=manifest['totals']['diagnostics']:raise ValueError(folder)
    return counts,first,{r['path'] for r in manifest['exceptions']}

def sites(folder,digest):
    if json.loads((folder/'f12.json').read_bytes())['snapshot']!=digest:raise ValueError(folder)
    locations={}
    for r in read_rows(folder/'f12.csv'):
        k=tuple(r[name] for name in ('file','line','column','kind','word','expected','target_line','target_column'))
        if k in locations:raise ValueError(k)
        locations[k]=r['status'],r.get('conditions','')
    return locations

def compare():
    x=inputs()
    folder=OUT/'auto'
    old,_,old_errors=diagnostics(OUT/'source',x['digest'])
    new,first,new_errors=diagnostics(folder,x['digest'])
    before=sites(OUT/'default',x['digest'])
    after=sites(folder,x['digest'])
    if before.keys()!=after.keys():raise ValueError('Different probe locations')
    changed=Counter()
    with (folder/'diagnostic-delta.csv').open('w',encoding='utf-8-sig',newline='') as f:
        out=csv.writer(f)
        out.writerow(['file','first_count','auto_count','delta','change','first_auto_message'])
        for row in x['files']:
            k=row['path']
            if k in new_errors:kind='failed'
            elif k in old_errors:kind='recovered'
            elif old[k] and new[k]:kind='both'
            elif new[k]:kind='new'
            elif old[k]:kind='cleared'
            else:kind='clean'
            changed[kind]+=1
            out.writerow([k,old[k],new[k],new[k]-old[k],kind,first.get(k,'')])
    result=dict(snapshot=x['digest'],files=changed,sites=len(after),
                confirmed=sum(v==('exact','') for v in after.values()),
                conditional=sum(status=='exact' and bool(cond) for status,cond in after.values()),
                regressions=[k for k in before if before[k][0]=='exact' and after[k]!=before[k]])
    save(folder/'comparison.json',result)
    print(result)

if __name__=='__main__':compare()
