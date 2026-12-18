"""Offline specialization bindings, including instantiated bodies absent from CIndex walks."""
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
import hashlib
import json
from pathlib import Path
import subprocess

from build_std_headers import HEADER,FOLDER,MANIFEST,PCH
from build_std_instances import SAMPLE
from build_std_paths import SOURCES,OPERATIONS,EXTENDED,PROFILES,generate as specialize
from cpp_clang_api import LLVM
from cpp_instantiated import extract

INDEX = FOLDER/'trees.json'
CHECKED = FOLDER/'checked-bodies.json'
EXTRA_TYPES = FOLDER/'additional-types.json'
EXTRA_BODIES = FOLDER/'additional-bodies.json'
EXTRA_CHECKED = FOLDER/'additional-checked.json'
COMPILER = LLVM/'bin/clang.exe'


def compile_tree(task):
    path,folder,flags = task
    inputs = MANIFEST.read_bytes()
    manifest = json.loads(inputs)
    key = hashlib.sha256(inputs+path.read_bytes()+str((COMPILER.stat().st_mtime_ns,flags)).encode()+
                         Path(__file__).with_name('cpp_instantiated.py').read_bytes()).hexdigest()
    part = folder/(path.stem+'.json')
    if part.is_file() and json.loads(part.read_bytes())['key']==key:
        return part
    allowed = set(map(Path,manifest['inputs']))
    cmd = [str(COMPILER),*manifest['args'],*flags,'-fsyntax-only','-Xclang','-ast-dump',
           '-fno-color-diagnostics',str(path)]
    with (folder/(path.stem+'.log')).open('wb') as log:
        with subprocess.Popen(cmd,cwd=folder,stdout=subprocess.PIPE,stderr=log,bufsize=1024*1024) as child:
            points = extract(child.stdout,allowed)
            if child.wait():
                raise subprocess.CalledProcessError(child.returncode,cmd)
    rows = [[str(p),l,c,w,[(str(j),a,b)for j,a,b in sorted(h)]]
            for (p,l,c,w),h in sorted(points.items())]
    tmp = part.with_suffix('.tmp')
    tmp.write_text(json.dumps(dict(key=key,rows=rows)),encoding='utf8')
    tmp.replace(part)
    print(path.name,len(rows),flush=True)
    return part


def generate(files,folder,output,flags=()):
    folder.mkdir(exist_ok=True,parents=True)
    stamp = PCH.stat().st_mtime_ns
    data = defaultdict(set)
    with ProcessPoolExecutor(max_workers=2) as pool:
        for part in pool.map(compile_tree,[(f,folder,flags) for f in files]):
            for p,l,c,w,h in json.loads(part.read_bytes())['rows']:
                data[p,l,c,w].update(map(tuple,h))
    if stamp!=PCH.stat().st_mtime_ns:
        raise RuntimeError('Changed SDK')
    tmp = output.with_suffix('.tmp')
    tmp.write_text(json.dumps(dict(pch=stamp,rows=[[*s,sorted(h)]for s,h in sorted(data.items())])),encoding='utf8')
    tmp.replace(output)
    print(output,len(data),flush=True)


def prepare():
    folder = FOLDER/'bodies'
    folder.mkdir(exist_ok=True,parents=True)
    # Keep the indexing sources separate from all evaluation units.
    include = ('#define KWON_SDK_PREAMBLE\n#include "'+HEADER.as_posix()+'"\n'
               'using KwonElement = unsigned long;\nusing KwonChar = wchar_t;\n')
    cases = []
    for name in ('containers_inst.cpp',*SOURCES,*OPERATIONS,*EXTENDED):
        case = folder/name
        source = include+SAMPLE.with_name(name).read_text(encoding='utf8')
        if not case.exists() or case.read_text(encoding='utf8')!=source:
            case.write_text(source,encoding='utf8')
        cases.append(case)
    generate([case for case in cases if case.name not in EXTENDED],folder,INDEX)
    generate([case for case in cases if case.name in ('containers_inst.cpp',*OPERATIONS)],
             folder/'checked',CHECKED,('-UNDEBUG','-D_DEBUG','-D_ENABLE_STL_INTERNAL_CHECK=1'))
    specialize(PROFILES,folder/'types',EXTRA_TYPES,samples=EXTENDED)
    generate([case for case in cases if case.name in EXTENDED],folder,EXTRA_BODIES)
    generate([case for case in cases if case.name in EXTENDED],folder/'checked',EXTRA_CHECKED,
             ('-UNDEBUG','-D_DEBUG','-D_ENABLE_STL_INTERNAL_CHECK=1'))


if __name__=='__main__':
    prepare()
