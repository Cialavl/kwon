"""Compare fixed VS Code F12 probes with both SQLite runs and their fixtures."""
import argparse
from collections import Counter
from contextlib import closing
from hashlib import sha256
import csv
import json
from pathlib import Path
import sqlite3

from stl_coverage import BASE, HISTORY, SUITE, run

TESTS = {'scope':'msvc-stl-scope', 'pair':'msvc-stl-pair',
         'receiver':'msvc-stl-receivers', 'macro':'msvc-stl-macros',
         'local':'msvc-stl-local', 'dispatch':'msvc-stl-dispatch',
         'baseline':'msvc-stl-baseline'}


def normal(path):
    return str(path).replace('\\','/').casefold()


def targets(points):
    return ' | '.join(sorted(f'{normal(p)}:{line}:{col}' for p,line,col in points))


def audit(db, name):
    full, meta, sdk = run(db, SUITE, name)
    host = json.loads((HISTORY/(name+'-host.json')).read_bytes())
    if host['round']!=name or host.get('error') or host['passed']!=len(host['checks']):
        raise ValueError('VS Code checks are incomplete or failed')
    manifest = json.loads((BASE/'stdlib-f12/native/manifest.json').read_bytes())
    files = {Path(f['path']).name: normal(f['path']) for f in manifest['files']}
    if len(files)!=len(manifest['files']):
        raise ValueError('Duplicate SDK file name')
    observed = {}
    for row in host['checks']:
        key = row['suite'], tuple(row['source'])
        if key in observed or not row['ok'] or row['actual']!=row['expected']:
            raise ValueError('Duplicate or failed VS Code check '+str(key))
        observed[key] = targets(row['actual'])
    verified = Counter()
    checked_sites = set()
    # A historical host recording may predate the dispatch suite. Never
    # relax an audit of a new run just because one of its groups is absent.
    folder = HISTORY/'reports'/SUITE/name
    for group,suite in TESTS.items():
        first=db.execute('SELECT min(id) FROM runs WHERE suite=?',(suite,)).fetchone()[0]
        if first and first>full and not db.execute('SELECT 1 FROM runs WHERE suite=? AND name=?',(suite,name)).fetchone():
            continue
        rid, info, context = run(db, suite, name)
        path=Path(__file__).resolve().parents[1]/('stl_'+group+'_cases.json')
        saved=folder/path.name
        raw=(saved if saved.is_file() else path).read_bytes()
        if sdk!=context or meta['backend']!=info['backend'] or sha256(raw).hexdigest()!=info['fixtures']:
            raise ValueError('Fixture, backend or SDK changed for '+group)
        cases = json.loads(raw)
        if db.execute('SELECT count(*) FROM results WHERE run=?',(rid,)).fetchone()[0]!=len(cases):
            raise ValueError('Missing or extra observations for '+group)
        for case in cases:
            source = tuple(case['source'])
            file,line,col,word = source
            expected = targets((files[f],l,c) for f,l,c in case['expected'])
            isolated = db.execute('''SELECT a.value FROM samples s JOIN results r ON s.id=r.sample
                 JOIN answers a ON a.id=r.actual WHERE s.suite=? AND s.file=? AND s.line=? AND s.col=?
                 AND s.word=? AND r.run=? AND r.state='pass' AND r.actual=r.expected''',
                 (suite,files[file],line,col,word,rid)).fetchone()
            primary = db.execute('''SELECT a.value FROM samples s JOIN results r ON s.id=r.sample
                 JOIN answers a ON a.id=r.actual WHERE s.suite=? AND s.file=? AND s.line=? AND s.col=?
                 AND s.word=? AND r.run=?''',(SUITE,files[file],line,col,word,full)).fetchone()
            if not expected or isolated!=(expected,) or primary!=(expected,) or observed.pop((group,source),None)!=expected:
                raise ValueError('Inconsistent candidate set at '+str(source))
            checked_sites.add((files[file],line,col,word))
            verified[group]+=1
    # Negative controls must independently stay empty in the full run and
    # VS Code. A missing result never becomes a successful positive baseline.
    negatives=[] if 'dispatch' not in verified else json.loads((Path(__file__).resolve().parents[1]/'stl_absent_cases.json').read_bytes())
    for case in negatives:
        source=tuple(case['source'])
        file,line,col,word=source
        primary=db.execute('''SELECT a.value,r.state FROM samples s JOIN results r ON s.id=r.sample
              JOIN answers a ON a.id=r.actual WHERE s.suite=? AND s.file=? AND s.line=? AND s.col=?
              AND s.word=? AND r.run=?''',(SUITE,files[file],line,col,word,full)).fetchone()
        if (case['expected'] or not primary or primary[0] or primary[1]=='error'
                or observed.pop(('absent',source),None)!=''):
            raise ValueError('Unexpected answer for absent target '+str(source))
    if observed:
        raise ValueError('Unmatched host observations')
    # Keep the frozen audit intact. Some new assertions are stronger than
    # the old family-level list, e.g. only two _Populate overloads take two
    # arguments. Report the overlap without automatically replacing the list.
    with (folder/'open.csv').open(encoding='utf-8-sig',newline='') as stream:
        overlap = [row for row in csv.DictReader(stream) if
                   (normal(row['file']),int(row['line']),int(row['column']),row['word']) in checked_sites]
    report = dict(round=name, vscode=host['vscode'], extension=host['extension'],
                  backend=meta['backend'], verified=verified, total=sum(verified.values()),
                  unique=len(checked_sites), negative_controls=len(negatives), open_overlap=len(overlap), details=overlap)
    out = folder/'host-audit.json'
    out.write_text(json.dumps(report,indent=2),encoding='utf8')
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('name')
    args=parser.parse_args()
    with closing(sqlite3.connect((HISTORY/'verified.sqlite3').as_uri()+'?mode=ro',uri=True)) as reader:
        report=audit(reader,args.name)
        print({k:v for k,v in report.items() if k!='details'})
