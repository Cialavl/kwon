"""Post-pass adjudication only. Keep raw results and all divergent positions."""
from opencv_empty import BASE,HOME,Path,connect,load,save,json
from opencv_empty_oracle import directories
from cpp_clang_api import runtime
from cpp_source_navigation import Workspace
from collections import Counter,defaultdict
import argparse,csv,os,ctypes

def read_ids(files,coords):
    # Re-open each destination independently. Never equate two functions
    # by spelling, and never treat invalid/recovery declarations as proof.
    _,ci,index=runtime()
    invalid=ci.conf.lib.clang_isInvalidDeclaration
    invalid.argtypes=[ci.Cursor]
    invalid.restype=ctypes.c_uint
    records={}
    ws=Workspace(BASE)
    try:
        for name,points in coords.items():
            path=BASE/name
            source=load(name,files[name])
            rows=source.split('\n')
            flags=['-x','c++','-std=c++17','--target=x86_64-pc-windows-msvc','-fms-extensions',
                   '-fms-compatibility-version=19.52','-w','-ferror-limit=0','-nostdinc','-nostdinc++',
                   '-nobuiltininc','-ivfsoverlay',str(ws.overlay)]
            if name.startswith('modules/') and 'add_definitions(-D__OPENCV_BUILD=1)' in (BASE/'modules/CMakeLists.txt').read_text('utf8'):
                flags+=['-D__OPENCV_BUILD=1']
            flags.extend('-I'+str(p) for p in directories())
            tu=index.parse(str(path),args=flags,unsaved_files=[(str(path),source)],options=513)
            for l,c,word in points:
                if not 1<=l<=len(rows):continue
                row=rows[l-1].encode('utf-16-le')
                if not row[2*c-2:].decode('utf-16-le',errors='replace').startswith(word):continue
                col=len(row[:2*c-2].decode('utf-16-le',errors='replace').encode('utf-8'))+1
                pos=ci.SourceLocation.from_position(tu,tu.get_file(str(path)),l,col)
                cur=ci.Cursor.from_location(tu,pos)
                if not cur or cur._kind_id not in (2,3,4,5,6,8,9,20,21,22,24,25,26,30,31,32,36):continue
                if invalid(cur) or cur.spelling!=word or cur.location!=pos:continue
                usr=cur.get_usr()
                if usr:records[name,l,c,word]=usr
    finally:ws.close()
    return records

def compare(label):
    db=connect()
    files=dict(db.execute('select path,sha from files'))
    counts=defaultdict(Counter)
    rows=[]
    points=defaultdict(set)
    total=db.execute('select sum(n) from files').fetchone()[0]
    if db.execute('select count(*) from checks where engine=?',(label,)).fetchone()[0]!=total:
        raise RuntimeError('Comparison is incomplete')
    for mode,sql in [
        ('direct',"""SELECT c.site,c.direct,r.state,r.targets,k.targets,s.word,f.path,s.line,s.col,'',k.info
             FROM checks c CROSS JOIN results r ON r.site=c.site and r.pass='isolated1'
             CROSS JOIN results k ON k.site=c.site and k.pass=c.engine CROSS JOIN sites s ON s.id=c.site
             CROSS JOIN files f ON s.file=f.id WHERE c.engine=? and r.state in ('ref','partial','error_line','recovery')"""),
        ('historical',"""SELECT c.site,c.historical,r.evidence,r.targets,k.targets,s.word,f.path,s.line,s.col,r.old,k.info
             FROM historical r CROSS JOIN checks c ON r.site=c.site CROSS JOIN results k ON k.site=c.site and k.pass=c.engine
             CROSS JOIN sites s ON s.id=c.site CROSS JOIN files f ON s.file=f.id WHERE c.engine=? and r.evidence='ref'""")]:
        if mode=='historical' and not db.execute("SELECT 1 FROM sqlite_master WHERE name='historical'").fetchone():
            continue
        for sid,status,level,expected,actual,word,path,line,col,old,extra in db.execute(sql,(label,)):
            target=json.loads(expected)
            dst='local' if Path(target[0][0])==Path(path) else 'cross'
            group=[mode+'_'+level,mode+'_'+level+'_'+dst]
            if old:group.append('old_'+old)
            if status not in ('different','candidate'):
                for key in group:counts[key][status]+=1
                continue
            hits=json.loads(actual)
            if len(hits)==1:
                h=hits[0]
                if any(h[1:]==e[1:] and os.path.samefile(BASE/h[0],BASE/e[0]) for e in target):
                    status='same_file'
                else:
                    for name,l,c in [*target,h]:
                        if name in files:points[name].add((l,c,word))
            rows.append((group,sid,status,word,path,line,col,target,hits,extra))
    ids=read_ids(files,points)
    with (HOME/(label+'-audit.csv')).open('w',encoding='utf-8-sig',newline='') as output:
        w=csv.writer(output)
        w.writerow(['group','site','source','line','column','word','expected','actual','status','referenceUSR','actualUSR','meta'])
        for group,sid,status,word,path,line,col,target,hits,extra in rows:
            expected=[ids.get((*e,word)) for e in target]
            actual=ids.get((*hits[0],word))
            if status=='different' and actual and actual in expected:
                status='same_symbol'
            if extra and '"condition"' in extra and status in ('same_symbol','same_file'):
                status='conditional_'+status
            for key in group:counts[key][status]+=1
            w.writerow([group[0],sid,path,line,col,word,json.dumps(target),json.dumps(hits),
                        status,json.dumps(expected),actual,extra])
    save(HOME/(label+'-audit.json'),counts)
    print(json.dumps(counts))

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('pass_name')
    compare(parser.parse_args().pass_name)
