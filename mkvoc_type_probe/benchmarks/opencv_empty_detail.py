"""Keep historical mismatches, conditional evidence and regressions separate."""
from opencv_empty import HOME,connect,Path,json,save
from collections import Counter,defaultdict
import csv,argparse

def audit(label):
    with (HOME/(label+'-audit.csv')).open(encoding='utf-8-sig',newline='') as src:
        return {int(r['site']):r['status'] for r in csv.DictReader(src) if r['group']=='historical_ref'}

def detail(label,previous):
    db=connect()
    reviewed=audit(label)
    before=audit(previous)
    previous_status={sid:before.get(sid,status) for sid,status in db.execute(
        "select c.site,c.historical from historical h cross join checks c on c.site=h.site and c.engine=? where h.evidence='ref'",(previous,))}
    groups=defaultdict(Counter)
    unresolved=Counter()
    query="""SELECT c.site,s.word,f.path,s.line,s.col,r.state,h.old,h.kind,h.targets,k.targets,c.historical,k.info
      FROM historical h CROSS JOIN checks c ON c.site=h.site AND c.engine=? CROSS JOIN sites s ON s.id=c.site
      CROSS JOIN files f ON f.id=s.file CROSS JOIN results k ON k.pass=c.engine AND k.site=c.site
      CROSS JOIN results r ON r.pass='isolated1' AND r.site=c.site WHERE h.evidence='ref'"""
    accepted={'exact','same_usr','same_symbol','same_file'}
    total=0
    with (HOME/(label+'-historical.csv')).open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.writer(f)
        writer.writerow(('site','word','source','line','column','empty_reference','old_status','kind','expect','got',
                         'last_run','reviewed','regression','evidence'))
        for sid,word,path,line,col,level,old,kind,expected,actual,status,meta in db.execute(query,(label,)):
            status=reviewed.get(sid,status)
            prior=previous_status[sid]
            labels=['all',level]
            labels.append('local' if Path(path)==Path(json.loads(expected)[0][0]) else 'cross')
            if old=='missing':labels.append('old_miss')
            regressed=prior in accepted and status not in accepted
            if regressed:labels.append('regressed')
            if prior not in accepted and status in accepted:labels.append('newly_confirmed')
            if status in ('missing','different'):
                unresolved[level,status,kind,word]+=1
            for key in labels:groups[key][status]+=1
            writer.writerow((sid,word,path,line,col,level,old,kind,expected,actual,prior,status,regressed,meta))
            total+=1
    if total!=len(previous_status):raise ValueError('Different comparison populations')
    with (HOME/(label+'-remaining.csv')).open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.writer(f)
        writer.writerow(('reference','outcome','kind','word','count'))
        for key,n in unresolved.most_common():writer.writerow((*key,n))
    save(HOME/(label+'-historical.json'),groups)
    print(json.dumps(groups))

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('label')
    p.add_argument('previous')
    a=p.parse_args()
    detail(a.label,a.previous)
