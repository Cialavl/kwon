"""Track every unresolved round-18 site separately from the original fixed oracle."""
from collections import Counter,defaultdict
import csv
import json
from pathlib import Path
import sys

from stl_reference import OUT,save
from stl_locations import split
from stl_audit import fmt,exact
from stl_followup import table,relation


def read(folder):
    with (OUT/folder/'followup.csv').open(encoding='utf-8-sig') as file:
        return {(Path(r['file']),int(r['line'])-1,int(r['column'])-1,r['token']):r for r in csv.DictReader(file)}


def main(run):
    baseline = read('round18')
    new = read(run)
    assert baseline.keys()==new.keys()
    dest = OUT/run
    initial = json.loads((dest/'followup.json').read_bytes())
    origin = {s:r for s,r in baseline.items() if r['relation'] in ('no_target','unconfirmed')}
    assert len(origin)==4098
    data = {name:table(OUT/'instantiation'/file) for name,file in
            [('alternative','paths.json'),('bodies','trees.json'),('native','msvc.json'),
             ('checked','checked.json'),('annotated','annotated.json')]}
    assert not any(new[s]['evidence'] for s in origin), 'New evidence overlaps the previous reference'
    summary = defaultdict(Counter)
    by_file = defaultdict(Counter)
    multiple = Counter()
    cross = defaultdict(Counter)
    for label,points in data.items():
        for s in points.keys() & baseline.keys():
            cross[label][relation(set(split(new[s]['current'])),points[s])] += 1
    regression = Counter()
    recheck = defaultdict(Counter)
    # Record all overlapping evidence, even where the new compiler runs
    # disagree with something previously treated as confirmed.
    with (dest/'rechecked.csv').open('w',encoding='utf-8-sig',newline='') as f:
        writer = csv.writer(f)
        writer.writerow(['file','line','column','word','group','old_relation','current',
                         'previous_reference','additional','union','union_relation','changed'])
        for s in sorted(baseline.keys()-origin.keys()):
            p,l,c,w = s
            r = new[s]
            changed = baseline[s]['current']!=r['current']
            if changed:
                regression[r['relation']] += 1
            first = set(split(r[r['evidence']]))
            other = set().union(*(t.get(s,set()) for t in data.values()))
            combined = first|other
            assert all(pt!=s[:3] and exact(pt,w) for pt in combined)
            state = relation(set(split(r['current'])),combined)
            group = 'old_difference' if r['group']=='difference' else 'rechecked'
            recheck[group][state] += 1
            if changed:
                recheck['changed'][state] += 1
            writer.writerow([p,l+1,c+1,w,group,r['relation'],r['current'],fmt(first),
                             fmt(other),fmt(combined),state,changed])
    assert sum(recheck['rechecked'].values())==1836 and sum(recheck['old_difference'].values())==14
    headers = ['file','line','column','word','group','old','new','status','cursor','receiver',
               'origin','preprocessor','union',*data]
    with (dest/'expressions.csv').open('w',encoding='utf-8-sig',newline='') as f:
        out = csv.writer(f)
        out.writerow(headers)
        for s,r in sorted(origin.items()):
            p,l,c,w = s
            category = 'returned' if r['current'] else 'expression' if r['origin']=='expression' else 'other'
            current = set(split(new[s]['current']))
            witnesses = [lookup.get(s,set())for lookup in data.values()]
            combined = set.union(*witnesses)
            assert all(t!=s[:3] and exact(t,w)for t in combined|current)
            status = relation(current,combined) if combined else ('no_evidence' if current else 'no_location')
            if sum(map(bool,witnesses))>1:
                multiple['same' if all(not x or x==combined for x in witnesses) else 'vary'] += 1
            counts = summary[category]
            counts['total'] += 1
            counts[status] += 1
            counts['present' if current else 'absent'] += 1
            if current!=set(split(r['current'])):
                counts['changed'] += 1
            if category=='expression':
                by_file[str(p)]['total'] += 1
                by_file[str(p)][status] += 1
                by_file[str(p)]['present' if current else 'absent'] += 1
            out.writerow([str(p),l+1,c+1,w,category,r['current'],new[s]['current'],status,r['kind'],
                          r['receiver'],r['origin'],r['preprocess'],fmt(combined),*map(fmt,witnesses)])
    assert [summary[g]['total'] for g in ('expression','other','returned')]==[1249,1695,1154]
    with (dest/'expressions.csv').open(encoding='utf-8-sig',newline='') as f:
        rows = list(csv.DictReader(f))
    for name,include in [('no_location',lambda r:not r['new']),
                         ('no_evidence',lambda r:r['status']=='no_evidence'),
                         ('expression_differences',lambda r:r['status'] not in ('no_location','no_evidence','exact'))]:
        with (dest/(name+'.csv')).open('w',encoding='utf-8-sig',newline='')as f:
            writer = csv.DictWriter(f,fieldnames=headers)
            writer.writeheader()
            writer.writerows(r for r in rows if include(r))
    total = sum(summary.values(),Counter())
    old = initial['original']
    measured = old['measured']+initial['extra_compared']+len(rows)-total['no_location']-total['no_evidence']
    correct = old['confirmed']+initial['extra_exact']+total['exact']
    raw = old['raw_exact']+initial['extra_exact']+total['exact']
    assert measured<=old['total']
    stats = dict(groups=summary,all=total,files=by_file,comparison=cross,previous_changes=regression,recheck=recheck,
                 observations=multiple,overall=dict(correct=correct,raw=raw,measured=measured,total=old['total']))
    save(dest/'expressions.json',stats)
    print(dict(summary),stats['overall'],dict(cross),regression)


if __name__=='__main__':
    main(sys.argv[1])
