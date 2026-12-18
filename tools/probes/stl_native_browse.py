"""Independent, compile-only MSVC /FR and /E audit of the installed C++23 library."""
from collections import defaultdict,Counter
import json
from pathlib import Path
import re

from build_std_instances import SAMPLE
from msvc_browse import links
from build_std_native import emit
from stl_reference import VC,OUT,save

ROOT = OUT/'msbrowse'


def generate(path,name,options,*,preprocess=False):
    dest = ROOT/(name+('.i' if preprocess else '.sbr'))
    emit(VC,path,dest,options,preprocess=preprocess)
    return dest


def expanded(file,allowed):
    path = None
    line = 0
    rows = defaultdict(dict)
    for row in file.read_bytes().splitlines():
        match = re.match(rb'#line\s+(\d+)\s+"([^"]+)"',row)
        if match:
            line = int(match[1])-1
            path = Path(match[2].replace(b'\\\\',b'\\').decode('utf8','replace'))
        else:
            if row.strip() and path in allowed:
                rows[path][line] = row
            line += 1
    return rows


def main():
    ROOT.mkdir(parents=True,exist_ok=True)
    info = json.loads((OUT/'manifest.json').read_bytes())
    files = {Path(f['path']) for f in info['files']}
    if any(Path(f['path']).stat().st_mtime_ns!=f['time'] for f in info['files']):
        raise RuntimeError('Changed MSVC SDK')
    stats = {}
    bindings = defaultdict(set)
    for name,path in [('public',OUT/'all.cpp'),('dependent',SAMPLE.with_name('dependent.cpp')),
                      ('containers',SAMPLE),('families',SAMPLE.with_name('library_paths.cpp')),
                      ('policies',SAMPLE.with_name('policies.cpp')),
                      ('formatters',SAMPLE.with_name('formatters.cpp')),
                      ('storage',SAMPLE.with_name('storage.cpp'))]:
        source = generate(path,name,[])
        data,counts = links(source,files)
        stats[name] = dict(sites=len(data),counts=counts)
        for s,points in data.items():
            bindings[s].update(points)
        print(name,len(data),counts,flush=True)
    for name,args in [('public',[]),('checks',['/D_ENABLE_STL_INTERNAL_CHECK=1'])]:
        generate(OUT/'all.cpp',name,args,preprocess=True)
    rows = [[str(p),l,c,w,[(str(j),a,b)for j,a,b in sorted(hits)]]for (p,l,c,w),hits in sorted(bindings.items())]
    (ROOT/'native.json').write_text(json.dumps(rows),encoding='utf8')
    save(ROOT/'native-counts.json',dict(sites=len(rows),details=stats))


if __name__=='__main__':
    main()
