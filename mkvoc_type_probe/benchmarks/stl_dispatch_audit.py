"""Reconcile the frozen round 40 cohort, without modifying earlier scores."""
from collections import Counter, defaultdict
from contextlib import closing
import csv
import json
from hashlib import sha256
import re
import sqlite3
import sys

from stl_coverage import HISTORY, SUITE, read, run
from stl_dispatch import PROBE, REPORT, SCHEMA, SITES, SUITES, fixtures, frozen, neighbours
from stl_host_audit import audit as check_host, normal, targets
from stl_physical import ROOT, inputs


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def verified_cases():
    source_cases=list(fixtures())
    result={}
    for label in (*SUITES, 'dispatch','absent'):
        entries=json.loads((PROBE/('stl_'+label+'_cases.json')).read_bytes())
        if label in ('dispatch','absent') and entries!=[r for r in source_cases if bool(r['expected'])==(label=='dispatch')]:
            raise ValueError('Source assertions changed: '+label)
        for row in entries:
            k=tuple(row['source'])
            if k in result:raise ValueError('Duplicated assertion '+str(k))
            result[k]=row
    return result


def historical_evidence(db,rid,directory,positions):
    """Account for historical disagreements separately from new site coverage."""
    physical=dict(read(directory/'physical.csv'))
    group=Counter()
    with (directory/'baseline-evidence.csv').open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.writer(f)
        writer.writerow(['file','line','column','word','historical_issue','evidence','previous','current','note'])
        for file,line,col,word,reason,state,locked,actual in db.execute(
                '''SELECT file,line,col,word,reason,state,locked,actual FROM problems
                   WHERE run_id=? ORDER BY file,line,col''',(rid,)):
            site=(file,line,col,word)
            prior=physical.get(site,{})
            if site in positions:
                method='host_and_fixture'
                note=positions[site]['evidence']
            elif prior.get('status')=='confirmed_by_review' and actual==prior['actual']:
                method='source_review'
                note=prior['evidence']
            elif state in ('pass','equivalent'):
                method='current_reference'
                note='Agrees with the current comparison but differs from an older baseline.'
            else:
                raise ValueError(('No independent comparison',site))
            if not actual:raise ValueError(('Historical miss',site))
            writer.writerow([*site,reason,method,locked,actual,note])
            group[method]+=1
    return group


def audit(db,name):
    host=check_host(db,name)
    files=inputs()
    directory=REPORT/name
    no_target=json.loads((directory/'no-target/evidence.json').read_bytes())
    if (no_target['run']!=name or no_target['headers']!=digest(ROOT/'manifest.json')
            or no_target['fixtures']!=digest(PROBE/'stl_absent_cases.json')):
        raise ValueError('Mismatched negative evidence')
    absent={tuple(r['source']) for r in no_target['checks']}
    cases=verified_cases()
    if absent!={site for site,r in cases.items() if not r['expected']}:
        raise ValueError('Missing MSVC assertion')
    old=frozen()
    extended=set(neighbours())
    storage=set()
    if 'baseline' in host['verified']:
        from stl_baseline import FIXTURE, fixtures as baseline_fixtures
        rows=list(baseline_fixtures())
        if rows!=json.loads(FIXTURE.read_bytes()):raise ValueError('Stale baseline evidence')
        for entry in rows:
            site=tuple(entry['source'])
            if site[3]=='isInt':
                storage.add(site)
                extended.add(site)
            if site in cases and cases[site]['expected']!=entry['expected']:
                raise ValueError(('Independent fixtures disagree',site))
            cases.setdefault(site,entry)
        if len(storage)!=5:raise ValueError('Missing storage constraints')
    focus=set(old)|extended
    if not focus<=cases.keys() or old.keys()&extended:
        raise ValueError('Missing or duplicated review')
    rid,info,sdk=run(db,SUITE,name)
    previous,_,prior_sdk=run(db,SUITE,'round40')
    if sdk!=prior_sdk:raise ValueError('Changed toolchain')
    if any(db.execute('SELECT count(*) FROM results WHERE run=?',(i,)).fetchone()!=(297223,) for i in (rid,previous)):
        raise ValueError('Incomplete corpus')
    def position(site):
        f,l,c,w=site
        return normal(str(files[f])),l,c,w
    full_sites={position(site):site for site in focus}
    changes={}
    previously_passed=Counter()
    # Each changed point must be covered by the independently checked cases,
    # including any newly enlarged candidate set outside the original cohort.
    for file,line,col,word,a,b,state in db.execute('''SELECT s.file,s.line,s.col,s.word,a.value,b.value,old.state
             FROM results old JOIN results n ON n.sample=old.sample JOIN samples s ON s.id=old.sample
             JOIN answers a ON a.id=old.actual JOIN answers b ON b.id=n.actual
             WHERE old.run=? AND n.run=? AND old.actual!=n.actual''',(previous,rid)):
        site=full_sites.get((file,line,col,word))
        if not site:raise ValueError(('Unreviewed change',file,line,col,word))
        before=set(a.split(' | ')) if a else set()
        after=set(b.split(' | ')) if b else set()
        if not after:raise ValueError(('New miss',site))
        if state in ('pass','equivalent'):
            if before-after:
                # The primary NumericType<T> has isInt=false and fails the
                # written static_assert. Accept its removal only for this
                # exact failed predicate and a checked, complete replacement.
                rejected=targets([(files['safeint_internal.h'],54,98)])
                valid=targets((files[f],l,c) for f,l,c in cases[site]['expected'])
                if (site not in storage or a!=rejected or b!=valid or
                        'isInt = false' not in files['safeint_internal.h'].read_text(encoding='utf-8-sig').splitlines()[53]):
                    raise ValueError(('Previous confirmed answer lost',site,before-after))
                previously_passed['false_primary_replaced']+=1
            else:
                previously_passed['additional_targets']+=1
        changes[site]='gained' if not before else 'expanded' if before<after else 'narrowed' if after<before else 'replaced'
    if db.execute('''SELECT count(*) FROM results a JOIN results b ON a.sample=b.sample
            WHERE a.run=? AND b.run=?''',(previous,rid)).fetchone()!=(297223,):
        raise ValueError('Different test identities')
    original=json.loads((directory/'physical.json').read_bytes())
    remaining=dict(read(directory/'open.csv'))
    outside=[p for p in remaining if p not in full_sites]
    if len(remaining)!=original['unresolved'] or outside:
        raise ValueError(('Unreviewed positions',len(outside),outside[:4]))
    counts=defaultdict(Counter)
    details=[]
    for site in sorted(focus):
        row=cases[site]
        reason=old.get(site,'neighbour')
        kind='storage' if site in storage else row.get('kind','previous_fixture')
        counts[reason][kind]+=1
        expected=targets((files[f],l,c) for f,l,c in row['expected'])
        if (not expected)!=(site in absent):raise ValueError(site)
        details.append([*site,reason,kind,changes.get(site,'unchanged'),len(row['expected']),expected,row['evidence']])
    with (directory/'dispatch.csv').open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.writer(f)
        writer.writerow(['file','line','column','word','cohort','kind','change','candidate_count','checked_targets','evidence'])
        writer.writerows(details)
    # The original benchmark and this additive review are separate metrics.
    # Never treat an erased token or an unbound custom receiver as a jump.
    positive_review=sum(bool(cases[full_sites[s]]['expected']) for s in remaining)
    if positive_review+len(absent)!=len(remaining):
        raise ValueError('Negative controls must stay outside the positive count')
    status_totals=Counter(row[5] for row in details if row[4]!='neighbour')
    disagreements=historical_evidence(db,rid,directory,{position(site):row for site,row in cases.items() if row['expected']})
    result=dict(run=name,historical_disagreements=disagreements,backend=info['backend'],full=original['total'],cohort=len(old),
                old_cohort_positive=len(old)-len(absent),neighbours=len(extended),
                breakdown=counts,changed=Counter(changes.values()),
                previous_pass_additions=previously_passed['additional_targets'],
                previous_pass_losses=previously_passed['false_primary_replaced'],
                rejected_primary_replacements=previously_passed['false_primary_replaced'],
                positive_review_beyond_prior=positive_review,old_cohort_by_evidence=status_totals,
                controls=len(absent),host_positive=host['unique'],host_negative=host['negative_controls'],
                prior_metric=dict(verified=original['verified'],eligible=original['eligible'],open=len(remaining)),
                open_outside_review=len(outside),unmatched_assertions=0,
                digests={p.name:digest(p) for p in (SCHEMA,SITES,directory/'baseline-evidence.csv',directory/'dispatch.csv',directory/'no-target/evidence.json',
                        HISTORY/(name+'-host.json'),directory/'open.csv')})
    (directory/'dispatch.json').write_text(json.dumps(result,indent=2),encoding='utf8')
    print(json.dumps({k:v for k,v in result.items() if k!='digests'},indent=2))


if __name__=='__main__':
    if not re.fullmatch(r'[A-Za-z0-9][\w.-]{0,79}',sys.argv[1]):raise ValueError('Invalid run name')
    with closing(sqlite3.connect((HISTORY/'verified.sqlite3').as_uri()+'?mode=ro',uri=True)) as db:
        audit(db,sys.argv[1])
