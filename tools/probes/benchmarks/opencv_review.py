"""Cross-check raw mismatches. Keep the original pass and comparison immutable."""
import argparse,csv,hashlib,json,os
from collections import Counter
from opencv_sites import BASE, HOME, Path, connect, text_of, MAN
from opencv_oracle import runtime,LLVM,directories,annotated,point,lines,relative,path_of,skipped,SDK
from opencv_inputs import save

def check(path,text,sites,std,configured):
    _,ci,index=runtime()
    flags=['-x','c++','-std=c++'+std,'--target=x86_64-pc-windows-msvc','-fms-extensions',
           '-fms-compatibility-version=19.52','-resource-dir='+str(LLVM/'lib/clang/23'),
           '-w','-ferror-limit=100','-nostdinc','-DNOMINMAX','-D_MT','-DNDEBUG','-D_WINDOWS','-DWIN32']
    if path.is_relative_to(BASE/'modules') and 'src' in path.relative_to(BASE).parts:
        flags+=['-D__OPENCV_BUILD=1']
    flags.extend('-I'+str(p) for p in directories() if configured or not p.is_relative_to(SDK))
    tu=index.parse(str(path),args=flags,unsaved_files=[(str(path),text)],options=513)
    errors=sum(d.severity>=3 for d in tu.diagnostics)
    disabled=skipped(tu,ci,tu.get_file(str(path)))
    rows={}
    here=text.split('\n')
    def anchor(ref,word):
        loc=ref.location
        if not loc.file:return
        d=path_of(loc.file.name)
        if str(d).startswith('\\\\'):return
        body=here if d==path else lines(d)
        if not 1<=loc.line<=len(body):return
        row=body[loc.line-1]
        col=point(row,loc.column)
        tail=row.encode('utf-16-le')[2*col:].decode('utf-16-le')
        if tail.startswith(word) and (len(tail)==len(word) or not ('a'+tail[len(word)]).isidentifier()):
            return [relative(d),loc.line,col+1]
    byline={line:(sid,w) for (line,col),(sid,w,role) in sites.items() if role=='include'}
    for event in tu.get_includes():
        if event.source and path_of(event.source.name)==path and event.location.line in byline:
            sid,w=byline[event.location.line]
            rows[sid]=([relative(path_of(event.include.name)),1,1],None,None)
    for t,cur in annotated(tu,ci):
        loc=t.location
        if not 1<=loc.line<=len(here):continue
        key=(loc.line,point(here[loc.line-1],loc.column)+1)
        if key not in sites:continue
        sid,word,role=sites[key]
        if t.spelling!=word or loc.line in disabled:continue
        ref=cur.referenced
        if not ref or ref._kind_id==49:continue
        target=anchor(ref,word)
        if not target:continue
        usr=ref.get_usr()
        other=None
        if usr and ref._kind_id in (2,3,4,5,8,21,24,25,26,30,31,32):
            body=ref.get_definition()
            if body and body.get_usr()==usr:other=anchor(body,word)
        rows[sid]=(target,other,usr)
    return rows,disabled,errors

def main():
    cli=argparse.ArgumentParser()
    cli.add_argument('engine')
    args=cli.parse_args()
    db=connect()
    digest=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    db.execute("""CREATE TABLE IF NOT EXISTS review(engine TEXT,site INTEGER,revision TEXT,assessment TEXT,
           c17 TEXT,c23 TEXT,no_sdk TEXT,notes TEXT, PRIMARY KEY(engine,site,revision)) WITHOUT ROWID""")
    files=db.execute("""select distinct f.id,f.path,f.sha from comparisons c cross join sites s on s.id=c.site
        cross join files f on f.id=s.file where c.engine=? and c.oracle='reference1' and c.evidence='ref'
        and c.result not in ('exact','same_usr') and not exists (select 1 from review v
        where v.site=c.site and v.engine=c.engine and v.revision=?)""",(args.engine,digest)).fetchall()
    print('files to review',len(files),flush=True)
    for i,(file,name,sha) in enumerate(files,1):
        data=db.execute("""select s.id,s.line,s.col,s.word,s.role,c.result,r.targets,k.targets,k.details
            from sites s cross join comparisons c on c.site=s.id and c.engine=? and c.oracle='reference1'
            cross join results r on r.pass=c.oracle and r.site=s.id cross join results k on k.pass=c.engine and k.site=s.id
            where s.file=? and c.evidence='ref' and c.result not in ('exact','same_usr')""",(args.engine,file)).fetchall()
        sites={(l,c):(sid,w,role) for sid,l,c,w,role,*_ in data}
        path=BASE/name
        text=text_of(name,sha)
        ref,_,errors=check(path,text,sites,'17',True)
        newer,_,ne=check(path,text,sites,'23',True)
        plain,inactive,pe=check(path,text,sites,'23',False)
        entries=[]
        for sid,l,col,w,role,status,r,k,details in data:
            expected=json.loads(r)[0]
            hits=json.loads(k or '[]')
            actual=hits[0] if len(hits)==1 else None
            old=ref.get(sid)
            fresh=newer.get(sid)
            raw=plain.get(sid)
            if errors or not old or old[0]!=expected:reason='reference_not_reproduced'
            elif status=='conditional':reason='conditional_match'
            elif status in ('self','backend_error','candidate'):reason=status
            elif actual and old[1]==actual and old[2]:reason='same_usr_definition'
            elif actual and fresh and actual in fresh[:2] and not ne:reason='matches_cxx23'
            elif actual and raw and actual in raw[:2] and not pe:reason='matches_source_cxx23'
            elif l in inactive:reason='inactive_without_sdk'
            elif not actual and Path(expected[0]).is_relative_to(SDK):reason='generated_or_sdk_target'
            elif not raw and fresh and fresh[0]==expected:reason='unbound_without_sdk'
            elif not actual:reason='missing'
            else:reason='different'
            note={'errors':[errors,ne,pe],'inactive_without_sdk':l in inactive}
            entries.append((args.engine,sid,digest,reason,*map(json.dumps,(old,fresh,raw,note))))
        with db:db.executemany('INSERT OR IGNORE INTO review VALUES(?,?,?,?,?,?,?,?)',entries)
        if i%20==0:print(i,flush=True)
    sql="""select f.path,s.line,s.col,s.word,c.kind,c.result,v.assessment,r.targets expected,k.targets actual,
       k.details,v.c17,v.c23,v.no_sdk,v.notes from review v cross join sites s on s.id=v.site
       cross join files f on f.id=s.file cross join comparisons c on c.engine=v.engine and c.oracle='reference1' and c.site=v.site
       cross join results r on r.pass=c.oracle and r.site=v.site cross join results k on k.pass=v.engine and k.site=v.site
       where v.engine=? and v.revision=? order by f.path,s.line,s.col"""
    counts=Counter()
    with (HOME/(args.engine+'-review.csv')).open('w',encoding='utf-8-sig',newline='') as fp:
        w=csv.writer(fp)
        cur=db.execute(sql,(args.engine,digest))
        w.writerow([x[0] for x in cur.description])
        for row in cur:
            counts[row[6]]+=1
            w.writerow(row)
    save(HOME/(args.engine+'-review.json'),dict(engine=args.engine,snapshot=MAN['digest'],revision=digest,counts=counts))
    print(counts)
if __name__=='__main__':main()
