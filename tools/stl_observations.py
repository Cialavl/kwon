"""Seal existing STL responses without running the service or promoting any answer."""
import argparse
import csv
from collections import Counter
from hashlib import sha256
from itertools import chain
import json
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0, str(Path.cwd() / 'mkvoc_type_probe'))
import run_version
import stl_history as stl


def readonly(path):
    return path.resolve().as_uri() + '?mode=ro'


def seal(name, previous_db, dest):
    history = sqlite3.connect(readonly(stl.DATABASE), uri=True)
    history.execute('attach database ? as frozen', (readonly(previous_db),))
    run, previous, complete, digest, info = history.execute(
        'select id,previous,complete,digest,info from runs where suite=? and name=?',
        (stl.SUITE, name)).fetchone()
    old_name, old_digest, context = history.execute(
        'select r.name,r.digest,s.context from frozen.runs r join frozen.suites s on s.name=r.suite '
        'where r.id=? and r.suite=? and r.complete=1 and r.phase="merged"', (previous, stl.SUITE)).fetchone()
    version = json.loads(info)['version']
    run_version.validate(version)
    primary = stl.ROOT / (name + '-main')
    supplement = stl.ROOT / name
    for p in (primary/'counts.json', supplement/'summary.json'):
        raw = json.loads(p.read_bytes())['version']
        run_version.same_run(version, run_version.for_suite(raw, stl.SUITE))
    artifacts = stl.Artifacts()
    if not (json.loads(context) == json.loads(artifacts.context) == version['data']['context']
            and artifacts.main_digest.hexdigest() == version['data']['reference']):
        raise ValueError('SDK or main references changed')
    extra = stl.supplemental(supplement, raw=True)
    official = stl.DATABASE.parent / 'reports' / stl.SUITE / old_name / 'physical.csv'
    prior = {k: r for k, r in stl.reports(official)} if official.is_file() else {}
    # The frozen database holds the previous verified answers at the time of measurement.
    # Join on source identity, never on row numbers across snapshots.
    query = """
    select s.file,s.line,s.col,s.word,a.value,b.value,e.value,l.value,o.state
    from results r join samples s on s.id=r.sample join answers a on a.id=r.actual
    join frozen.samples t on (s.suite,s.file,s.line,s.col,s.word)=(t.suite,t.file,t.line,t.col,t.word)
    join frozen.results o on o.sample=t.id and o.run=? join frozen.answers b on b.id=o.actual
    left join frozen.answers e on e.id=o.expected
    left join frozen.baseline z on z.sample=t.id left join frozen.answers l on l.id=z.answer
    where r.run=?"""
    before = {row[:4]: row[4:] for row in history.execute(query, (previous, run))}
    for schema, rid in [('main',run), ('frozen',previous)]:
        if history.execute(f'select count(*) from {schema}.results where run=?', (rid,)).fetchone()[0] != len(before):
            raise ValueError('Input set changed, do not compare')
    history.close()
    path = dest / 'observations.sqlite3'
    if path.exists():
        raise FileExistsError(path)
    out = sqlite3.connect(':memory:')
    out.executescript("""
        create table meta(name text primary key, value text not null);
        create table sites(file text,line integer,col integer,word text,cohort text,
          actual text,prior text,prior_expected text,locked text,prior_state text,
          prior_review text,delta text,primary key(file,line,col,word)) without rowid;
    """)
    results = sha256()
    counts = Counter()
    changes = Counter()
    reviews = Counter()
    for item in chain(artifacts.main(primary, False), extra.values()):
        key = item.key
        actual, old, expected, locked, prior_state = before.pop(key)
        if item.actual != actual:
            raise ValueError('Result differs from the archived query at ' + repr(key))
        cohort = 'supplement' if key in extra else 'main'
        review = prior.pop(key, {}).get('status', '')
        counts[cohort] += 1
        if item.state == 'error':
            counts['errors'] += 1
        if item.state == 'pass':
            counts['reference_match'] += 1
        if locked is not None:
            counts['locked'] += 1
            counts['locked_changed'] += (actual != locked)
        if actual:
            counts['has_location'] += 1
        targets = set(actual.split(' | ')) if actual else set()
        previous_targets = set(old.split(' | ')) if old else set()
        if '%s:%d:%d' % key[:3] in targets:
            counts['self'] += 1
        if actual == old:
            change = 'same'
        elif '%s:%d:%d' % key[:3] in targets:
            change = 'self'
        elif not targets:
            change = 'lost'
        elif not previous_targets:
            change = 'gained'
        elif targets < previous_targets:
            change = 'subset'
        elif targets > previous_targets:
            change = 'extra'
        else:
            change = 'changed'
        if change != 'same':
            reviews[review or prior_state] += 1
        changes[change] += 1
        row = (*key,cohort,actual,old,expected,locked,prior_state,review,change)
        results.update(run_version.encoded(row) + b'\n')
        out.execute('insert into sites values(?,?,?,?,?,?,?,?,?,?,?,?)',row)
    if before or prior:
        raise ValueError('Unaccounted inputs')
    summary = dict(protocol='stl-observed-v1', name=name, run=run, digest=digest, previous=old_name,
                   previous_digest=old_digest, version=version, audit_complete=bool(complete),
                   review_sha256=run_version.file_id(official) if official.is_file() else None,
                   result_sha256=results.hexdigest(), counts=dict(counts), changes=dict(changes),
                   changed_prior_status=dict(reviews))
    out.executemany('insert into meta values(?,?)', ((k,json.dumps(v)) for k,v in summary.items()))
    out.commit()
    dest.mkdir(exist_ok=True,parents=True)
    db = sqlite3.connect(path)
    out.backup(db)
    db.close()
    with (dest/'stl-changes.csv').open('x',encoding='utf-8-sig',newline='') as f:
        rows = out.execute("select * from sites where delta!='same' order by file,line,col,word")
        writer = csv.writer(f)
        writer.writerow([d[0] for d in rows.description])
        writer.writerows(rows)
    out.close()
    (dest/'stl-observation.json').write_text(json.dumps(summary,indent=2),encoding='utf8')
    print(counts, changes, reviews)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('name')
    parser.add_argument('previous_db', type=Path)
    parser.add_argument('dest', type=Path)
    args = parser.parse_args()
    seal(args.name, args.previous_db, args.dest)
