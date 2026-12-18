"""Generate MSVC symbol evidence from standalone SDK translation units."""
from collections import defaultdict
from pathlib import Path
import hashlib
import json
import os
import subprocess

from build_std_headers import FOLDER,HEADER,PCH,MANIFEST
from build_std_instances import SAMPLE
from build_std_paths import SOURCES as PROBES,OPERATIONS,EXTENDED
from msvc_browse import links
from msvc_frontend import SDK,TOOLS

ROOT = FOLDER/'browse'
SOURCES = (*PROBES,'containers_inst.cpp',*OPERATIONS,*EXTENDED)
INDEX = FOLDER/'native.json'
OPTIONS = ['/nologo','/TP','/std:c++23','/EHsc','/MT','/utf-8','/Zc:preprocessor',
           '/permissive-','/DNOMINMAX','/DNDEBUG','/D_CRT_SECURE_NO_WARNINGS']


def emit(vc,source,dest,flags=(),*,preprocess=False):
    env = {k:v for k,v in os.environ.items() if k.upper() not in ('CL','_CL_','INCLUDE','IFCPATH')}
    env['INCLUDE'] = os.pathsep.join(map(str,[vc,*(SDK/sub for sub in ('ucrt','shared','um','winrt','cppwinrt'))]))
    cl = vc.parent/'bin/Hostx64/x64/cl.exe'
    args = ['/E'] if preprocess else ['/Zs','/FR'+str(dest)]
    cmd = [str(cl),*OPTIONS,*flags,*args,str(source)]
    key = hashlib.sha256(source.read_bytes()+MANIFEST.read_bytes()+str(cmd).encode()).hexdigest()
    meta = dest.with_suffix(dest.suffix+'.stamp')
    if dest.is_file() and meta.is_file() and meta.read_text()==key:
        return
    # cl can truncate its output before reporting an error. Never reuse
    # such a stream if the source is later changed back to its prior state.
    meta.write_text('pending')
    r = subprocess.run(cmd,env=env,cwd=dest.parent,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    dest.with_suffix(dest.suffix+'.log').write_bytes(r.stderr+(b'' if preprocess else r.stdout))
    if r.returncode:
        messages = (r.stderr+r.stdout).decode('utf8','replace').splitlines()
        errors = [line for line in messages if 'error C' in line]
        raise RuntimeError('\n'.join(errors[:5] or messages[-8:]))
    if preprocess:
        dest.write_bytes(r.stdout)
    meta.write_text(key)


def prepare():
    ROOT.mkdir(exist_ok=True,parents=True)
    manifest = json.loads(MANIFEST.read_bytes())
    allowed = set(map(Path,manifest['inputs']))
    vc = next(p.parent for p in allowed if p.is_relative_to(TOOLS) and p.name=='vector')
    revision = PCH.stat().st_mtime_ns
    cache = hashlib.sha256(Path(__file__).read_bytes()+Path(__file__).with_name('msvc_browse.py').read_bytes()+
                           b''.join(SAMPLE.with_name(n).read_bytes() for n in SOURCES)).hexdigest()
    if INDEX.exists():
        saved = json.loads(INDEX.read_bytes())
        if saved['pch']==revision and saved['key']==cache:
            return
    records = defaultdict(set)
    supplemental = defaultdict(set)
    for name in SOURCES:
        cpp = ROOT/name
        code = ('#define KWON_SDK_PREAMBLE\n#include "'+HEADER.as_posix()+'"\n'
                'using KwonElement = unsigned long;\nusing KwonChar = wchar_t;\n'
                +SAMPLE.with_name(name).read_text(encoding='utf8'))
        cpp.write_text(code,encoding='utf8')
        dest = cpp.with_suffix('.sbr')
        emit(vc,cpp,dest)
        data,counts = links(dest,allowed)
        if name in OPERATIONS:
            checked = cpp.with_suffix('.checked.sbr')
            emit(vc,cpp,checked,['/UNDEBUG','/D_DEBUG','/D_ENABLE_STL_INTERNAL_CHECK=1'])
            extra,_ = links(checked,allowed)
            for site,points in extra.items():
                if site not in data:
                    data[site] = points
        for s,points in data.items():
            (supplemental if name in EXTENDED else records)[s].update(points)
        print(name,len(data),flush=True)
    for site,points in supplemental.items():
        if site not in records and len(points)==1:
            records[site] = points
    rows = [[str(p),l,c,w,[(str(j),a,b)for j,a,b in sorted(points)]]
            for (p,l,c,w),points in sorted(records.items())]
    tmp = INDEX.with_suffix('.tmp')
    tmp.write_text(json.dumps(dict(pch=revision,key=cache,rows=rows)),encoding='utf8')
    tmp.replace(INDEX)


if __name__=='__main__':
    prepare()
