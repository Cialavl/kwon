"""Audit ordinary include contexts without using Kwon's umbrella header or index."""
from pathlib import Path

from build_std_trees import generate
from build_std_paths import SOURCES,OPERATIONS,EXTENDED,generate as specialize
from stl_native_browse import generate as browse
from msvc_browse import links
import json
from collections import defaultdict
from build_std_instances import SAMPLE
from stl_reference import OUT

ROOT = OUT/'instantiation'


def main():
    cases = [SAMPLE.with_name(n) for n in SOURCES+OPERATIONS+EXTENDED]
    integers = Path(__file__).with_name('stl_integer_audit.cpp')
    cases += [Path(__file__).with_name(name) for name in ('stl_classes.cpp','stl_variants.cpp')]
    cases.append(integers)
    generate(cases,ROOT/'bodies',ROOT/'trees.json')
    checked = Path(__file__).with_name('stl_checked.cpp')
    generate([checked,*(SAMPLE.with_name(n) for n in EXTENDED)],ROOT/'debug',ROOT/'checked.json',
             ('-UNDEBUG','-D_DEBUG','-D_ENABLE_STL_INTERNAL_CHECK=1'))
    audit = Path(__file__).with_name('stl_container_audit.cpp')
    generate([audit],ROOT/'annotated',ROOT/'annotated.json',
             ('-UNDEBUG','-D_DEBUG','-D_ENABLE_STL_INTERNAL_CHECK=1','-D_ANNOTATE_STL'))
    specialize([('long','wchar_t'),('unsigned long long','char')],ROOT/'types',ROOT/'paths.json',
               fresh=True,samples=OPERATIONS+EXTENDED)
    files = {Path(f['path']) for f in json.loads((OUT/'manifest.json').read_bytes())['files']}
    observations = defaultdict(set)
    data,_ = links(browse(integers,integers.stem,[]),files)
    for key,points in data.items():
        observations[key].update(points)
    for name in OPERATIONS+EXTENDED:
        data,_ = links(browse(SAMPLE.with_name(name),Path(name).stem,[]),files)
        for key,points in data.items():
            observations[key].update(points)
    data,_ = links(browse(checked,'checked',['/UNDEBUG','/D_DEBUG','/D_ENABLE_STL_INTERNAL_CHECK=1']),files)
    for key,points in data.items():
        observations[key].update(points)
    data,_ = links(browse(audit,'annotated',['/UNDEBUG','/D_DEBUG','/D_ANNOTATE_STL',
                                           '/D_ENABLE_STL_INTERNAL_CHECK=1']),files)
    for key,points in data.items():
        observations[key].update(points)
    rows = [[str(p),l,c,w,[(str(j),a,b) for j,a,b in sorted(points)]]
            for (p,l,c,w),points in sorted(observations.items())]
    (ROOT/'msvc.json').write_text(json.dumps(rows),encoding='utf8')


if __name__=='__main__':
    main()
