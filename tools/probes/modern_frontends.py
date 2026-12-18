"""Static-only front-end runs on the pinned Microsoft STL ranges tests."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from time import monotonic

from msvc_frontend import SDK,TOOLS

ROOT = Path(__file__).resolve().parents[1]/'build/modern_cpp_compare'
STD = Path('C:/Cpp_Libs/llvm/STL-vs-2022-17.14/tests/std')
VC = TOOLS/'14.53.36930'
CL = VC/'bin/Hostx64/x64/cl.exe'
FILES = sorted(p for p in (STD/'tests').glob('P*_views_*/test.cpp') if '_death' not in p.parent.name)
EXTRA = sorted(p for p in (STD/'tests').glob('P*/test*.cpp')
               if p.name in ('test.cpp','test.compile.pass.cpp')
               and '_views_' not in p.parent.name and '_death' not in p.parent.name
               and (p.parent.name.startswith('P2278R4_') or
                    p.parent.name.startswith('P0896R4_') and 'iterator' in p.parent.name))


def selected():
    return EXTRA if '--extra' in sys.argv else FILES


def standard(path):
    return 20 if path.parent.name.startswith('P0896R4_') else 23


def flags(path):
    env = (path.parent/'env.lst').read_text(encoding='utf8')
    return ['-DTEST_FORWARD'] if '/DTEST_FORWARD' in env else []


def directory(path):
    return ROOT/'runs'/path.parent.name


def run_msvc(path,*,mode=None,out=None,profile=None):
    mode = mode or standard(path)
    out = out or directory(path)
    out.mkdir(parents=True,exist_ok=True)
    browse = out/'msvc.sbr'
    if profile is None:
        profile = ['/I'+str(STD/'include'),*flags(path)]
    command = [str(CL),'/nologo','/Zs','/TP','/diagnostics:column','/FC','/utf-8',
               '/EHsc','/permissive-','/Zc:preprocessor','/bigobj',f'/std:c++{mode}',
               *profile,'/FR'+str(browse),str(path)]
    env = {k:v for k,v in os.environ.items() if k.upper() not in ('CL','_CL_','INCLUDE','IFCPATH')}
    env['INCLUDE'] = os.pathsep.join(str(x) for x in
        (VC/'include',*(SDK/k for k in ('ucrt','shared','um','winrt','cppwinrt'))))
    env['VSLANG'] = '1033'
    log = out/'msvc.json'
    digest = sha256(path.read_bytes()).hexdigest()
    if log.is_file():
        old = json.loads(log.read_bytes())
        if old['digest']==digest and old['command']==command and (old['status'] or browse.is_file()):
            return old
    start = monotonic()
    job = subprocess.run(command,cwd=out,env=env,capture_output=True,timeout=360)
    report = dict(file=path.parent.name,standard=mode,command=command,digest=digest,
                  seconds=round(monotonic()-start,2),status=job.returncode,
                  bytes=browse.stat().st_size if browse.exists() else 0,
                  diagnostics=(job.stdout+job.stderr).decode('utf8','replace'))
    log.write_text(json.dumps(report,indent=2),encoding='utf8')
    return report


if __name__=='__main__':
    ROOT.mkdir(parents=True,exist_ok=True)
    assert len(FILES)==32 and len(EXTRA)==8
    profile = [dict(directory=str(ROOT),file=str(p),arguments=[str(CL),f'/std:c++{standard(p)}',
                '/I'+str(STD/'include'),*flags(p),str(p)]) for p in FILES+EXTRA]
    (ROOT/'compile_commands.json').write_text(json.dumps(profile),encoding='utf8')
    with ThreadPoolExecutor(2) as pool:
        for result in pool.map(run_msvc,selected()):
            print(result['file'],result['status'],result['bytes'],result['seconds'],flush=True)
