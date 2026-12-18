"""Independent source assertions for the open sites of round 40.

No editor index, model cache or observed answers are used to build fixtures.
"""
import csv
import json
import re
import sys
from collections import Counter
from pathlib import Path
from stl_physical import REPORT, HERE, inputs, lines, text

PROBE = HERE.parent
SCHEMA = HERE/'stl_dispatch.txt'
SITES = HERE/'stl_dispatch_sites.csv'
SUITES = ('scope','pair','receiver','macro','local')


def rules():
    for row in SCHEMA.read_text(encoding='utf8').splitlines():
        if not row or row.startswith('#'):continue
        files,token,kind,dests,note = row.split(maxsplit=4)
        name,_,sites = token.partition('@')
        yield files.split(','),name,set(map(int,sites.split(','))) if sites else set(),kind,dests,note


def coordinates(files,word,dests):
    if dests=='-':return []
    result=[]
    for item in dests.split('+'):
        header,locs=item.split('/')
        for line in map(int,locs.split(',')):
            row=lines(files[header])[line-1]
            offsets=[m.start() for m in re.finditer(r'\b'+re.escape(word)+r'\b',row.split('//')[0])]
            if word=='id' and 'locale::id id' in row:offsets=offsets[-1:]
            if re.match(r'\s*using\s+'+re.escape(word)+r'\s*=',row):offsets=offsets[:1]
            if len(offsets)!=1:raise ValueError((header,line,word,row))
            result.append([header,line,len(row[:offsets[0]].encode('utf-16-le'))//2+1])
    return sorted(result)


def frozen():
    with SITES.open(encoding='utf-8-sig',newline='') as src:
        rows={(Path(r['file']).name,int(r['line']),int(r['column']),r['word']):r['status']
              for r in csv.DictReader(src)}
    if Counter(rows.values())!={'missing':110,'different':17,'unverified':140}:raise ValueError('Changed cohort')
    return rows


def neighbours():
    # Same expressions outside the previous open list. Verify their complete
    # destination sets as well as the original 267, without double-counting.
    for l in (1157,1171,1185,1693,1914,2035,2072,2296,2443,2618,3331,3579,3970,4061,
              4262,4359,4666,4869,5013,5059,5161):
        yield 'execution',l,46,'_Parallelize'
    for l,c in ((574,44),(601,44),(611,59),(1239,50),(1740,34),(1751,43),(1766,72),
                (1771,99),(1791,72),(1795,98),(1907,44)):
        yield 'xhash',l,c,'_Kfn'
    yield 'unordered_set',59,85,'value_type'
    yield 'mutex',219,16,'unlock'
    yield '__msvc_iter_core.hpp',166,73,'value_type'


def fixtures():
    files=inputs()
    matrix=list(rules())
    sites=frozen()
    other={tuple(row['source']) for s in SUITES for row in json.loads((PROBE/('stl_'+s+'_cases.json')).read_bytes())}
    for site in sorted((sites.keys() | set(neighbours()))-other):
        f,l,c,w=site
        text(files[f],l,c,w)
        choices=[(kind,coords,note) for ff,name,ns,kind,coords,note in matrix
                 if f in ff and name==w and (not ns or l in ns)]
        if len(choices)!=1:raise ValueError((site,choices))
        kind,dests,note=choices[0]
        points=coordinates(files,w,dests)
        if bool(points)!=(kind in ('fixed','models')):raise ValueError(site)
        yield dict(source=list(site),expected=points,kind=kind,evidence=note)


def save():
    cases=list(fixtures())
    for label,positive in [('dispatch',True),('absent',False)]:
        group=[row for row in cases if bool(row['expected'])==positive]
        path=PROBE/('stl_'+label+'_cases.json')
        path.write_text('[\n  '+',\n  '.join(json.dumps(r,separators=(',',':')) for r in group)+'\n]\n',encoding='utf8')
    print(Counter(r['kind'] for r in cases))


if __name__=='__main__' and sys.argv[1:]==['freeze']:
    save()
