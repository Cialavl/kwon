"""Freeze project-internal F12 sites before querying the version under test."""
from functools import lru_cache
import json
import re
from modern_glaze import (BASE,ROOT,FILES,HEADERS,Parser,Project,modern,Counter,defaultdict,
                          read,write,rel,snapshot,prepare,fingerprint,sha256,sys,time,PIN)
from cpp_environment import environment

@lru_cache(maxsize=256)
def lines(f):
    return (ROOT/f).read_text(encoding='utf-8-sig').splitlines()


def immediate_call(site):
    f,l,c,n = site
    tail = lines(f)[l-1].encode('utf-16-le')[(c-1)*2:].decode('utf-16-le')
    if not tail.startswith(n):
        raise ValueError(site)
    return tail[len(n):].lstrip().startswith('(')


def freeze():
    allowed = set(map(rel,FILES+HEADERS))
    sets = {k:defaultdict(set) for k in ('clang','sbr','explicit')}
    decls = defaultdict(set)
    status = {}
    for path in FILES:
        out = BASE/path.stem
        cc,ms,sbr,partial = [read(out/(name+'.json')) for name in ('clang','msvc','sbr','explicit')]
        if cc['status'] or ms['status']:
            raise ValueError(path)
        status[rel(path)] = dict(clang=cc['status'],msvc=ms['status'],sbr=sbr['error'],
                                 incompleteFrames=partial['incompleteFrames'])
        for *anchor,kind in cc['declarations']:
            decls[tuple(anchor)].add(kind)
        for name,src in [('clang',cc),('sbr',sbr),('explicit',partial)]:
            for row in src['rows']:
                if row[0]!=row[4] and {row[0],row[4]}<=allowed:
                    sets[name][tuple(row[:4])].add(tuple(row[4:]))
    # All 9 strict SBRs are rejected. Keep partial SBR evidence separate.
    cases = []
    for site in sorted(set().union(*sets.values())):
        ms,partial,cc = (sets[key][site] for key in ('sbr','explicit','clang'))
        strict = modern.comparison_targets(ms,cc)
        extra = modern.comparison_targets(partial,cc)
        targets = {}
        for key,group in [('strict',strict),('supplement',extra)]:
            if 'union' in group:
                targets[key] = group['union']
        for key in ('clang','raw','msvc','both','conflict','msvc_only'):
            if key in extra:
                targets[key] = extra[key]
        if 'clang' in extra:
            kinds = decls[(*extra['clang'],site[3])]
            if 'FunctionTemplateDecl' in kinds:
                targets['functionTemplate'] = extra['clang']
                if immediate_call(site):
                    targets['noExplicitArgs'] = extra['clang']
            if 'VarTemplateDecl' in kinds:
                targets['variableTemplate'] = extra['clang']
        cases.append(dict(site=site,targets=targets,cc=sorted(cc),sbr=sorted(partial)))
    docs = sorted({f for r in cases if r['targets'] for f in [r['site'][0],*(v[0] for v in r['targets'].values())]})
    record = dict(status=status,documents=docs,cases=cases,lines=sum(len(lines(f)) for f in docs))
    dest = BASE/'reference.json'
    if dest.exists() and read(dest)!=json.loads(json.dumps(record)):
        raise ValueError('Reference changed')
    write(dest,record)
    print('docs',len(docs),'lines',record['lines'],'sites',len(cases),Counter(k for r in cases for k in r['targets']))
    print('ambiguous',Counter(k for r in cases for k in ('cc','sbr') if len(set(tuple(t[:3]) for t in r[k]))>1))


def outcome(hits,dest):
    return ('correct' if hits==[dest] else 'miss' if not hits else
            'multiple' if len(hits)>1 else 'wrong')


def score(data,results):
    totals,files,words = defaultdict(Counter),defaultdict(Counter),defaultdict(Counter)
    for r,row in zip(data['cases'],results,strict=True):
        if r['site']!=row['site']:
            raise ValueError('Site drift')
        for k,dest in r['targets'].items():
            key = 'error' if row.get('error') else outcome(row['hits'],dest)
            totals[k][key]+=1
            if k=='strict':
                files[r['site'][0]][key]+=1
                words[r['site'][3]][key]+=1
                totals['fromHeader' if r['site'][0].startswith('include/') else 'fromTest'][key]+=1
    return dict(totals=totals,files=files,words=words)


def run(label):
    if not re.fullmatch(r'[A-Za-z0-9_]+',label):
        raise ValueError('Expected a result label')
    version = fingerprint()
    manifest = read(BASE/'manifest.json')
    if snapshot()!=manifest['files']:
        raise ValueError('Corpus drift')
    if label=='blind' and version!=manifest['version']:
        raise ValueError('Cannot replace the locked baseline')
    ref = BASE/'reference.json'
    digest = sha256(ref.read_bytes()).hexdigest()
    data = read(ref)
    started = time.monotonic()
    errors,results,diagnostics = {},[],{}
    with Parser() as parser:
        project = Project(parser,'')
        for i,file in enumerate(data['documents']):
            path = ROOT/file
            if environment(path).language!='202302L' or not environment(path).build:
                raise ValueError('Unexpected compile profile: '+file)
            try:
                unit = project.change(str(path),path.read_text(encoding='utf-8-sig'),1)
                diagnostics[file] = Counter(d['category'] for d in unit.tree.diagnostics)
            except Exception as e:
                errors[file] = repr(e)
            if i%25==0:
                print('loaded',i+1,len(errors),round(time.monotonic()-started,1),flush=True)
        for i,r in enumerate(data['cases']):
            file,l,c,n = r['site']
            row = dict(site=r['site'],hits=[])
            if r['targets']:
                if file in errors:
                    row['error'] = errors[file]
                else:
                    try:
                        row['hits'] = [list(x) for x in modern.query(project,ROOT/file,l,c,root=ROOT)]
                    except Exception as exc:
                        row['error'] = repr(exc)
            results.append(row)
            if i%500==0:
                print('queried',i,round(time.monotonic()-started,1),flush=True)
    if snapshot()!=manifest['files'] or version!=fingerprint():
        raise ValueError('Backend or input drift during test')
    if digest!=sha256(ref.read_bytes()).hexdigest():
        raise ValueError('Reference drift')
    report = score(data,results)
    report.update(version=version['sha256'],digest=digest,seconds=time.monotonic()-started,errors=errors,diagnostics=diagnostics)
    write(BASE/(label+'-hits.json'),results)
    write(BASE/(label+'-stats.json'),report)
    print('errors',len(errors),'totals',dict(report['totals']))


if __name__=='__main__':
    if sys.argv[1]=='freeze':
        prepare()
        freeze()
    else:
        run(sys.argv[1])
