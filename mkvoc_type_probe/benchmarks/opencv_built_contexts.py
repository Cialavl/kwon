"""Investigate header macro targets in actual including translation units from this build."""
from opencv_built import *
from opencv_built_llvm import options,profiles,path_of,runtime,lines,point
from collections import defaultdict
import csv

def plan(headers):
    # No guessed ownership. MSVC printed its /showIncludes output in this build's console log.
    commands,_=profiles()
    output={Path(rows[0]['output']):p for p,rows in commands.items() if len(rows)==1}
    wanted={str(SRC/h).lower():h for h in headers}
    groups=defaultdict(set)
    current=None
    with (OUT/'build.log').open(encoding='utf8',errors='replace') as log:
        for raw in log:
            if raw.startswith('['):
                m=re.match(r'\[\d+/\d+\] Building CXX object (.+)',raw)
                current=output.get(BUILD/m[1].strip()) if m else None
            elif current and raw.startswith(('注意: 包含文件:', 'Note: including file:')):
                h=wanted.get(os.path.normcase(os.path.normpath(raw.split(':',2)[2].strip())))
                if h:groups[current].add(h)
    tasks=[]
    for exporting in (False,True):
        avail={p:h for p,h in groups.items() if ('-DCVAPI_EXPORTS' in options(p)[0])==exporting}
        left=set(headers)
        while avail:
            path=max(avail,key=lambda p:len(avail[p]&left))
            take=avail.pop(path)&left
            if not take:break
            tasks.append((path,'export' if exporting else 'consumer',{k:headers[k] for k in take}))
            left-=take
    return tasks

def check(task):
    path,mode,group=task
    _,ci,index=runtime()
    flags,kind=options(path)
    assert kind=='direct'
    tu=index.parse(str(path),args=flags,options=513)
    errors=[d.spelling for d in tu.diagnostics if d.severity>=3]
    included={path_of(e.include.name) for e in tu.get_includes() if e.include}
    result={}
    for file,rows in group.items():
        header=SRC/file
        f=tu.get_file(str(header)) if header in included else None
        for n,word,l,c,expected,actual in rows:
            status='no_binding'
            dst=None
            if errors:status='diagnostics'
            elif not f:status='not_included'
            else:
                s=lines(header)[l-1]
                prefix=s.encode('utf-16-le')[:2*(c-1)].decode('utf-16-le')
                loc=ci.SourceLocation.from_position(tu,f,l,1+len(prefix.encode('utf-8')))
                cur=ci.Cursor.from_location(tu,loc)
                ref=cur.referenced
                if ref and ref._kind_id==501 and ref.spelling==word and ref.location.file:
                    p=path_of(ref.location.file.name)
                    dst=[relative(p),ref.location.line,point(lines(p)[ref.location.line-1],ref.location.column)+1]
                    status='actual' if dst==actual else 'reference' if dst==expected else 'other'
            result[n]=(status,relative(path),pack(dst))
    return mode,result

def main(label):
    headers=defaultdict(list)
    with (HOME/(label+'-verified.csv')).open(encoding='utf-8-sig',newline='') as stream:
        rows=[r for r in csv.DictReader(stream) if r['audit']=='unverified']
    for i,row in enumerate(rows):
        headers[row['path']].append((i,row['word'],int(row['line']),int(row['col']),
                                      json.loads(row['reference'])[0],json.loads(row['actual'])[0]))
    tasks=plan(headers)
    print(len(headers),'headers',len(tasks),'real TUs',flush=True)
    observed=defaultdict(dict)
    with ProcessPoolExecutor(6) as pool:
        for mode,result in pool.map(check,tasks):observed[mode].update(result)
    counts=Counter()
    fields=['path','line','col','word','reference','actual','export','export_tu','export_dst','consumer','consumer_tu','consumer_dst']
    with (HOME/(label+'-contexts.csv')).open('w',encoding='utf-8-sig',newline='') as out:
        writer=csv.writer(out)
        writer.writerow(fields)
        for i,row in enumerate(rows):
            result=[observed[m].get(i,('no_command','','')) for m in ('export','consumer')]
            counts[row['word'],result[0][0],result[1][0]]+=1
            writer.writerow([*(row[k] for k in fields[:6]),*result[0],*result[1]])
    print(counts)

if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('--label',default='kwon1')
    main(cli.parse_args().label)
