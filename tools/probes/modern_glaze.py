"""Fixed Kwon blind test on Glaze 9.1.0. Static analysis only."""
from collections import Counter,defaultdict
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
import json
import subprocess
import sys
import time

import modern_meta_reference as meta
from modern_frontends import run_msvc,VC,CL
from modern_sbr import anchors,decode
from standard_matrix import fingerprint,read,write,modern,Parser,Project

BASE = Path(__file__).resolve().parents[1]/'build/glaze23'
ROOT = Path('C:/Cpp_Libs/llvm/glaze-43b175e7446862b84ed07b2e5f5138433777680e')
PIN = 'ff25867af69e14038a299d33dad50013e48c647172b5b24a877a9728cc6fff24'
FILES = sorted([*(f for d in ('reflection','json_reflection_test','tuple_test','key_transformers_test')
                  for f in (ROOT/'tests'/d).glob('*.cpp')),
                *(ROOT/'tests/json_test'/f for f in ('generic_test.cpp','indexed_rename_key_test.cpp',
                                                     'non_aggregate_reflection_test.cpp'))])
HEADERS = sorted(f for f in (ROOT/'include').rglob('*') if f.suffix in ('.h','.hpp'))
PROFILE = ['/I'+str(ROOT/d) for d in ('include','tests')]+['/Zc:lambda','/GR-']
# Reuse the previous Clang coordinate reader inside this benchmark process.
meta.ROOT = ROOT
meta.FILES = FILES+[f for f in HEADERS if f.suffix=='.h']


def rel(f):
    return f.relative_to(ROOT).as_posix()


def snapshot():
    return {rel(f):sha256(f.read_bytes()).hexdigest() for f in FILES+HEADERS+[ROOT/'tests/ut/ut.hpp']}


def prepare():
    BASE.mkdir(parents=True,exist_ok=True)
    version = fingerprint()
    if version['sha256']!=PIN or len(FILES)!=9:
        raise ValueError('Different Kwon backend or corpus')
    manifest = dict(version=version,files=snapshot(),inputs=list(map(rel,FILES)),
                    score='cross-file, project headers and nine TUs, without vendor UT, union, exact single target')
    dest = BASE/'manifest.json'
    if dest.exists() and read(dest)!=manifest:
        raise ValueError('Input drift')
    if dest.exists() and (BASE/'compile_commands.json').is_file():
        return
    write(dest,manifest)
    config = [dict(directory=str(ROOT),file=str(p),
                   arguments=[str(CL),'/std:c++23','/Zc:preprocessor','/permissive-','/EHsc',*PROFILE,str(p)])
              for p in FILES+HEADERS]
    write(BASE/'compile_commands.json',config)
    print('Source lines',sum(len(p.read_bytes().splitlines()) for p in FILES),flush=True)


def msvc(path):
    out = BASE/path.stem
    result = run_msvc(path,mode=23,out=out,profile=PROFILE)
    rows = set()
    error = None
    if not result['status']:
        try:
            _,decls,refs = decode((out/'msvc.sbr').read_bytes(),path,root=ROOT,headers=True)
            for f,line,key in refs:
                for target,at,name,kind,generated in decls.get(key,()):
                    if f==target:
                        continue
                    src,dst = anchors(f,ROOT).get((line,name),()),anchors(target,ROOT).get((at,name),())
                    if len(src)==len(dst)==1:
                        rows.add((f,line,src[0],name,target,at,dst[0],kind,generated))
        except (ValueError,IndexError) as exc:
            error = str(exc)
    write(out/'sbr.json',dict(status=result['status'],error=error,rows=sorted(rows)))
    print('msvc',path.stem,result['status'],len(rows),error,result['diagnostics'][:210] if result['status'] else '',flush=True)


def clang(path):
    out = BASE/path.stem
    out.mkdir(exist_ok=True)
    cmd = ['clang.exe','-x','c++','-std=c++23','-fno-rtti','-isystem',str(VC/'include'),
           '-I'+str(ROOT/'include'),'-I'+str(ROOT/'tests'),'-fsyntax-only','-w',
           '-fno-color-diagnostics','-Xclang','-ast-dump',str(path)]
    log = out/'clang.json'
    if log.exists() and read(log)['command']==cmd:
        return
    decls,functions = set(),set()
    started = time.monotonic()
    with (out/'clang.log').open('wb') as errors, subprocess.Popen(cmd,cwd=out,stdout=subprocess.PIPE,stderr=errors) as proc:
        rows = [r for r in meta.extract(proc.stdout,decls,functions) if r[0]!=r[4]]
        status = proc.wait()
    write(log,dict(command=cmd,status=status,seconds=round(time.monotonic()-started,2),rows=rows if not status else [],
                   declarations=sorted(decls) if not status else [],functions=sorted(functions) if not status else []))
    print('clang',path.stem,status,len(rows),round(time.monotonic()-started,1),flush=True)


if __name__=='__main__':
    prepare()
    if sys.argv[1]=='msvc':
        with ThreadPoolExecutor(2) as pool:
            list(pool.map(msvc,FILES))
    elif sys.argv[1]=='clang':
        for f in FILES[int(sys.argv[2])::int(sys.argv[3])]:
            clang(f)
