"""Probe the existence of compiler symbols before any header is included."""
from collections import Counter
import csv
import json
import re
import subprocess

from build_std_headers import MANIFEST
from build_std_trees import COMPILER
from stl_native_browse import generate
from stl_reference import OUT


def main():
    with (OUT/'round18/followup.csv').open(encoding='utf-8-sig') as f:
        rows = [r for r in csv.DictReader(f) if not r['current'] and r['origin'] in ('compiler_symbol','macro')]
    words = Counter(r['token'] for r in rows)
    assert all(re.fullmatch(r'[a-zA-Z_]\w*',w) for w in words)
    source = OUT/'instantiation'/'predefined.cpp'
    source.parent.mkdir(exist_ok=True,parents=True)
    source.write_text(''.join('#ifdef '+w+'\nKWON_MACRO_'+w+'\n#endif\n' for w in words),encoding='ascii')
    msvc = generate(source,'predefined',[],preprocess=True).read_bytes()
    args = json.loads(MANIFEST.read_bytes())['args']
    clang = subprocess.check_output([str(COMPILER),*args,'-E',str(source)],cwd=source.parent)
    totals = Counter()
    with source.with_suffix('.csv').open('w',encoding='utf-8-sig',newline='') as file:
        writer = csv.writer(file)
        writer.writerow(['token','queries','msvc','llvm','defined_by_flags'])
        for w,n in words.items():
            mark = ('KWON_MACRO_'+w).encode()
            enabled = tuple(bool(re.search(rb'(?m)^'+mark+rb'\s*$',text)) for text in (msvc,clang))
            totals[enabled] += n
            writer.writerow([w,n,*enabled,any(a.split('=')[0]=='-D'+w for a in args)])
    print(len(rows),len(words),totals)


if __name__=='__main__':
    main()
