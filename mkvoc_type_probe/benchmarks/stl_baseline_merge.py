"""Review only the frozen round-43 debt and its audited round-44 replacements."""
import argparse
from collections import Counter
from contextlib import closing
import csv
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from stl_baseline import FIXTURE, ORIGINAL, PROOF, ROOT, fixtures
from stl_coverage import HISTORY, SUITE, run
from stl_dispatch_audit import digest
from stl_host_audit import audit, targets
from stl_physical import REPORT, inputs
from f12_history import Store, Reading
from stl_cycle import check_fresh, report, history
from stl_history import DATABASE, normal, sdk_context

NAME = 'round44'
DISPATCH = 'msvc-stl-dispatch'
OTHER = {('format',2814,23,'parse'),('xmemory',88,22,'_Tidy'),('xmemory',607,13,'deallocate')}
STORAGE = {('safeint.h',l,51,'isInt') for l in (418,427,435,442,449)}
FOLDER = REPORT/NAME


def key(row):
    return Path(row['file']).name,row['line'],row['col'],row['word']


def preflight(db):
    db.row_factory = None
    context = sdk_context(ROOT)
    host = audit(db,NAME)
    compiler = FOLDER/'compiler-recheck'
    proof = json.loads((compiler/'result.json').read_bytes())
    if (proof['name']!=NAME or proof['fixture']!=digest(FIXTURE) or proof['profiles']!=['MT','MTd']
            or proof['source']!=digest(compiler/'overloads.cpp') or len(proof['clang_declarations'])!=24):
        raise ValueError('Compiler evidence missing or stale')
    check = json.loads((FOLDER/'dispatch.json').read_bytes())
    for path in (HISTORY/(NAME+'-host.json'),FOLDER/'dispatch.csv',FOLDER/'baseline-evidence.csv',
                 FOLDER/'open.csv',FOLDER/'no-target/evidence.json'):
        if check['digests'][path.name]!=digest(path):raise ValueError('Stale audit: '+path.name)
    if (check['backend']!=host['backend'] or check['open_outside_review'] or
            check['unmatched_assertions'] or host['verified']['baseline']!=194 or
            host['open_overlap']+host['negative_controls']!=check['prior_metric']['open']):
        raise ValueError('Incomplete host comparison')
    for suite in (SUITE,PROOF,DISPATCH):
        rid,meta,sdk = run(db,suite,NAME)
        check_fresh(meta)
        if sdk!=context or db.execute('SELECT max(id) FROM runs WHERE suite=?',(suite,)).fetchone()!=(rid,):
            raise ValueError('Changed SDK or newer measurement')
    rid = run(db,SUITE,NAME)[0]
    old = run(db,SUITE,ORIGINAL)[0]
    data = list(fixtures())
    if data!=json.loads(FIXTURE.read_bytes()):
        raise ValueError('Independent source evidence changed')
    files = inputs()
    expected = {tuple(r['source']):(targets((files[h],l,c) for h,l,c in r['expected']),r) for r in data}
    for run_id in (rid,old):
        if db.execute('SELECT count(*) FROM results WHERE run=?',(run_id,)).fetchone()!=(297223,):
            raise ValueError('Partial full run')
    db.row_factory = sqlite3.Row
    unchanged = 0
    changed = set()
    for row in db.execute("""SELECT s.file,s.line,s.col,s.word,t.actual=t0.actual same,a.value,t.state
            FROM results t JOIN results t0 USING(sample) JOIN samples s ON s.id=t.sample
            JOIN answers a ON a.id=t.actual WHERE t.run=? AND t0.run=?""",(rid,old)):
        if row['state']=='error':raise ValueError('Query error')
        if row['same']:
            unchanged+=1
        else:
            site = key(row)
            if site not in expected or row['value']!=expected[site][0]:raise ValueError(('Unexpected change',site))
            changed.add(site)
    if unchanged!=297215 or changed!=OTHER|STORAGE:raise ValueError('Unexplained changes')
    # Store.merge also promotes provisional positives. Require agreement with
    # both the first protected result and this round's independent reference.
    extra = db.execute("""SELECT count(*) FROM provisional p JOIN results t ON p.sample=t.sample
           WHERE t.run=? AND p.merged_in IS NULL AND t.actual=p.answer
           AND t.actual=t.expected AND t.state='pass'""",(rid,)).fetchone()[0]
    if extra!=401:raise ValueError('Changed provisional population')
    batches = {}
    records = []
    for suite in (DISPATCH,SUITE):
        batch = {}
        sites = set()
        for row in db.execute('SELECT * FROM problems WHERE suite=? AND run=? ORDER BY file,line,col',(suite,NAME)):
            site = key(row)
            wanted,entry = expected[site]
            if (row['actual']!=wanted or row['file']!=normal(str(files[site[0]]))
                    or row['reason'] not in ('extra','subset','wrong') or row['review']):
                raise ValueError(('Not a verified replacement',site))
            note = entry['evidence']
            if row['reason']=='wrong' and (site not in STORAGE or not row['locked'].endswith('/safeint_internal.h:54:98')):
                raise ValueError(('Unexpected previous target',site))
            if row['reason']=='subset' and site[3]!='put':
                raise ValueError(('Unexpected overload removal',site))
            batch[row['sample']] = (wanted,PROOF+'/'+NAME+' | '+note)
            sites.add(site)
            if suite==SUITE:
                records.append([row['sample'],*site,row['reason'],row['state'],entry['basis'],
                                site in changed,row['locked'],row['reference'],wanted,note])
        wanted_sites = OTHER if suite==DISPATCH else set(expected)-{('safeint.h',427,51,'isInt')}
        if sites!=wanted_sites:raise ValueError(('Changed issue identity',suite))
        batches[suite] = batch
    return context,batches,records


def promote(path,context,batches):
    changes = {}
    for suite in (PROOF,DISPATCH,SUITE):
        with closing(Store(path,suite,context)) as store:
            before = store.counts()
            stats = store.merge(NAME) if suite==PROOF else store.merge_with_evidence(NAME,PROOF,batches[suite])
            after = store.counts()
            if after['pending_new'] or after['open_events']:
                raise ValueError(('Residual issue',suite,after))
            changes[suite] = dict(before=before,after=after,**stats)
    return changes


def rehearse(context,batches):
    with TemporaryDirectory(dir=HISTORY) as folder:
        path = Path(folder)/'review.sqlite3'
        with closing(sqlite3.connect(DATABASE.as_uri()+'?mode=ro',uri=True)) as src, closing(sqlite3.connect(path)) as dst:
            src.backup(dst)
        stats = promote(path,context,batches)
        with closing(Store(path,SUITE,context)) as store:
            def replay():
                for r in store.readings(NAME):
                    yield Reading(tuple(r[:4]),*r[4:])
            store.record('repeat44',replay())
            if list(store.issues('repeat44')):raise ValueError('Exact repeat flagged as regression')
            # Line 427 had no historical positive in the main suite. It is
            # protected separately by the strict fixture suite below.
            selected = (STORAGE|OTHER)-{('safeint.h',427,51,'isInt')} | {('__msvc_ostream.hpp',262,27,'put')}
            rows = [Reading(tuple(r[:4]),*r[4:]) for r in store.readings(NAME)
                    if (Path(r[0]).name,*r[1:4]) in selected]
            store.record('negative',[r._replace(actual='',state='fail') for r in rows[:4]]+
                         [r._replace(actual='wrong.hpp:1:1',state='fail') for r in rows[4:]],complete=False)
            failures = list(store.issues('negative'))
            if Counter(r['reason'] for r in failures)!={'wrong':4,'lost':4}:
                raise ValueError(('Negative controls missed',[(key(r),r['reason']) for r in failures]))
            if store.sql.execute('PRAGMA quick_check').fetchone()[0]!='ok':raise ValueError('SQLite check failed')
        with closing(Store(path,PROOF,context)) as proof:
            samples = [Reading(tuple(r[:4]),*r[4:]) for r in proof.readings(NAME)]
            proof.record('proof-negative',[r._replace(actual='',state='fail') for r in samples],strict=True)
            if Counter(r['reason'] for r in proof.issues('proof-negative'))!={'lost':194}:
                raise ValueError('Unprotected proof sample')
    return stats


def main(apply):
    with closing(sqlite3.connect(DATABASE.as_uri()+'?mode=ro',uri=True)) as reader:
        context,batches,records = preflight(reader)
    stats = rehearse(context,batches)
    print('Rehearsal: exact repeat 297223, injected 4 missing + 4 wrong detected',flush=True)
    if not apply:return
    with closing(sqlite3.connect(DATABASE.as_uri()+'?mode=ro',uri=True)) as reader:
        if (context,batches,records)!=preflight(reader):raise ValueError('Inputs changed during rehearsal')
    if not (HISTORY/'before-round44.sqlite3').is_file():raise ValueError('Missing original snapshot')
    actual = promote(DATABASE,context,batches)
    if actual!=stats:raise ValueError('Merge diverged from rehearsal')
    with (FOLDER/'decisions.csv').open('w',encoding='utf-8-sig',newline='') as stream:
        out=csv.writer(stream)
        out.writerow(['sample','file','line','column','word','reason','raw_state','evidence_source',
                      'changed_since_round43','locked','raw_reference','verified','evidence'])
        out.writerows(records)
    summary = dict(name=NAME,original=190,related=4,reviewed=len(records),changes=8,
                   decisions=Counter(r[5] for r in records),fixture=digest(FIXTURE),host=digest(HISTORY/(NAME+'-host.json')),
                   details=digest(FOLDER/'decisions.csv'),replay=297223,negative_controls=8,fixture_loss_checks=194,suites=actual)
    (FOLDER/'merge.json').write_text(json.dumps(summary,indent=2),encoding='utf8')
    for suite in actual:
        with closing(Store(DATABASE,suite,context)) as store:
            history(store)
            if report(store,NAME):raise ValueError('Unexpected unapproved record')
    print(json.dumps(summary,indent=2))


if __name__=='__main__':
    args=argparse.ArgumentParser(description=__doc__)
    args.add_argument('--merge',action='store_true')
    main(args.parse_args().merge)
