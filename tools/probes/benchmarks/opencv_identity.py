"""Verify distinct physical locations in a common TU. Do not change the raw score."""
import argparse,csv,json,hashlib
from collections import defaultdict,Counter
from opencv_oracle import BASE, runtime, LLVM, directories, lines, path_of, point
from opencv_sites import Path,HOME,connect,text_of,MAN
from opencv_inputs import save

def parse(path,text,std):
    _,ci,index=runtime()
    flags=['-x','c++','-std=c++'+std,'--target=x86_64-pc-windows-msvc','-fms-extensions',
           '-fms-compatibility-version=19.52','-resource-dir='+str(LLVM/'lib/clang/23'),
           '-w','-ferror-limit=100','-nostdinc','-DNOMINMAX','-D_MT','-DNDEBUG','-D_WINDOWS','-DWIN32']
    if path.is_relative_to(BASE/'modules') and 'src' in path.relative_to(BASE).parts:
        flags+=['-D__OPENCV_BUILD=1']
    flags.extend('-I'+str(p) for p in directories())
    return index.parse(str(path),args=flags,unsaved_files=[(str(path),text)],options=513)

def identity(tu,item,word,allowed):
    path,l,c=item
    path=BASE/path
    if path not in allowed:return
    body=lines(path)
    if not (1<=l<=len(body)):return
    row=body[l-1]
    prefix=row.encode('utf-16-le')[:2*(c-1)].decode('utf-16-le')
    if not row[len(prefix):].startswith(word):return
    from clang.cindex import Cursor
    cur=Cursor.from_location(tu,tu.get_location(str(path),(l,1+len(prefix.encode('utf8')))))
    if cur._kind_id not in range(1,40) or cur.spelling!=word:return
    here=cur.location
    if (not here.file or path_of(here.file.name)!=path or here.line!=l or point(row,here.column)+1!=c):return
    usr=cur.get_usr()
    if usr:return usr,cur._kind_id,cur.is_definition()

def all_rows(db,engine):
    return db.execute("""select c.site,s.word,f.path,f.sha,s.line,s.col,c.kind,r.targets,k.targets
        from comparisons c cross join sites s on s.id=c.site cross join files f on s.file=f.id
        cross join results r on r.site=c.site and r.pass=c.oracle cross join results k on k.site=c.site and k.pass=c.engine
        where c.engine=? and c.oracle='reference1' and c.result='different' and c.evidence='ref'
        and c.kind not in ('macro','include') and k.state='single'""",(engine,)).fetchall()

def main(engine):
    db=connect()
    stamp=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    db.execute("""CREATE TABLE IF NOT EXISTS target_identity(stamp TEXT,word TEXT,a TEXT,b TEXT,source TEXT,
         evidence TEXT,usr TEXT, PRIMARY KEY(stamp,word,a,b)) WITHOUT ROWID""")
    seen={(w,a,b):(source,ev,usr) for w,a,b,source,ev,usr in db.execute(
        "SELECT word,a,b,source,evidence,usr FROM target_identity WHERE stamp=?",(stamp,))}
    rows=all_rows(db,engine)
    groups=defaultdict(set)
    for sid,word,source,sha,l,c,kind,a,b in rows:
        groups[source,sha].add((word,a,b))
    for (source,sha),keys in sorted(groups.items(),key=lambda p:-len(p[1])):
        keys=keys-seen.keys()
        if not keys:continue
        path=BASE/source
        text=text_of(source,sha)
        for std in ('17','23'):
            pending=keys-seen.keys()
            if not pending:break
            tu=parse(path,text,std)
            if any(d.severity>=3 for d in tu.diagnostics):continue
            allowed={path}|{path_of(h.include.name) for h in tu.get_includes() if h.include}
            with db:
                for word,a,b in pending:
                    src=identity(tu,json.loads(a)[0],word,allowed)
                    dst=identity(tu,json.loads(b)[0],word,allowed)
                    if not src or not dst:continue
                    ev='distinct_usr'
                    if src[0]==dst[0]:
                        if src[1]==dst[1]==22:ev='namespace'
                        elif dst[2] and not src[2]:ev='definition'
                        elif src[2] and not dst[2]:ev='declaration'
                        else:ev='same_usr'
                    seen[word,a,b]=(source+' (C++'+std+')',ev,src[0] if src[0]==dst[0] else '')
                    db.execute("INSERT OR IGNORE INTO target_identity VALUES(?,?,?,?,?,?,?)",
                               (stamp,word,a,b,*seen[word,a,b]))
    counts=Counter()
    with (HOME/(engine+'-identity.csv')).open('w',encoding='utf-8-sig',newline='') as fp:
        w=csv.writer(fp)
        w.writerow(('source','line','col','word','kind','expected','actual','witness','evidence','usr'))
        for sid,word,source,sha,l,c,kind,a,b in rows:
            details=seen.get((word,a,b),('','unverified',''))
            w.writerow((source,l,c,word,kind,a,b,*details))
            counts[details[1]]+=1
    save(HOME/(engine+'-identity.json'),dict(snapshot=MAN['digest'],engine=engine,counts=counts))
    print(counts)

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('engine')
    main(p.parse_args().engine)
