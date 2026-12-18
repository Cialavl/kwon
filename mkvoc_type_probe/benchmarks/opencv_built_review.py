"""Join per-site audits without changing the benchmark input, baseline, or strict scoring rules."""
import argparse,csv,json
from collections import Counter
from opencv_built import HOME

def review(label):
    def path(name):
        return HOME/(label+'-'+name)
    def read(name):
        with path(name+'.csv').open(encoding='utf-8-sig',newline='') as f:
            return list(csv.DictReader(f))
    def key(r):
        return tuple(r[k] for k in ('path','line','col','word'))
    stats=json.loads(path('summary.json').read_bytes())['configured']['ref']
    issues=[r for r in read('issues') if r['evidence']=='ref']
    checked={key(r):r for r in read('verified')}
    contexts={key(r):r for r in read('contexts')}
    groups=Counter()
    old=Counter()
    files=set()
    if not len(issues)==len({key(r) for r in issues})==stats['total']-stats['matched']:
        raise ValueError('Incomplete issue list')
    fields=['path','line','col','word','role','context','reference','actual','status','empty','extra',
            'audit','usr','export','export_tu','export_dst','consumer','consumer_tu','consumer_dst','review']
    with path('review.csv').open('w',encoding='utf-8-sig',newline='') as out:
        writer=csv.DictWriter(out,fieldnames=fields,extrasaction='ignore')
        writer.writeheader()
        for row in issues:
            state=row['status']
            result=state
            if state=='different':
                detail=checked.pop(key(row))
                for field in ('reference','actual','extra'):
                    if row[field]!=detail[field]:raise ValueError('Different identity run')
                row.update(detail)
                result=detail['audit']
                if result.startswith('same_'):continue
                if result=='unverified':
                    info=contexts.pop(key(row))
                    if any(row[k]!=info[k] for k in ('reference','actual')):
                        raise ValueError('Different context run')
                    row.update(info)
                    result={('reference','actual'):'two_configurations',
                            ('reference','no_command'):'export_only',
                            ('reference','reference'):'both_disagree',
                            ('no_command','no_command'):'no_including_command'
                            }.get((row['export'],row['consumer']),'unverified')
            if state=='conditional' and json.loads(row['actual'])==json.loads(row['reference'])[:1]:
                result='conditional_exact'
            groups[result]+=1
            files.add(row['path'])
            if row['empty'] in {'same_file','same_usr','exact'}:old[result]+=1
            row['review']=result
            writer.writerow(row)
    if checked or contexts:raise ValueError('Surplus audit rows')
    remaining=sum(groups.values())
    report=dict(total=stats['total'],matched=stats['total']-remaining,
                remaining=remaining,files=len(files),breakdown=groups,was_matched=old)
    path('review.json').write_text(json.dumps(report,indent=2),encoding='utf8')
    print(report)

if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('--label',default='kwon1')
    review(cli.parse_args().label)
