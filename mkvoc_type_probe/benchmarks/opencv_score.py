"""Incremental comparison. States without a trusted destination never count as hits."""
import argparse,csv
from collections import Counter,defaultdict
from opencv_sites import connect,HOME,MAN,json,Path,time
from opencv_inputs import save

def schema(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS comparisons(
        engine TEXT, oracle TEXT, site INTEGER REFERENCES sites(id),
        evidence TEXT, result TEXT, kind TEXT, scope TEXT,
        PRIMARY KEY(engine,oracle,site)) WITHOUT ROWID;
    CREATE TABLE IF NOT EXISTS compared(engine TEXT,oracle TEXT,file INT REFERENCES files(id),n INTEGER,
        PRIMARY KEY(engine,oracle,file)) WITHOUT ROWID;
    """)
def classify(row):
    sid,path,line,col,word,role,ev,expected,meta,actual,hits,detail=row
    e=json.loads(expected or '[]')
    h=json.loads(hits or '[]')
    notes=json.loads(detail or '{}')
    k,signature=json.loads(meta or '[null,null]')
    kind=role if role=='include' else {2:'record',3:'record',4:'record',5:'enum',6:'field',7:'enumerator',8:'function',9:'variable',
          10:'parameter',20:'type',21:'method',22:'namespace',24:'constructor',25:'destructor',26:'conversion',
          27:'template_parameter',28:'template_parameter',29:'template_parameter',30:'function_template',
          31:'class_template',32:'specialization',33:'namespace_alias',36:'type',501:'macro'}.get(k,role)
    scope='none'
    if e:
        scope='local' if path==e[0][0] else 'external' if Path(e[0][0]).is_absolute() else 'cross'
    if actual=='error':return sid,ev,'backend_error',kind,scope
    if not e:
        return sid,ev,actual,kind,scope
    if not h:status='missing'
    elif actual=='self':status='self'
    elif len(h)>1:status='candidate' if any(d in e for d in h) else 'different'
    elif h[0]==e[0]:status='exact'
    elif h[0] in e:status='same_usr'
    else:status='different'
    if notes.get('condition') and status in ('exact','same_usr'):status='conditional'
    return sid,ev,status,kind,scope

def compare(db,engine,oracle):
    pair=(engine,oracle)
    meta=db.execute('select name,snapshot from passes where name in (?,?)',pair).fetchall()
    if len(meta)!=2 or any(r[1]!=MAN['digest'] for r in meta):raise ValueError('Missing or mismatched inputs')
    files=db.execute("""SELECT k.file,k.count FROM runs k JOIN runs r ON r.pass=? AND k.file=r.file AND r.count=k.count
        WHERE k.pass=? AND NOT EXISTS(SELECT 1 FROM compared c WHERE c.engine=k.pass AND c.oracle=r.pass AND c.file=k.file)
        ORDER BY k.file""",(oracle,engine)).fetchall()
    for file,n in files:
        rows=db.execute("""SELECT s.id,f.path,line,col,word,role,r.state,r.targets,r.details,k.state,k.targets,k.details
         FROM files f CROSS JOIN sites s ON s.file=f.id CROSS JOIN results r ON r.site=s.id AND r.pass=?
         CROSS JOIN results k ON k.site=s.id AND k.pass=? WHERE f.id=?""",(oracle,engine,file))
        output=[(*pair,*classify(row)) for row in rows]
        if len(output)!=n:raise ValueError((file,n,len(output)))
        with db:
            db.executemany('INSERT INTO comparisons VALUES(?,?,?,?,?,?,?)',output)
            db.execute('INSERT INTO compared VALUES(?,?,?,?)',(*pair,file,n))
    return len(files)

def summary(db,engine,oracle):
    pair=(engine,oracle)
    q=lambda sql:db.execute(sql,pair).fetchall()
    progress={name:dict(files=n,sites=sites) for name,n,sites in db.execute('select pass,count(*),sum(count) from runs group by pass')}
    scope={s:dict(files=n,lines=l,sites=k) for s,n,l,k in db.execute('select scope,count(*),sum(lines),sum(n) from files group by scope')}
    total=q("select count(*),coalesce(sum(n),0) from compared where engine=? and oracle=?")[0]
    result=defaultdict(dict)
    for ev,status,count in q("SELECT evidence,result,count(*) FROM comparisons WHERE engine=? AND oracle=? GROUP BY evidence,result"):
        result[ev][status]=count
    verified=result.get('ref',{})
    stats=dict(snapshot=MAN['digest'],engine=engine,oracle=oracle,scope=scope,progress=progress,
          files=total[0],sites=total[1],states=result,clean_sites=sum(verified.values()),
          aligned=verified.get('exact',0)+verified.get('same_usr',0))
    save(HOME/(engine+'-summary.json'),stats)
    return stats

def export(db,engine,oracle):
    where=' WHERE engine=? AND oracle=? '
    selects={
      'breakdown':"SELECT evidence,scope,kind,result,count(*) AS n FROM comparisons "+where+"GROUP BY evidence,scope,kind,result ORDER BY n DESC",
      'issues':"""SELECT f.path,s.line,s.col,s.word,c.kind,c.scope,c.evidence,c.result,r.targets AS expected,
         r.details AS llvm_kind_signature,k.targets AS actual,k.details AS notes
         FROM comparisons c JOIN sites s ON c.site=s.id JOIN files f ON f.id=s.file
         JOIN results r ON r.site=c.site AND r.pass=c.oracle JOIN results k ON k.site=c.site AND k.pass=c.engine
         WHERE c.engine=? AND c.oracle=? AND c.evidence IN ('ref','partial','error_line') AND c.result NOT IN ('exact','same_usr')""",
      'exceptions':"""SELECT f.path,r.pass,r.count,r.seconds,r.notes FROM runs r JOIN files f ON f.id=r.file
         WHERE r.pass IN (?,?) AND json_extract(r.notes,'$.errors')>0""",
      'remaining':"""SELECT f.path,f.n,k.count AS backend,r.count AS reference FROM files f
         LEFT JOIN runs k ON k.file=f.id AND k.pass=? LEFT JOIN runs r ON r.file=f.id AND r.pass=?
         WHERE f.scope='cpp' AND (k.file IS NULL OR r.file IS NULL) ORDER BY f.id"""
    }
    for name,sql in selects.items():
        with (HOME/(engine+'-'+name+'.csv')).open('w',encoding='utf-8-sig',newline='') as f:
            w=csv.writer(f)
            cur=db.execute(sql,(engine,oracle))
            w.writerow([c[0] for c in cur.description])
            w.writerows(cur)

if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('engine')
    cli.add_argument('--oracle',default='reference1')
    cli.add_argument('--export',action='store_true')
    cli.add_argument('--follow',type=int)
    a=cli.parse_args()
    db=connect()
    schema(db)
    last=0
    while True:
        compare(db,a.engine,a.oracle)
        if not a.follow or time.time()-last>=90:
            stats=summary(db,a.engine,a.oracle)
            print(stats,flush=True)
            if stats['files']==stats['scope']['cpp']['files']:break
            last=time.time()
        if not a.follow:break
        time.sleep(a.follow)
    if a.export:export(db,a.engine,a.oracle)
