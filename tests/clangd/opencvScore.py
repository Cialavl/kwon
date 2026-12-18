"""Read-only, post-run scoring against the sealed configured OpenCV reference."""
import argparse
from collections import Counter, defaultdict
import csv
import hashlib
import json
from pathlib import Path
import sqlite3

from opencvFull import bench, directory, readonly, versions
from opencv_built_score import OK, grade

BASE = 'base-3200dbb25924-1216'
ORACLE = 'llvm-' + BASE
OLD = 'kwon-' + BASE


def checked(db, label):
    raw, state = db.execute('SELECT version,state FROM kwon_versions WHERE label=?', (label,)).fetchone()
    stamp = json.loads(raw)
    versions.validate(stamp)
    if state != 'complete' or stamp['data']['scope'] != 'all' or stamp['suite'] != 'opencv-f12':
        raise ValueError('A complete configured OpenCV run is required')
    bench.coverage(db, label)
    return stamp


def seal(db, label):
    digest = hashlib.sha256()
    for raw, in db.execute('SELECT json_array(site,state,targets,meta) FROM results WHERE label=? ORDER BY site', (label,)):
        digest.update(raw.encode('utf8') + b'\n')
    return digest.hexdigest()


def reviews(suffix):
    with (bench.HOME / (OLD + '-' + suffix + '.csv')).open(encoding='utf-8-sig', newline='') as stream:
        for row in csv.DictReader(stream):
            yield (row['path'], int(row['line']), int(row['col'])), row


def summarize(c):
    total = sum(c.values())
    strict = sum(c[k] for k in OK)
    passed = strict + c['complete_set'] + c['verified']
    return dict(total=total, single=strict, passed=passed, failed=total-passed,
                percentage=round(100*passed/total, 6) if total else None, breakdown=dict(c))


def score(label):
    folder = directory(label)
    db = sqlite3.connect((folder / 'results.sqlite3').as_uri() + '?mode=ro', uri=True)
    ref = sqlite3.connect(readonly(), uri=True)
    now = checked(db, label)
    oracle = checked(ref, ORACLE)
    versions.comparable(now, oracle)
    signature = json.loads((bench.ROOT/'build/versions'/BASE/'opencv-result-seal.json').read_bytes())[ORACLE]
    if oracle['program_id'] != signature['program_id'] or seal(ref, ORACLE) != signature['result_sha256']:
        raise ValueError('LLVM reference differs from its receipt')
    db.execute('ATTACH DATABASE ? AS frozen', (readonly(),))
    owner = {i: json.loads(m)['group'] for i, m in ref.execute('SELECT file,meta FROM runs WHERE label=?', (ORACLE,))}
    files = dict(db.execute('SELECT id,path FROM files'))
    own = {Path(name) for name in files.values()}
    multi = {k: r for k, r in reviews('sets') if r['review'] == 'complete_set'}
    verified = {(k, r['reference'], r['actual']) for k, r in reviews('verified') if r['audit'].startswith('same_')}
    totals = defaultdict(Counter)
    states, excluded, by_file = Counter(), Counter(), defaultdict(Counter)
    extras = Counter()
    query = """SELECT s.file,s.line,s.col,s.word,s.role,r.state,r.targets,k.state,k.targets,k.meta
               FROM sites s CROSS JOIN frozen.results r ON r.label=? AND r.site=s.id
               CROSS JOIN results k ON k.label=? AND k.site=s.id ORDER BY s.id"""
    with (folder/'issues.csv').open('w', encoding='utf-8-sig', newline='') as out:
        writer = csv.writer(out)
        writer.writerow(['file','line','column','word','role','group','status','expected','actual','error'])
        for i,line,col,word,role,ev,dst,st,hits,meta in db.execute(query, (ORACLE,label)):
            name = files[i]
            states[st] += 1
            if owner[i] == 'outside':
                excluded['outside'] += 1
                continue
            if ev != 'ref' or not dst:
                excluded[ev] += 1
                continue
            expected = json.loads(dst)
            target = Path(expected[0][0])
            if target not in own:
                excluded['non_project_reference'] += 1
                continue
            key = (name,line,col)
            value = grade(expected,st,hits,meta)
            # An audited group requires all and only its targets, regardless of order.
            item = multi.get(key)
            if item and item['first'] == dst:
                expected_set = set(map(tuple,json.loads(item['expected_set'])))
                actual_set = set(map(tuple,json.loads(hits or '[]')))
                if actual_set == expected_set:
                    value = 'complete_set'
                elif value not in ('error','missing','self'):
                    value = 'wrong_set'
                dst = item['expected_set']
            elif value == 'different' and (key,dst,hits) in verified:
                value = 'verified'
            for group in ('project',owner[i],'local' if Path(name)==target else 'cross','role_'+role):
                totals[group][value] += 1
            by_file[i][value] += 1
            if value not in OK and value not in ('complete_set','verified'):
                writer.writerow([name,line,col,word,role,owner[i],value,dst,hits,meta])
                extras[word] += 1
    scope = {g:summarize(c) for g,c in totals.items()}
    if sum(states.values()) != now['data']['sites'] or scope['project']['total']+sum(excluded.values()) != sum(states.values()):
        raise ValueError('Incomplete joined results')
    outline = Counter()
    with (folder/'files.csv').open('w', encoding='utf-8-sig', newline='') as out:
        writer = csv.writer(out)
        writer.writerow(['file','group','queries','seconds','errors','symbols','comparable','passed','failed','outline_error'])
        for i,n,seconds,raw in db.execute('SELECT file,n,seconds,meta FROM runs WHERE label=? ORDER BY file', (label,)):
            info = json.loads(raw)
            subset = summarize(by_file[i])
            outline['error' if 'outlineError' in info else 'nonempty' if info['outline'] else 'empty'] += 1
            writer.writerow([files[i],owner[i],n,seconds,info['errors'],info['outline'],subset['total'],
                             subset['passed'],subset['failed'],info.get('outlineError','')])
    sessions = [json.loads(f.read_bytes()) for f in sorted(folder.glob('session-*/index.json'))]
    for session in sessions:
        session['issue_count'] = len(session.pop('issues'))
    summary = dict(label=label, reference=ORACLE, reference_seal=signature['result_sha256'],
                   version=now, result_sha256=seal(db,label), files=len(files), groups=Counter(owner.values()),
                   sites=sum(states.values()), states=states, excluded=excluded, outline=outline,
                   score=scope, frequent_failures=extras.most_common(30), sessions=sessions)
    (folder/'summary.json').write_text(json.dumps(summary,indent=2,ensure_ascii=False),encoding='utf8')
    print('All queries',states,'outline',outline)
    for group in ('project','direct','header','local','cross'):
        print(group,scope[group])
    db.close()
    ref.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('label')
    score(parser.parse_args().label)
