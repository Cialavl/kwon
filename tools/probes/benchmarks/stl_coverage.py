"""Account for every physical F12 site. Read-only audit, separate from the editor."""
from collections import Counter
from contextlib import closing
import argparse
import csv
import json
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from run_version import same_program

BASE = Path(__file__).resolve().parents[2]/'build'/'mkvoc_type_probe'
HISTORY = BASE/'f12-history'
SUITE = 'msvc-stl-cxx23'


def read(path):
    with path.open(encoding='utf-8-sig',newline='') as stream:
        for row in csv.DictReader(stream):
            site = row['file'].replace('\\','/').casefold(),int(row['line']),int(row['column']),row['word']
            yield site,row


def run(db,suite,name):
    info = db.execute('''SELECT r.id, r.info, s.context FROM runs r JOIN suites s ON s.name=r.suite
                         WHERE suite=? AND r.name=? AND r.complete=1''',(suite,name)).fetchone()
    if not info:
        raise ValueError('Missing complete run: '+name)
    return info[0],json.loads(info[1]),info[2]


def audit(db,name,checks):
    number,info,sdk = run(db,SUITE,name)
    folder = BASE/'stdlib-f12'/'native'/name
    report = HISTORY/'reports'/SUITE/name
    stats = json.loads((folder/'expressions.json').read_bytes())['overall']
    if stats['total']!=297223 or info['supplement']!=20645:
        raise ValueError('Not the complete C++23 corpus')
    # The historical conservative metric requires agreement with both the
    # earlier target and subsequent instantiations. New evidence can explain
    # an older conflict, but it does not rewrite the older measurement.
    disputed = {site for site,row in read(folder/'rechecked.csv')
                if row['group']=='rechecked' and row['old_relation']!='exact'}
    contexts = {site:r['status'] for site,r in read(folder/'contexts.csv')}
    manual = {}
    for spec in checks:
        suite,other = spec.split('/',1)
        test,meta,context = run(db,suite,other)
        if not meta.get('fixtures') or context!=sdk or meta['backend']!=info['backend']:
            raise ValueError('Mismatched hand check: '+spec)
        same_program(info.get('version'),meta.get('version'))
        for row in db.execute('''SELECT s.file,s.line,s.col,s.word,t.expected,t.actual,t.state
                FROM results t JOIN samples s ON s.id=t.sample WHERE t.run=?''',(test,)):
            if row[6]!='pass' or row[4]!=row[5] or row[:4] in manual:
                raise ValueError('Failed or duplicate hand check: '+str(row[:4]))
            manual[row[:4]] = row[4]
    counts = Counter()
    reasons = Counter()
    remaining = []
    # No loading of expected coordinates into the resolver. The extra
    # assertion must also agree with the independent full-run observation.
    for row in db.execute('''SELECT s.file,s.line,s.col,s.word,t.state,t.actual,a.value,e.value
            FROM results t JOIN samples s ON s.id=t.sample
            JOIN answers a ON a.id=t.actual JOIN answers e ON e.id=t.expected WHERE t.run=?''',(number,)):
        site = row[:4]
        state,actual_id,actual,expected = row[4:]
        counts['total'] += 1
        extra = manual.pop(site,None)
        if extra and (actual_id!=extra or not actual):
            raise ValueError('Full and isolated requests differ: '+str(site))
        if state in ('pass','equivalent') and site not in disputed:
            counts['confirmed'] += 1
            continue
        if state=='unknown' and extra:
            counts['additional_hand_checked'] += 1
            continue
        if not actual:
            reason = contexts.get(site,'no_location')
            counts['missing'] += 1
        elif state=='unknown':
            reason = 'no_reference'
        elif site in disputed and state=='pass':
            reason = 'earlier_reference_differs'
        else:
            reason = 'candidate_difference'
        reasons[reason] += 1
        remaining.append((*site,reason,actual,expected))
    if manual or counts['total']!=stats['total']:
        raise ValueError('Incomplete source site coverage')
    conflicts = sum(row['group']=='rechecked' and row['old_relation']=='exact' and
                    row['union_relation']!='exact' for _,row in read(folder/'rechecked.csv'))
    if counts['confirmed']!=stats['correct']-conflicts:
        raise ValueError('Conservative count disagrees with artifacts')
    n = counts['total']
    verified = counts['confirmed']+counts['additional_hand_checked']
    if n!=verified+len(remaining):
        raise ValueError('Incomplete outcome partition')
    result = dict(run=name,version=info.get('version'),**counts,raw_exact=stats['raw'],comparable=stats['measured'],
                  confirmed_percent=100*counts['confirmed']/n,
                  comparable_percent=100*counts['confirmed']/stats['measured'],
                  with_hand_checks=verified,with_hand_checks_percent=100*verified/n,
                  missing_breakdown_and_uncertainty=reasons,remaining=len(remaining),
                  target_max_failures=n//1000,physical_ceiling_percent=100*(n-reasons['compiler_symbol'])/n,
                  reached=len(remaining)*1000<=n,checks=checks)
    with (report/'remaining.csv').open('w',encoding='utf-8-sig',newline='') as f:
        writer = csv.writer(f)
        writer.writerow(['file','line','column','word','reason','actual','reference'])
        writer.writerows(sorted(remaining))
    (report/'coverage.json').write_text(json.dumps(result,indent=2),encoding='utf8')
    print(json.dumps(result,indent=2))
    return result


if __name__=='__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('name')
    cli.add_argument('--check',action='append',default=[],metavar='SUITE/RUN')
    args = cli.parse_args()
    with closing(sqlite3.connect((HISTORY/'verified.sqlite3').as_uri()+'?mode=ro',uri=True)) as reader:
        result = audit(reader,args.name,args.check)
    raise SystemExit(0 if result['reached'] else 1)
