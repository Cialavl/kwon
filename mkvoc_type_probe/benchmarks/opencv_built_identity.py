"""Check divergent targets in the same configured LLVM translation unit."""
from opencv_built import *
from opencv_built_llvm import options,lines,path_of,runtime,point
from collections import Counter,defaultdict
import csv,ctypes

def symbol(tu,ci,loc,word,allowed):
    name,l,c=loc
    path=SRC/name
    if path not in allowed:return
    body=lines(path)
    if not 1<=l<=len(body):return
    row=body[l-1]
    prefix=row.encode('utf-16-le')[:2*(c-1)].decode('utf-16-le',errors='replace')
    if not row[len(prefix):].startswith(word):return
    pos=ci.SourceLocation.from_position(tu,tu.get_file(str(path)),l,1+len(prefix.encode('utf-8')))
    cur=ci.Cursor.from_location(tu,pos)
    if cur._kind_id not in range(1,40) or cur.spelling!=word or cur.location!=pos:return
    invalid=ci.conf.lib.clang_isInvalidDeclaration
    invalid.argtypes=[ci.Cursor]
    invalid.restype=ctypes.c_uint
    if invalid(cur):return
    usr=cur.get_usr()
    if usr:return (usr,cur._kind_id,cur.is_definition())

def verify(task):
    name,checksum,items,owner=task
    path=SRC/name
    text=read(path,checksum)
    _,ci,index=runtime()
    unit=SRC/owner if owner else path
    flags,source=options(unit)
    tu=index.parse(str(unit),args=flags,unsaved_files=[(str(path),text)],options=513)
    eligible=not any(d.severity>=3 for d in tu.diagnostics)
    allowed={path,unit}|{path_of(h.include.name) for h in tu.get_includes() if h.include}
    cache={}
    def lookup(item,w):
        key=(*item,w)
        if key not in cache:cache[key]=symbol(tu,ci,item,w,allowed)
        return cache[key]
    for row in items:
        status='unverified'
        ref=json.loads(row['reference'])
        hits=json.loads(row['actual'])
        usr=''
        word=row['word']
        if eligible and len(hits)==1 and not (row['extra'] and '"condition"' in row['extra']):
            actual=lookup(hits[0],word)
            if actual:
                for a in ref:
                    original=lookup(a,word)
                    if not original:continue
                    status='different_usr'
                    if actual[0]==original[0]:
                        usr=actual[0]
                        status='same_usr'
                        if actual[1]==original[1]==22:status='same_namespace'
                        elif actual[2] and not original[2]:status='same_definition'
                        elif original[2] and not actual[2]:status='same_declaration'
                        break
        row.update(audit=status,usr=usr)
    return items

def main(label,jobs,oracle='llvm1'):
    db=connect()
    coverage(db,oracle)
    parents={p:json.loads(m).get('owner') for p,m in db.execute(
        'select f.path,r.meta from runs r join files f on r.file=f.id where r.label=?',(oracle,))}
    checksums=dict(db.execute('select path,sha from files'))
    grouped=defaultdict(list)
    with (HOME/(label+'-issues.csv')).open(encoding='utf-8-sig',newline='') as stream:
        items=csv.DictReader(stream)
        fields=items.fieldnames
        for row in items:
            if row['evidence']=='ref' and row['status']=='different' and row['actual']:
                grouped[row['path']].append(row)
    total=defaultdict(Counter)
    with (HOME/(label+'-verified.csv')).open('w',encoding='utf-8-sig',newline='') as out:
        writer=csv.DictWriter(out,fieldnames=fields+['audit','usr'])
        writer.writeheader()
        print('Divergent files',len(grouped),'positions',sum(map(len,grouped.values())),flush=True)
        with ProcessPoolExecutor(jobs) as pool:
            for rows in pool.map(verify,[(f,checksums[f],items,parents[f]) for f,items in grouped.items()]):
                for row in rows:
                    writer.writerow(row)
                    for name in ('all',row['context'],'local' if Path(row['path'])==Path(json.loads(row['reference'])[0][0]) else 'cross'):
                        total[name][row['audit']]+=1
    (HOME/(label+'-verified.json')).write_text(json.dumps(total,indent=2),encoding='utf-8')
    print(json.dumps(total))

if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('--label',default='kwon1')
    cli.add_argument('--oracle',default='llvm1')
    cli.add_argument('-j',type=int,default=6)
    opt=cli.parse_args()
    main(opt.label,opt.j,opt.oracle)
