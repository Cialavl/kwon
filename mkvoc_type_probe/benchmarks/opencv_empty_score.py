"""Compare sealed source-only results with both direct and historical evidence."""
from opencv_empty import HOME,connect,Path,json,save
import argparse,csv,collections,time

def history(db):
    # Read only after resolution. The provider has no database or reference input.
    if db.execute("select count(*) from sqlite_master where name='historical'").fetchone()[0]:return
    previous=HOME.parent/'full'/'symbols.sqlite3'
    if not previous.is_file():
        # The isolated reference remains usable on a machine with no prior run.
        db.execute("CREATE TEMP TABLE IF NOT EXISTS historical(site INTEGER PRIMARY KEY,evidence TEXT,targets TEXT,old TEXT,kind TEXT)")
        return
    db.execute('ATTACH DATABASE ? AS prior',(previous.as_uri()+'?mode=ro',))
    with db:
        db.execute("""CREATE TABLE historical(site INTEGER PRIMARY KEY,evidence TEXT,targets TEXT,old TEXT,kind TEXT)""")
        db.execute("""INSERT INTO historical
            SELECT s.id,c.evidence,r.targets,c.result,c.kind
            FROM prior.comparisons c CROSS JOIN prior.sites q ON q.id=c.site
            CROSS JOIN prior.files p ON p.id=q.file CROSS JOIN files f ON f.path=p.path AND f.sha=p.sha
            CROSS JOIN prior.results r ON r.pass=c.oracle AND r.site=c.site
            CROSS JOIN files dst ON dst.path=json_extract(r.targets,'$[0][0]')
            CROSS JOIN prior.files original ON original.path=dst.path AND original.sha=dst.sha
            CROSS JOIN sites s ON s.file=f.id AND s.off=q.off AND s.word=q.word
            WHERE c.engine='kwon089' AND c.oracle='reference1' AND c.evidence IN ('ref','partial','error_line')
              AND c.scope IN ('local','cross')""")
    db.execute('DETACH DATABASE prior')

def result(expected,state,actual,extra):
    if not expected:return state
    if not actual:return 'missing'
    if state=='self':return 'self'
    if actual==expected and state=='single':
        return 'conditional' if extra and '"condition"' in extra else 'exact'
    dest=json.loads(expected)
    hits=json.loads(actual)
    if len(hits)>1:return 'candidate' if any(x in dest for x in hits) else 'different'
    if hits[0] not in dest:return 'different'
    return 'conditional' if extra and '"condition"' in extra else 'same_usr' if dest.index(hits[0]) else 'exact'

def score(db,label,previous=None):
    totals=db.execute('select count(*),sum(n),sum(lines) from files').fetchone()
    done=db.execute('select count(*),sum(n) from runs where pass=?',(label,)).fetchone()
    if totals[:2]!=done:raise ValueError(('Incomplete',totals,done))
    history(db)
    db.execute("""CREATE TABLE IF NOT EXISTS checks(engine TEXT,site INTEGER,direct TEXT,historical TEXT,PRIMARY KEY(engine,site)) WITHOUT ROWID""")
    if not db.execute("select 1 from checks where engine=? limit 1",(label,)).fetchone():
        sql="""SELECT k.site,k.state,k.targets,k.info,r.targets,h.targets FROM results k CROSS JOIN results r
              ON r.pass='isolated1' AND r.site=k.site LEFT JOIN historical h ON h.site=k.site WHERE k.pass=?"""
        def rows():
            for sid,state,hits,meta,target,his in db.execute(sql,(label,)):
                yield label,sid,result(target,state,hits,meta),result(his,state,hits,meta) if his else None
        with db:
            db.executemany("insert into checks values(?,?,?,?)",rows())
            if db.execute('select count(*) from checks where engine=?',(label,)).fetchone()[0]!=totals[1]:
                raise ValueError('Incomplete comparison')
    report={'pass':label,'files':done[0],'sites':done[1],'lines':totals[2],
            'snapshot':db.execute('select digest from snapshot').fetchone()[0]}
    for name,table,field,join in [('direct','results','direct',"r.pass='isolated1' AND r.site=c.site"),
                                 ('historical','historical','historical','r.site=c.site')]:
        ev='r.state' if name=='direct' else 'r.evidence'
        grouped=collections.defaultdict(dict)
        for status,res,n in db.execute(f"""select {ev},c.{field},count(*) from checks c cross join {table} r on {join}
                where c.engine=? group by 1,2""",(label,)):
            grouped[status][res]=n
        report[name]=grouped
    report['previous_misses']=dict(db.execute("""select c.historical,count(*) from historical h cross join checks c
         on c.engine=? and c.site=h.site where h.evidence='ref' and h.old='missing' group by 1""",(label,)))
    if previous:
        report['delta']={}
        for field,where in [('direct',"r.state in ('ref','partial')"),('historical',"h.evidence='ref'")]:
            report['delta'][field]=list(db.execute(f"""select a.{field},b.{field},count(*) from checks a
                cross join checks b on b.site=a.site and b.engine=? cross join results r on r.site=a.site and r.pass='isolated1'
                left join historical h on h.site=a.site where a.engine=? and {where} and a.{field}!=b.{field} group by 1,2""",
                (label,previous)))
    save(HOME/(label+'-summary.json'),report)
    print(json.dumps(report),flush=True)
    with (HOME/(label+'-issues.csv')).open('w',encoding='utf-8-sig',newline='') as out:
        w=csv.writer(out)
        cur=db.execute("""SELECT f.path,s.line,s.col,s.word,s.role,r.state evidence,c.direct,r.targets reference,
                 h.evidence prior,h.old,h.kind,c.historical,h.targets original,k.targets actual,k.info
              FROM checks c CROSS JOIN sites s ON s.id=c.site CROSS JOIN files f ON f.id=s.file
              CROSS JOIN results r ON r.pass='isolated1' and r.site=c.site
              CROSS JOIN results k ON k.pass=c.engine and k.site=c.site
              LEFT JOIN historical h ON h.site=c.site
              WHERE c.engine=? AND ((r.state IN ('ref','partial','error_line') AND c.direct NOT IN ('exact','same_usr'))
               OR (h.evidence='ref' AND c.historical NOT IN ('exact','same_usr')))""",(label,))
        w.writerow([c[0] for c in cur.description])
        w.writerows(cur)
if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('label')
    cli.add_argument('--previous')
    a=cli.parse_args()
    score(connect(),a.label,a.previous)
