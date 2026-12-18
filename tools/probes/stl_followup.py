"""Compare frozen results and new, separately generated observations. Never imported by Kwon."""
import argparse
from collections import Counter,defaultdict
import csv
import json
from pathlib import Path
import re

from stl_audit import load,fmt,exact,lsp
from stl_native_browse import ROOT,expanded,generate
from stl_reference import OUT,SPECIAL,save
from msvc_browse import declaration,decode,links


def table(name):
    data = json.loads((ROOT/name).read_bytes())
    return {(Path(p),l,c,w):{(Path(j),a,b) for j,a,b in hits}
            for p,l,c,w,hits in (data if isinstance(data,list) else data['rows'])}


def relation(got,expected):
    if not expected:
        return ''
    if not got:
        return 'empty'
    if got==expected:
        return 'exact'
    if got>expected:
        return 'extra'
    if got<expected:
        return 'subset'
    if got&expected:
        return 'overlap'
    return 'disjoint'


def observed(run,sites):
    manifest = json.loads((OUT/'manifest.json').read_bytes())
    for f in manifest['files']:
        rec = json.loads((OUT/'reviewed'/f['name']).read_bytes())
        path = Path(rec['path'])
        result = json.loads((OUT/(run+'-main')/f['name']).read_bytes())
        assert not result['errors'] and path==Path(result['path'])
        changed = {(l,c,w):a for l,c,w,g,e,a,status in result['differences']}
        paths = list(map(Path,result['paths']))
        for l,c,w,g,h in rec['rows']:
            key = path,l,c,w
            if key in sites:
                yield key,{(paths[i],a,b)for i,a,b in changed.get((l,c,w),h)}


def alternatives(origins):
    paths = {s[0] for s in origins}
    warnings = expanded(ROOT/'warnings.i',paths)
    regions = ['public',*SPECIAL]
    for region in SPECIAL:
        warnings.update(expanded(ROOT/(region+'.i'),{p for p in paths if p.name==region}))
    found = defaultdict(set)
    labels = defaultdict(set)
    for p,l,c,w in origins:
        line = warnings[p].get(l,b'')
        if b'deprecated(' in line and b'"'+w.encode()+b'"' in line:
            labels[w].add((p,l,c,w))
    for region in regions:
        decls,_ = decode(ROOT/(region+'.sbr'))
        for ds in decls.values():
            for p,l,w,k,flags in ds:
                if w in labels and k==1 and p.is_file():
                    loc = declaration(p,l,w,k)
                    if loc:
                        found[region,w].add(loc)
    result = {}
    for word,sites in labels.items():
        for site in sites:
            header = site[0].name
            points = found[header if header in SPECIAL else 'public',word]
            if len(points)==1:
                result[site] = points
    return result


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument('run')
    run = cli.parse_args().run
    dest = OUT/run
    old = load('round8')
    current = load(run)
    frozen = json.loads((dest/'audit.json').read_bytes())['overall']
    raw = json.loads((ROOT/'origins.json').read_bytes())
    origins = {(Path(p),l,c,w):r for p,l,c,w,r in raw['rows']}
    assert len(origins)==5948 and old.keys()==current.keys()
    symbols = lsp(['self'])
    files = {Path(f['path']) for f in json.loads((OUT/'manifest.json').read_bytes())['files']}
    probe = generate(Path(__file__).with_name('stl_classes.cpp').resolve(),'classes',[])
    classes_only,_ = links(probe,files)
    policy = generate(Path(__file__).with_name('stl_variants.cpp').resolve(),'variants',[])
    variants,_ = links(policy,files)
    for s,h in variants.items():
        classes_only[s].update(h)
    inputs = {'types':table('paths.json'),'msvc':table('native.json'),'classes':classes_only,
              'replacement':alternatives(origins)}
    keys = set().union(*inputs.values())
    actual = dict(observed(run,keys))
    assert not actual.keys() & current.keys()
    actual.update({s:h for s,(_,h) in current.items()})
    cross = defaultdict(Counter)
    evidence = defaultdict(Counter)
    tally = Counter()
    classes = Counter()
    with (dest/'independent.csv').open('w',encoding='utf-8-sig',newline='') as stream:
        wr = csv.writer(stream)
        wr.writerow(['file','line','column','word','source','expected','actual','relation'])
        for name,data in inputs.items():
            for site in sorted(data.keys()&actual.keys()):
                p,l,c,w = site
                got,expected = actual[site],data[site]
                state = relation(got,expected)
                cross[name][state] += 1
                if state!='exact':
                    wr.writerow([p,l+1,c+1,w,name,fmt(expected),fmt(got),state])
    with (OUT/'round8/review.csv').open(encoding='utf-8-sig') as src:
        prior = {(Path(r['file']),int(r['line'])-1,int(r['column'])-1,r['token']):r for r in csv.DictReader(src)}
    with (dest/'followup.csv').open('w',encoding='utf-8-sig',newline='') as stream:
        wr = csv.writer(stream)
        wr.writerow(['file','line','column','token','group','prior','current','origin','kind','ref',
                     'preprocess','receiver','evidence','relation',*inputs,'old_assert','old_holdout'])
        for s,r in sorted(origins.items()):
            p,l,c,w = s
            before = old[s][1]
            got = actual[s]
            group = 'difference' if prior[s]['reference'] else 'returned' if before else 'missing'
            tally[group] += 1
            if group=='missing' and got:
                tally['new'] += 1
            if before and not got:
                tally['lost'] += 1
            bindings = {k:v[s] for k,v in inputs.items() if s in v}
            assert all(exact(pt,w) and pt!=s[:3] for v in bindings.values() for pt in v)
            name = next(iter(bindings),'')
            state = relation(got,bindings.get(name))
            # Compare all observed template alternatives with the native
            # compiler, which may have instantiated only a subset.
            if any(not points<=bindings[name] for points in bindings.values()):
                state = 'conflict'
            category = r['category']
            if s in symbols:
                pts,ids,clean = symbols[s]
                if pts=={s[:3]} and ids and clean:
                    category = 'self_symbol'
            if not r['clean']:
                category = 'unit_diagnostics'
            if not got:
                classes[category] += 1
            if not name:
                state = 'unconfirmed' if got else 'no_target'
            evidence[group][(name+'_' if name else '')+state] += 1
            wr.writerow([str(p),l+1,c+1,w,group,fmt(before),fmt(got),category,r['cursor'],r['ref'],
                         r['msvc'],r['receiver'],name,state,*(fmt(bindings.get(k,())) for k in inputs),
                         prior[s]['assert'],prior[s]['holdout']])
    assert [tally[k] for k in ('missing','returned','difference')]==[4328,1606,14]
    assert not any(not actual[s] for s in current if s not in origins)
    additional = sum(n for g in ('missing','returned') for key,n in evidence[g].items() if key.endswith('_exact'))
    evaluated = sum(n for g in ('missing','returned') for key,n in evidence[g].items()
                    if key not in ('unconfirmed','no_target'))
    stats = dict(inputs={k:len(v) for k,v in inputs.items()},comparisons=cross,groups=tally,
                 detail=evidence,empty=classes,original=frozen,
                 extra_exact=additional,extra_compared=evaluated)
    save(dest/'followup.json',stats)
    print(tally,classes)
    print(dict(evidence),dict(cross))
    print('Additional sites',additional,evaluated)


if __name__=='__main__':
    main()
