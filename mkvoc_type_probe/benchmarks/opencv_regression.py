"""Compare two Kwon runs on one fixed OpenCV checkout. Never promotes a baseline."""
import argparse,csv
from collections import defaultdict
from opencv_sites import connect,HOME,MAN
from opencv_inputs import save
from opencv_score import compare,schema

GOOD={'exact','same_usr'}
def regression(db,before,after,oracle='reference1'):
    schema(db)
    for label in (before,after):
        compare(db,label,oracle)
    prior,current,shared=[db.execute(sql,args).fetchone() for sql,args in [
        ('SELECT count(*),sum(n) FROM compared WHERE engine=? AND oracle=?',(before,oracle)),
        ('SELECT count(*),sum(n) FROM compared WHERE engine=? AND oracle=?',(after,oracle)),
        ("""SELECT count(*),sum(a.n) FROM compared a JOIN compared b ON b.file=a.file AND b.oracle=a.oracle AND a.n=b.n
          WHERE a.engine=? AND b.engine=? AND a.oracle=?""",(before,after,oracle))]]
    out=HOME/(before+'-to-'+after)
    stats=defaultdict(lambda:dict(sites=0,previous=0,present=0,lost=0,gained=0,conditional=0))
    changed=0
    with out.with_suffix('.csv').open('w',encoding='utf-8-sig',newline='') as fp:
        w=csv.writer(fp)
        w.writerow(('file','line','col','word','evidence','previous','present','change','expected','before','after','notes'))
        sql="""SELECT a.site,a.evidence,a.result,b.result
            FROM comparisons b CROSS JOIN comparisons a ON a.site=b.site AND a.oracle=b.oracle AND a.engine=?
            WHERE b.engine=? AND b.oracle=? AND b.evidence=a.evidence"""
        for sid,ev,prev,now in db.execute(sql,(before,after,oracle)):
            group=stats[ev]
            group['sites']+=1
            group['previous']+=prev in GOOD
            group['present']+=now in GOOD
            group['conditional']+=now=='conditional'
            if prev==now:continue
            change='changed'
            if prev in GOOD and now not in GOOD:change='lost'
            if prev not in GOOD and now in GOOD:change='gained'
            if change!='changed':group[change]+=1
            if ev not in ('ref','partial','error_line'):continue
            row=db.execute("""SELECT f.path,s.line,s.col,s.word,r.targets,a.targets,b.targets,b.details
                FROM sites s JOIN files f ON f.id=s.file JOIN results r ON r.pass=? AND r.site=s.id
                JOIN results a ON a.pass=? AND a.site=s.id JOIN results b ON b.pass=? AND b.site=s.id
                WHERE s.id=?""",(oracle,before,after,sid)).fetchone()
            w.writerow([*row[:4],ev,prev,now,change,*row[4:]])
            changed+=1
    if sum(t['sites'] for t in stats.values())!=(shared[1] or 0):
        raise ValueError('Inconsistent shared-site count. Retry after writers have completed.')
    report=dict(snapshot=MAN['digest'],before=before,after=after,oracle=oracle,
        previous_files_sites=prior,current_files_sites=current,shared_files_sites=shared,
        full_comparison=prior==current==shared==db.execute("SELECT count(*),sum(n) FROM files WHERE scope='cpp'").fetchone(),
        changed_reference_states=changed,states=stats)
    save(out.with_suffix('.json'),report)
    return report

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('before')
    p.add_argument('after')
    args=p.parse_args()
    db=connect()
    report=regression(db,args.before,args.after)
    print(report)
