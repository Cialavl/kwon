"""Re-execute saved F12 cases against today's backend. No baseline or run is changed."""
import argparse
from collections import Counter,defaultdict
from contextlib import closing
import csv
from datetime import datetime,timezone
import json
from pathlib import Path
import sys

from f12_history import Reading,Store,difference,targets
from stl_history import DATABASE,ROOT,SUITE,normal,sdk_context
import re


def select_cases(store,run,reason,files,ids):
    if run:
        # Reuse the expectation in force when the incident occurred. Later
        # approvals must not change how a historical failure is reproduced.
        rows = store.sql.execute("""SELECT sample,file,line,col,word,locked AS expected,reason
            FROM problems WHERE run_id=? AND locked IS NOT NULL""",(store.run(run)['id'],))
    else:
        rows = store.sql.execute("""SELECT sample,file,line,col,word,expected,NULL AS reason
            FROM verified WHERE suite=?""",(store.suite,))
    groups = defaultdict(list)
    found = set()
    for r in rows:
        if ids and r['sample'] not in ids:
            continue
        if files and Path(r['file']).name.casefold() not in files:
            continue
        if reason and r['reason']!=reason:
            continue
        groups[r['file']].append(dict(r))
        found.add(r['sample'])
    if not groups or ids-found:
        raise ValueError('No matching verified samples, or missing sample IDs')
    return groups


def query(project,path,line,col,word):
    hits = project.request(dict(op='definition',path=str(path),version=1,line=line-1,
                                character=col-1+len(word)//2)) or []
    return targets((normal(h['path']),h['range']['start']['line']+1,h['range']['start']['character']+1)
                   for h in hits)


def fixture_rows(data):
    """Use hand-checked expectations only. No answer is learned from the backend."""
    names = defaultdict(list)
    for h in json.loads((ROOT/'manifest.json').read_bytes())['files']:
        names[Path(h['path']).name.casefold()].append(h['path'])
    cache = {}
    def point(file,line,col,word):
        if len(names[file.casefold()])!=1 or min(line,col)<1:
            raise ValueError('Missing or ambiguous file/position: '+file)
        p = names[file.casefold()][0]
        if p not in cache:
            cache[p] = Path(p).read_text(encoding='utf-8-sig',errors='replace').split('\n')
        raw = cache[p][line-1].encode('utf-16-le')
        before = raw[:2*(col-1)].decode('utf-16-le')
        after = raw[2*(col-1):].decode('utf-16-le')
        if re.search(r'\w$',before) or not re.match(re.escape(word)+r'\b',after):
            raise ValueError(f'Stale fixture: {file}:{line}:{col} {word}')
        return normal(p),line,col
    groups = defaultdict(list)
    for row in data:
        name,line,col,word = row['source']
        p = point(name,line,col,word)[0]
        expected = targets(point(*pt,word) for pt in row['expected'])
        if not expected or not row['evidence'].strip():
            raise ValueError('Require explicit evidence and at least one destination')
        groups[p].append(dict(file=p,line=line,col=col,word=word,expected=expected,evidence=row['evidence']))
    for r in replay(groups):
        state = {'same':'pass','error':'error'}.get(r['status'],'fail')
        yield Reading((r['file'],r['line'],r['col'],r['word']),r['actual'],r['expected'],
                      state,r['error'] or r['evidence'])


def replay(groups):
    from cpp_ast import Parser
    from semantic_server import Project
    paths = {normal(i['path']):Path(i['path']) for i in json.loads((ROOT/'manifest.json').read_bytes())['files']}
    with Parser() as parser:
        for file,items in sorted(groups.items()):
            project = Project(parser,'')
            path = paths[file]
            text = path.read_text(encoding='utf-8-sig',errors='replace')
            lines = text.split('\n')
            project.change(str(path),text,1)
            for case in items:
                line,col,w = case['line'],case['col'],case['word']
                try:
                    at = lines[line-1].encode('utf-16-le')[2*(col-1):].decode('utf-16-le')
                    if not at.startswith(w):
                        raise ValueError('The original token moved')
                    actual = query(project,path,line,col,w)
                    status = difference(case['expected'],actual)
                    yield dict(case,actual=actual,status=status,error='')
                except Exception as error:
                    yield dict(case,actual='',status='error',error=str(error))


def main():
    from stl_cycle import label
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--db',type=Path,default=DATABASE)
    cli.add_argument('--suite',type=label,default=SUITE)
    cli.add_argument('--incidents',type=label,help='Replay the regressions from a particular run')
    cli.add_argument('--reason')
    cli.add_argument('--file',action='append',default=[])
    cli.add_argument('--sample',action='append',type=int,default=[])
    cli.add_argument('--all',action='store_true',help='Replay every pinned position')
    args = cli.parse_args()
    if args.reason and not args.incidents:
        cli.error('--reason requires --incidents')
    if not (args.all or args.incidents or args.file or args.sample):
        cli.error('Choose --incidents, --file, --sample or --all')
    if args.all and (args.incidents or args.file or args.sample):
        cli.error('Do not mix --all with selectors')
    with closing(Store(args.db,args.suite,sdk_context(ROOT))) as store:
        groups = select_cases(store,args.incidents,args.reason,
                              {name.casefold() for name in args.file},set(args.sample))
    out = args.db.parent/'reports'/args.suite/'replay'
    out.mkdir(parents=True,exist_ok=True)
    filename = (args.incidents or 'baseline')+'-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'.csv'
    stats = Counter()
    with (out/filename).open('x',encoding='utf-8-sig',newline='') as f:
        writer = csv.DictWriter(f,fieldnames=['sample','file','line','col','word','reason','expected','actual','status','error'])
        writer.writeheader()
        for row in replay(groups):
            writer.writerow(row)
            stats[row['status']] += 1
    print(out/filename)
    print(dict(stats))
    return int(stats['same']!=sum(stats.values()))


if __name__=='__main__':
    sys.exit(main())
