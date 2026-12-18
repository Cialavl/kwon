"""Recheck different physical destinations in each actual including TU."""
from opencv_build_scope import *
from opencv_built_identity import symbol
from opencv_built_llvm import runtime,options,path_of

def main(prefix='activity'):
    with (HOME/(prefix+'-replay.csv')).open(encoding='utf-8-sig',newline='') as f:
        items=list(csv.DictReader(f))
    _,ci,index=runtime()
    cases=defaultdict(list)
    for row in items:
        if row['result']=='different':cases[row['source']].append(row)
    for name,rows in cases.items():
        p=SRC/name
        flags,kind=options(p)
        if kind!='direct':continue
        tu=index.parse(str(p),args=flags,options=513)
        if any(d.severity>=3 for d in tu.diagnostics):continue
        allowed={p}|{path_of(e.include.name) for e in tu.get_includes() if e.include}
        for row in rows:
            hits=json.loads(row['actual'])
            if len(hits)!=1 or row['conditions']:continue
            current=symbol(tu,ci,hits[0],row['word'],allowed)
            if not current:continue
            for other in json.loads(row['expected']):
                original=symbol(tu,ci,other,row['word'],allowed)
                if original and original[0]==current[0]:
                    row['usr']=current[0]
                    row['review']='same_usr'
                    break
    grouped=defaultdict(set)
    with (HOME/(prefix+'-verified.csv')).open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=['path','line','col','word','old','parent','state','source','expected','actual','conditions','result','review','usr'])
        writer.writeheader()
        for row in items:
            row.setdefault('review',row['result'])
            grouped[row['path'],row['line'],row['col']].add(row['review'])
            writer.writerow(row)
    print(Counter('+'.join(sorted(v)) for v in grouped.values()),Counter(r.get('usr') for r in items))
if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('--prefix',default='activity')
    main(cli.parse_args().prefix)
