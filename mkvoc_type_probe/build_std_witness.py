"""Collect source evidence for concrete library instantiations, including divergent bindings."""
from collections import defaultdict
import hashlib
import json
from pathlib import Path

from build_std_headers import PCH
from build_std_instances import witness,SAMPLE
from cpp_sdk_types import text

EXTRA = SAMPLE.with_name('dependent.cpp')
INDEX = PCH.with_name('witness.json')


def collect(cases,*,fresh=None):
    found = defaultdict(set)
    for element,char in cases:
        data = witness(element,char,fresh=fresh,sample=EXTRA)
        for k,points in data.items():
            found[k].update(points)
        print(element,char,len(data),flush=True)
    return found


def point(p,l,c):
    row = text(p)[l-1]
    return str(p),l-1,len(row.encode()[:c-1].decode().encode('utf-16-le'))//2


def export(found):
    return [[*point(p,l,c),w,[point(*pt)for pt in sorted(hs)]] for (p,l,c,w),hs in sorted(found.items())]


def main():
    revision = PCH.stat().st_mtime_ns
    key = hashlib.sha256(EXTRA.read_bytes()+Path(__file__).read_bytes()+Path(__file__).with_name('build_std_instances.py').read_bytes()).hexdigest()
    if INDEX.is_file():
        old = json.loads(INDEX.read_bytes())
        if (old['pch'],old['digest'])==(revision,key):
            return
    data = collect([('int','char'),('unsigned long','wchar_t')])
    tmp = INDEX.with_suffix('.tmp')
    tmp.write_text(json.dumps(dict(pch=revision,digest=key,rows=export(data))),encoding='utf8')
    tmp.replace(INDEX)


if __name__=='__main__':
    main()
