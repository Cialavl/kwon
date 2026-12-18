"""Replay failed sites from a sealed dev run. Keep partial and full scores separate."""
import argparse
from collections import Counter
import csv
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess

from opencvFull import ROOT, directory, readonly
from opencvScore import ORACLE, OK, grade, reviews, summarize

def prepare(label, baseline, missing_headers, files=()):
    old = directory(baseline)
    folder = directory(label)
    if any(folder.iterdir()):
        raise ValueError('Use a fresh focus label')
    if json.loads((old/'summary.json').read_bytes())['reference'] != ORACLE:
        raise ValueError('Unexpected reference')
    shutil.copytree(old/'.cache', folder/'.cache')
    db = sqlite3.connect(folder/'results.sqlite3', uri=True)
    db.execute('ATTACH DATABASE ? AS frozen', (readonly(),))
    db.executescript("""
        CREATE TABLE files(id INTEGER PRIMARY KEY,path TEXT UNIQUE,sha TEXT,n INTEGER);
        CREATE TABLE sites(id INTEGER PRIMARY KEY,file INTEGER,off INTEGER,line INTEGER,col INTEGER,word TEXT);
        CREATE INDEX coordinates ON sites(file,off);
        CREATE TABLE runs(label TEXT,file INTEGER,n INTEGER,seconds REAL,meta TEXT,PRIMARY KEY(label,file));
        CREATE TABLE results(label TEXT,site INTEGER,state TEXT,targets TEXT,meta TEXT,PRIMARY KEY(label,site));
    """)
    db.execute("CREATE TEMP TABLE failed(path TEXT,line INTEGER,col INTEGER,word TEXT,PRIMARY KEY(path,line,col))")
    with db, (old/'issues.csv').open(encoding='utf-8-sig',newline='') as source:
        db.executemany('INSERT INTO failed VALUES(?,?,?,?)',
                       ((r['file'],int(r['line']),int(r['column']),r['word']) for r in csv.DictReader(source)
                        if (not missing_headers or r['group']=='header') and (not files or r['file'] in files)))
        db.execute("""INSERT INTO files SELECT f.id,f.path,f.sha,count(*)
                      FROM frozen.files f JOIN failed p USING(path) GROUP BY f.id""")
        db.execute("""INSERT INTO sites SELECT s.id,s.file,s.off,s.line,s.col,s.word
                      FROM files f CROSS JOIN frozen.sites s ON s.file=f.id
                      JOIN failed p ON p.path=f.path AND p.line=s.line AND p.col=s.col AND p.word=s.word""")
    n, total = db.execute('SELECT count(*),sum(n) FROM files').fetchone()
    expected = json.loads((old/'summary.json').read_bytes())['score']['project']['failed']
    if files:
        if set(files) != {p for p, in db.execute('SELECT path FROM files')}:
            raise ValueError('Each selected file must have original failed positions')
        expected = db.execute('SELECT count(*) FROM failed').fetchone()[0]
    if missing_headers:
        prior = directory(missing_headers)
        info = json.loads((prior/'focus-input.json').read_bytes())
        if info['baseline'] != baseline or info.get('missing_headers'):
            raise ValueError('Expected a replay of the original failures')
        db.execute('ATTACH DATABASE ? AS prior', ((prior/'results.sqlite3').as_uri()+'?mode=ro',))
        if db.execute('SELECT count(*) FROM prior.results WHERE label=?',(missing_headers,)).fetchone()[0] != expected:
            raise ValueError('Incomplete first pass')
        with db:
            db.execute("""DELETE FROM sites WHERE NOT EXISTS
                          (SELECT 1 FROM prior.results p WHERE p.label=? AND p.site=sites.id AND p.state='missing')""",
                       (missing_headers,))
            db.execute('UPDATE files SET n=(SELECT count(*) FROM sites WHERE sites.file=files.id)')
            db.execute('DELETE FROM files WHERE n=0')
        n, total = db.execute('SELECT count(*),sum(n) FROM files').fetchone()
        expected = db.execute("""SELECT count(*) FROM prior.results p JOIN prior.sites s ON s.id=p.site
                                 JOIN prior.files f ON f.id=s.file JOIN failed q
                                 ON q.path=f.path AND q.line=s.line AND q.col=s.col
                                 WHERE p.label=? AND p.state='missing'""",(missing_headers,)).fetchone()[0]
    if total != expected or db.execute('SELECT count(*) FROM sites').fetchone()[0] != total:
        raise ValueError('Incomplete coordinates')
    db.close()
    print('Prepared', n, 'files', total, 'failures',flush=True)
    manifest = dict(label=label, baseline=baseline, missing_headers=missing_headers, selection=sorted(files),
                    data=dict(scope='focus', sites=total, files=n))
    (folder/'focus-input.json').write_text(json.dumps(manifest), encoding='utf8')
    subprocess.run(['node', 'tests/clangd/opencvFull.js', label, '--focus'], cwd=ROOT, check=True)


def compare(label, baseline):
    folder, old = directory(label), directory(baseline)
    manifest = json.loads((folder/'focus-input.json').read_bytes())
    if manifest['baseline'] != baseline or manifest['label'] != label:
        raise ValueError('Run identity mismatch')
    if json.loads((folder/'project.json').read_bytes())['fingerprint'] != json.loads((old/'project.json').read_bytes())['fingerprint']:
        raise ValueError('Compilation database changed')
    db = sqlite3.connect((folder/'results.sqlite3').as_uri()+'?mode=ro', uri=True)
    db.execute('ATTACH DATABASE ? AS frozen', (readonly(),))
    db.execute('ATTACH DATABASE ? AS old', ((old/'results.sqlite3').as_uri()+'?mode=ro',))
    own = {Path(f) for f, in db.execute('SELECT path FROM frozen.files')}
    groups = {i: json.loads(m)['group'] for i,m in db.execute('SELECT file,meta FROM frozen.runs WHERE label=?',(ORACLE,))}
    multi = {k:r for k,r in reviews('sets') if r['review']=='complete_set'}
    verified = {(k,r['reference'],r['actual']) for k,r in reviews('verified') if r['audit'].startswith('same_')}
    files = [r[0] for r in db.execute('SELECT path FROM files ORDER BY n DESC')]
    totals = {k:[Counter(),Counter()] for k in ['all', *files]}
    changed = Counter()
    query = """SELECT f.path,s.file,s.line,s.col,s.word,r.state,r.targets,
                      p.state,p.targets,p.meta,k.state,k.targets,k.meta
               FROM sites s JOIN files f ON s.file=f.id
               CROSS JOIN frozen.results r ON r.label=? AND r.site=s.id
               CROSS JOIN old.results p ON p.label=? AND p.site=s.id
               CROSS JOIN results k ON k.label=? AND k.site=s.id ORDER BY s.id"""
    count = 0
    with (folder/'changes.csv').open('w',newline='',encoding='utf-8-sig') as out:
        writer = csv.writer(out)
        writer.writerow(['file','line','col','word','before','after','expected','old','new'])
        for name,i,line,col,word,state,dst,*answers in db.execute(query,(ORACLE,baseline,label)):
            count += 1
            if state!='ref' or not dst or groups[i]=='outside' or Path(json.loads(dst)[0][0]) not in own:
                continue
            key = (name,line,col)
            values = []
            for j in range(2):
                st,hits,meta = answers[3*j:3*j+3]
                v = grade(json.loads(dst),st,hits,meta)
                item = multi.get(key)
                if item and item['first']==dst:
                    if set(map(tuple,json.loads(hits or '[]')))==set(map(tuple,json.loads(item['expected_set']))):
                        v='complete_set'
                    elif v not in ('error','missing','self'):
                        v='wrong_set'
                elif v=='different' and (key,dst,hits) in verified:
                    v='verified'
                values.append(v)
                for group in (name,'all'):
                    totals[group][j][v]+=1
            if values[0]!=values[1]:
                writer.writerow([name,line,col,word,*values,dst,answers[1],answers[4]])
                before,after = [v in OK or v in ('complete_set','verified') for v in values]
                if before!=after:
                    changed['fixed' if after else 'regressed']+=1
    if count!=manifest['data']['sites']:
        raise ValueError('Incomplete results')
    report = dict(queries=count, changed=changed, scores={k:list(map(summarize,v)) for k,v in totals.items()})
    if report['scores']['all'][0]['passed'] or report['scores']['all'][0]['total']!=count:
        raise ValueError('Prior run does not match the failed-site selection')
    (folder/'focus.json').write_text(json.dumps(report,indent=2),encoding='utf8')
    for k,(a,b) in list(report['scores'].items())[:12]:
        print(k,a['passed'],'->',b['passed'],'/',b['total'],'missing',a['breakdown'].get('missing',0),'->',b['breakdown'].get('missing',0))
    print(changed)
    db.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('label')
    parser.add_argument('baseline')
    parser.add_argument('--score-only',action='store_true')
    scope=parser.add_mutually_exclusive_group()
    scope.add_argument('--missing-headers',help='Only unresolved header sites from this first replay')
    scope.add_argument('--file',action='append',default=[],help='Replay original failures for this relative path')
    args = parser.parse_args()
    if not args.score_only:
        prepare(args.label,args.baseline,args.missing_headers,args.file)
    compare(args.label,args.baseline)
