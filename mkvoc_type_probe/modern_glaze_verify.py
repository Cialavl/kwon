"""Compare Kwon's public requests to a pre-existing, read-only Glaze benchmark."""
from collections import Counter
from hashlib import sha256
from time import monotonic
from modern_glaze_score import BASE,ROOT,read,write,score,Parser,Project,fingerprint,snapshot


def summary(data):
    oracle = read(BASE/'types.json')['rows']
    queries = []
    version = fingerprint()
    with Parser() as parser:
        project = Project(parser,'')
        for f in data['documents']:
            path = ROOT/f
            project.change(str(path),path.read_text(encoding='utf-8-sig'),1)
        for rec in oracle:
            f,l,c,word = rec['site']
            req = dict(path=str(ROOT/f),line=l-1,character=c-1,version=1)
            start = monotonic()
            ty = project.request(dict(op='type',**req))
            hover = project.request(dict(op='hover',**req))
            queries.append(dict(site=rec['site'],expected=rec['expected'],ty=ty,
                                hover=hover['text'] if hover else None,ms=1000*(monotonic()-start)))
    counts = Counter('correct' if r['expected']==r['ty'] else 'different' if r['ty'] else 'missing' for r in queries)
    if version!=fingerprint():
        raise ValueError('Backend drift')
    write(BASE/'compiler-types.json',dict(version=version,results=queries,counts=counts))
    print('types',counts,'hover',sum((q['hover'] or '').endswith('// '+q['expected']) for q in queries))


def host(data):
    results = read(BASE/'host-compiler.json')
    if results.get('error'):
        raise ValueError(results['error'])
    report = score(data,results['queries'])
    original = read(BASE/'semantic1-hits.json')
    def normalize(row):
        return sorted((f.casefold(),l,c) for f,l,c in row['hits'])
    diffs = [a['site'] for a,b in zip(results['queries'],original,strict=True) if normalize(a)!=normalize(b)]
    hover = {tuple(site):text for site,text in results['hovers']}
    types = read(BASE/'types.json')['rows']
    missing = [r for r in types if not any(('// '+r['expected']) in s.splitlines()
                                            for s in hover.get(tuple(r['site']),()))]
    report.update(vscode=results['vscode'],ms=results['ms'],extension=results['extension'],
                  difference=diffs,types=dict(correct=len(types)-len(missing),total=len(types),missing=missing))
    write(BASE/'host-compiler-stats.json',report)
    print('host',report['totals']['strict'],'differences',len(diffs),'type misses',len(missing),'ms',results['ms'])


if __name__=='__main__':
    import sys
    ref = BASE/'reference.json'
    if (sha256(ref.read_bytes()).hexdigest()!=read(BASE/'blind-stats.json')['digest']
            or read(BASE/'manifest.json')['files']!=snapshot()):
        raise ValueError('Corpus drift')
    (host if 'host' in sys.argv else summary)(read(ref))
