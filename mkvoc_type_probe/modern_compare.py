"""Compare Kwon's definition provider to independent per-token navigation evidence."""
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
import sys
from time import monotonic

from cpp_ast import Parser
from semantic_server import Project
from modern_frontends import FILES,EXTRA,STD,ROOT,directory,standard


def split(path):
    return 'holdout' if int(sha256(path.parent.name.encode()).hexdigest(),16)%5==0 else 'dev'


def evidence(path,*,out=None):
    main = path.relative_to(STD).as_posix()
    out = out or directory(path)
    tables = {}
    for key in ('sbr','clang'):
        item = json.loads((out/(key+'.json')).read_bytes())
        table = tables[key] = {}
        for line,col,name,options in item['rows']:
            if key=='clang':
                options = [(main,dline,dcol,kind,False) for dline,dcol,_,kind in options]
            table[line,col,name] = options
    ms,cc = tables.values()
    for site in sorted(ms.keys()|cc.keys()):
        yield site,comparison_targets(ms.get(site,()),cc.get(site,())),ms.get(site,()),cc.get(site,())


def comparison_targets(msvc,clang):
    targets = {}
    for key,rows in (('msvc',msvc),('clang',clang)):
        if not rows:
            continue
        places = {tuple(row[:3]) for row in rows}
        if len(places)>1:
            targets[key+'_ambiguous'] = sorted(places)
            continue
        dest = next(iter(places))
        if key=='msvc':
            targets['raw'] = dest
        if any(row[4] for row in rows):
            targets['instantiation'] = dest
        else:
            targets[key] = dest
    if 'msvc' in targets and 'clang' in targets:
        if targets['msvc']==targets['clang']:
            targets['both'] = targets['msvc']
        else:
            targets['conflict'] = targets['msvc']
    elif 'msvc' in targets:
        targets['msvc_only'] = targets['msvc']
    elif 'clang' in targets:
        targets['clang_only'] = targets['clang']
    if 'conflict' not in targets and not any(key.endswith('_ambiguous') for key in targets):
        target = targets.get('msvc') or targets.get('clang')
        if target:
            targets['union'] = target
    return targets


def query(project,path,line,col,*,root=STD):
    results = project.request(dict(op='definition',path=str(path),version=1,line=line-1,character=col-1))
    rows = []
    for hit in results:
        file = Path(hit['path'])
        if file.is_relative_to(root):
            file = file.relative_to(root)
        pos = hit['range']['start']
        rows.append((file.as_posix(),pos['line']+1,pos['character']+1))
    return rows


def evaluate(parser,label,part):
    output = ROOT/label
    output.mkdir(exist_ok=True)
    totals = defaultdict(lambda:defaultdict(Counter))
    details = {}
    errors = []
    digest = sha256()
    start = monotonic()
    for path in (EXTRA if part=='extra' else FILES):
        if part!='extra' and split(path)!=part:
            continue
        group = standard(path)
        project = Project(parser,'')
        source = path.read_bytes()
        key = path.parent.name
        digest.update(source)
        for log in ('sbr.json','clang.json'):
            digest.update((directory(path)/log).read_bytes())
        info = details[key] = {}
        sbr = json.loads((directory(path)/'sbr.json').read_bytes())
        if 'error' in sbr:
            info['sbr_error'] = sbr['error']
        for frontend in ('msvc','clang'):
            log = json.loads((directory(path)/(frontend+'.json')).read_bytes())
            info[frontend+'_status'] = log['status']
            if frontend=='msvc' and log['digest']!=sha256(source).hexdigest():
                raise ValueError(f'Stale MSVC input for {key}')
        try:
            unit = project.change(str(path),source.decode('utf-8-sig'),1)
            info['diagnostics'] = Counter(d['category'] for d in unit.tree.diagnostics)
            info['adaptations'] = unit.tree.adaptations
        except Exception as e:
            info['error'] = str(e)[:200]
        by_file = info['counts'] = defaultdict(Counter)
        for (line,col,name),targets,ms,cc in evidence(path):
            try:
                hits = query(project,path,line,col) if 'error' not in info else []
            except Exception as e:
                info.setdefault('exceptions',[]).append([line,col,str(e)[:120]])
                hits = []
            wrong = []
            for metric,want in targets.items():
                if metric.endswith('_ambiguous'):
                    status = 'ambiguous'
                else:
                    status = ('correct' if hits==[want] else 'miss' if not hits else
                              'multiple' if len(hits)>1 else 'wrong')
                    if status!='correct':
                        wrong.append(metric)
                by_file[metric][status] += 1
                totals[group][metric][status] += 1
            if wrong:
                errors.append([key,line,col,name,wrong,ms,cc,hits[:4]])
        print(key,dict(by_file['union']),flush=True)
    stats = dict(digest=digest.hexdigest(),seconds=round(monotonic()-start,2),totals=totals,files=details)
    for kind,value in [('stats',stats),('errors',errors)]:
        (output/f'{part}-{kind}.json').write_text(json.dumps(value,indent=1),encoding='utf8')
    print(part,stats['seconds'])
    for group,metrics in totals.items():
        print(group,{k:(v['correct'],sum(v.values()),round(100*v['correct']/sum(v.values()),2))
                     for k,v in metrics.items() if sum(v.values())})


def summarize(label,parts):
    output = ROOT/label
    totals = defaultdict(lambda:defaultdict(Counter))
    coverage = defaultdict(Counter)
    inputs = {}
    for part in parts:
        data = json.loads((output/f'{part}-stats.json').read_bytes())
        inputs[part] = data['digest']
        for lang,metrics in data['totals'].items():
            for metric,outcome in metrics.items():
                totals[lang][metric].update(outcome)
        for info in data['files'].values():
            coverage['files']['total'] += 1
            for name in ('msvc','clang'):
                coverage['files'][name+'_accepted'] += int(info[name+'_status']==0)
            coverage['files']['sbr_available'] += int('sbr_error' not in info)
            coverage['files']['kwon_failed'] += int('error' in info)
            coverage['files']['query_errors'] += len(info.get('exceptions',[]))
    report = dict(inputs=inputs,coverage=coverage,totals=totals)
    (output/'summary.json').write_text(json.dumps(report,indent=2),encoding='utf8')


if __name__=='__main__':
    with Parser() as parser:
        parts = list(dict.fromkeys(sys.argv[2:]))
        for part in parts:
            evaluate(parser,sys.argv[1],part)
        summarize(sys.argv[1],parts)
