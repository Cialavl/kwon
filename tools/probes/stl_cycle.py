"""Run, compare and promote F12 regression rounds. See f12_history.md."""
import argparse
from collections import Counter
import hashlib
from contextlib import closing
import csv
import json
from pathlib import Path
import re
import sqlite3
import subprocess
import sys

from f12_history import Store
import run_version
from stl_history import Artifacts,DATABASE,ROOT,SUITE,backend_digest,sdk_context,value


def label(text):
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,79}',text) or text.endswith('.'):
        raise argparse.ArgumentTypeError('Use a simple run or suite name')
    return text


def write_csv(path,rows,fields):
    count = Counter()
    path.parent.mkdir(parents=True,exist_ok=True)
    temp = path.with_suffix('.csv.tmp')
    with temp.open('w',encoding='utf-8-sig',newline='') as f:
        writer = csv.DictWriter(f,fieldnames=fields)
        writer.writeheader()
        for row in rows:
            row = dict(row)
            writer.writerow(row)
            count[row.get('change',row.get('reason','row'))] += 1
    temp.replace(path)
    return dict(count)


def report(store,name,before=None):
    run = store.run(name)
    folder = store.path.parent/'reports'/store.suite/name
    if not before and run['previous']:
        before = store.sql.execute('SELECT name FROM runs WHERE id=?',(run['previous'],)).fetchone()[0]
    fields = [r[1] for r in store.sql.execute('PRAGMA table_info(problems)')]
    issues = write_csv(folder/'regressions.csv',store.issues(name),fields)
    pending = store.sql.execute("""SELECT s.id sample,s.file,s.line,s.col,s.word,t.state,
        e.label evidence,p.value reference,a.value actual FROM results t
        JOIN samples s ON s.id=t.sample JOIN answers p ON p.id=t.expected
        JOIN answers a ON a.id=t.actual JOIN evidence e ON e.id=t.source
        WHERE t.run=? AND t.state NOT IN ('pass','equivalent')""",(run['id'],))
    write_csv(folder/'unverified.csv',pending,[c[0] for c in pending.description])
    prior_breaks = []
    if before:
        columns = ['sample','file','line','col','word','old_state','new_state','old_targets','new_targets',
                   'old_reference','new_reference','prior_issue','change']
        def changed():
            passed = ('pass','equivalent')
            for row in store.diff(before,name):
                if (row['old_state'] in passed and row['change']!='not_sampled' and
                        (row['new_state'] not in passed or row['old_targets']!=row['new_targets'])):
                    prior_breaks.append(row)
                yield row
        changes = write_csv(folder/('vs-'+before+'.csv'),changed(),columns)
        write_csv(folder/('previous-pass-'+before+'.csv'),prior_breaks,columns)
    else:
        changes = {}
    stats = dict(store.sql.execute('SELECT state,count(*) FROM results WHERE run=? GROUP BY state',(run['id'],)))
    blocked = store.sql.execute('SELECT count(*) FROM problems WHERE run_id=? AND review IS NULL',
                                (run['id'],)).fetchone()[0]
    data = dict(run=name,scope='full' if run['complete'] else 'partial',phase=run['phase'],
                results=stats,against=before,changes=changes,previous_pass_changed=len(prior_breaks),
                issues=issues,unapproved=blocked)
    data['version'] = json.loads(run['info']).get('version')
    (folder/'summary.json').write_text(json.dumps(data,indent=2),encoding='utf8')
    print(json.dumps(data,ensure_ascii=False),flush=True)
    print(folder)
    return 1 if blocked or not run['complete'] else 0


def history(store):
    data = [dict(r) for r in store.sql.execute("""
        SELECT r.name,r.phase,r.complete,r.created,
        (SELECT count(*) FROM results WHERE run=r.id) AS observed,
        (SELECT count(*) FROM promotions WHERE run=r.id) AS promoted,
        (SELECT count(*) FROM issues WHERE run=r.id) AS issues,
        (SELECT count(*) FROM issues WHERE run=r.id AND fixed_by IS NOT NULL) AS resolved
        FROM runs r WHERE r.suite=? ORDER BY r.id""",(store.suite,))]
    if data:
        folder = store.path.parent/'reports'/store.suite
        write_csv(folder/'history.csv',data,list(data[0]))
        events = store.sql.execute('SELECT * FROM problems WHERE suite=? ORDER BY run_id,sample',(store.suite,))
        write_csv(folder/'events.csv',events,[c[0] for c in events.description])
        for row in data:
            print(*row.values())
    print(store.path,store.counts())


def invoke(script,*args,allow_failure=False):
    argv = [sys.executable,'-E','-s','-B','-X','utf8','-u',str(Path(__file__).with_name(script+'.py')),*args]
    result = subprocess.run(argv)
    if result.returncode and not (allow_failure and result.returncode==1):
        result.check_returncode()
    return result.returncode


def execute(name):
    if any((ROOT/sub).exists() for sub in [name,name+'-main']):
        raise ValueError('Results already exist. Use a fresh run name.')
    invoke('stl_msvc')
    invoke('build_std_dependent')
    invoke('stl_trees')
    stamp = backend_digest()
    # Keep the original aggregate threshold, but still collect the exact
    # broken cases when it is missed. A failed Python process is not a run.
    rc = invoke('stl_f12',name+'-main','--reviewed','--jobs','3',allow_failure=True)
    if rc and not (ROOT/(name+'-main')/'counts.json').is_file():
        raise RuntimeError('No valid main results')
    invoke('stl_unresolved','--folder',name)
    invoke('stl_audit',name,'--base',name+'-main')
    for script in ('stl_followup','stl_expressions','stl_locations','stl_contexts'):
        invoke(script,name)
    if stamp!=backend_digest():
        raise ValueError('Analysis code or index changed during the run')
    return rc


def saved_context(path,suite):
    # Historical reports should still be readable after upgrading the SDK.
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)) as reader:
        row = reader.execute('SELECT context FROM suites WHERE name=?',(suite,)).fetchone()
        if not row:
            raise ValueError('No history for this suite')
        return row[0]


def check_fresh(info):
    version = info.get('version')
    if version:
        if 'fixtures' in info:
            fresh = fixture_version(version['suite'],Path(info['path']),sdk_context(ROOT),save=False)
        else:
            from stl_history import stl_stamp
            fresh = run_version.for_suite(stl_stamp(ROOT,save=False),version['suite'])
        run_version.same_run(version,fresh)
    if info.get('backend') and backend_digest()!=info['backend']:
        raise ValueError('Backend or index changed after measurement. Run a new check.')
    if 'fixtures' in info and hashlib.sha256(Path(info['path']).read_bytes()).hexdigest()!=info['fixtures']:
        raise ValueError('Hand-checked cases changed after measurement. Run a new check.')


def fixture_version(suite,path,context,*,save=True):
    data=dict(context=json.loads(context),fixtures=run_version.file_id(path),
              scope='full',protocol='stl-cases-v1')
    return run_version.measurement(suite,data,backend=backend_digest(),save=save)


def cli():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--db',type=Path,default=DATABASE)
    p.add_argument('--suite',type=label,default=SUITE)
    commands = p.add_subparsers(dest='command',required=True)
    commands.add_parser('bootstrap',help='Import available historical rounds 1–24 only')
    commands.add_parser('history')
    for name in ('run','capture','compare','review','merge','cases'):
        sub = commands.add_parser(name)
        sub.add_argument('name',type=label)
        if name=='compare':
            sub.add_argument('--against',type=label)
        if name=='cases':
            sub.add_argument('--input',type=Path,default=Path(__file__).with_name('stl_cases.json'))
        if name=='review':
            sub.add_argument('sample',type=int)
            sub.add_argument('--expected',required=True)
            sub.add_argument('--reason',required=True)
    args = p.parse_args()
    context = (saved_context(args.db,args.suite) if args.command in ('history','compare')
               else sdk_context(ROOT))
    with closing(Store(args.db,args.suite,context)) as db:
        if args.command=='bootstrap':
            artifacts = Artifacts()
            for i in range(1,25):
                name = 'round'+str(i)
                if db.sql.execute('SELECT 1 FROM runs WHERE suite=? AND name=?',(db.suite,name)).fetchone():
                    continue
                artifacts.ingest(db,name,archive=True)
                print(name,db.counts(),flush=True)
            history(db)
            return report(db,'round24','round18')
        if args.command=='history':
            history(db)
            return 0
        if args.command=='cases':
            if args.suite==SUITE:
                raise ValueError('Use a separate --suite for the hand-checked fixtures')
            from f12_replay import fixture_rows
            version = fixture_version(args.suite,args.input,context)
            raw = args.input.read_bytes()
            if hashlib.sha256(raw).hexdigest()!=version['data']['fixtures']:
                raise ValueError('Fixture changed before measurement')
            def measured_rows():
                yield from fixture_rows(json.loads(raw))
                run_version.same_run(version,fixture_version(args.suite,args.input,sdk_context(ROOT),save=False))
            db.record(args.name,measured_rows(),strict=True,info=dict(version=version,
                path=str(args.input.resolve()),fixtures=hashlib.sha256(raw).hexdigest(),backend=backend_digest()))
            return report(db,args.name)
        if args.command=='merge':
            check_fresh(json.loads(db.run(args.name)['info']))
            print(db.merge(args.name))
            history(db)
        elif args.command=='review':
            db.review(args.name,args.sample,value(args.expected),args.reason)
        elif args.command in ('run','capture'):
            code = 0
            if args.command=='run':
                if db.sql.execute('SELECT id FROM runs WHERE suite=? AND name=?',(db.suite,args.name)).fetchone():
                    raise ValueError('Run name already used')
                try:
                    code = execute(args.name)
                except (RuntimeError,subprocess.CalledProcessError) as exc:
                    if any((ROOT/(args.name+suffix)/file).exists() for suffix,file in
                           [('-main','counts.json'),('','summary.json')]):
                        Artifacts().failed(db,args.name,exc)
                        report(db,args.name)
                    raise
            artifacts = Artifacts()
            if context!=artifacts.context:
                raise ValueError('SDK changed during measurement')
            artifacts.ingest(db,args.name)
            return report(db,args.name) or code
        return report(db,args.name,getattr(args,'against',None))


if __name__=='__main__':
    try:
        sys.exit(cli())
    except (ValueError,OSError,RuntimeError,sqlite3.Error,subprocess.CalledProcessError) as err:
        print(str(err),file=sys.stderr)
        sys.exit(2)
