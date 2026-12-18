"""Build each unchanged example in isolation. Diagnostic examples are corpus data."""
from concurrent.futures import ThreadPoolExecutor,as_completed
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from time import perf_counter

from corpus import OUT,ROOT,read,samples,source,write
sys.path.insert(0,str(ROOT/'mkvoc_type_probe'))
from msvc_frontend import SDK,TOOLS


VC = TOOLS/'14.53.36930'
BIN = VC/'bin/Hostx64/x64'
CL = BIN/'cl.exe'
LINK = BIN/'link.exe'
LIB = SDK.parents[1]/'Lib'/SDK.name
FLAGS = ['/nologo','/std:c++23','/permissive-','/Zc:preprocessor','/utf-8',
         '/EHsc','/MD','/bigobj','/diagnostics:column','/c','/W0']
ENV = {k:v for k,v in os.environ.items()
       if k.upper() not in ('CL','_CL_','LINK','_LINK_','INCLUDE','LIB','LIBPATH','IFCPATH')}
ENV['INCLUDE'] = os.pathsep.join(map(str,[VC/'include',*(SDK/n for n in ('ucrt','shared','um','winrt','cppwinrt'))]))
ENV['LIB'] = os.pathsep.join(map(str,[VC/'lib/x64',LIB/'ucrt/x64',LIB/'um/x64']))
ENV['VSLANG'] = '1033'
NATIVE = OUT/'msvc'
PROFILE = sha256(repr((str(CL),CL.stat().st_mtime_ns,FLAGS,ENV['INCLUDE'])).encode()).hexdigest()


def command(key):
    return [str(CL),*FLAGS,'/Fo'+str(NATIVE/(key+'.obj')),str(source(key))]


def build_one(key,row):
    path = NATIVE/(key+'.json')
    obj = NATIVE/(key+'.obj')
    data = source(key).read_bytes()
    if sha256(data).hexdigest()!=row['sha256']:
        raise ValueError(f'Local example changed: {key}')
    if path.is_file():
        prior = read(path)
        if prior['profile']==PROFILE and prior['sha256']==row['sha256'] and (
                (prior['status']=='rejected' and '\ufffd' not in prior['log']) or
                (obj.is_file() and prior['status']=='compiled')):
            return prior['status'],True
    if re.search(rb'(?im)^\s*#\s*pragma\s+(comment|include_alias)|^\s*#\s*include\s*["<](?:[\\/.]|[A-Za-z]:)',data):
        status,log = 'review','Nonlocal path or linker directive'
    else:
        proc = subprocess.run(command(key),cwd=NATIVE,env=ENV,stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=120,
                              creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            log = proc.stdout.decode('utf8')
        except UnicodeError:
            log = proc.stdout.decode('mbcs','replace')
        if not proc.returncode and obj.is_file():
            status = 'compiled'
        elif re.search(r'\b(?:C1001|C1060|C1083: Cannot open compiler generated file|D\d{4})\b',log) or not re.search(r'\bC\d{4}\b',log):
            raise RuntimeError(f'Compiler problem in {key}: {log[:500]}')
        else:
            status = 'rejected'
    write(path,dict(profile=PROFILE,sha256=row['sha256'],status=status,log=log[:5000]))
    return status,False


def compile_corpus(jobs=12):
    from collections import Counter
    NATIVE.mkdir(parents=True,exist_ok=True)
    rows = samples()
    write(OUT/'compile_commands.json',[dict(directory=str(NATIVE),file=str(source(k)),
                                             arguments=command(k)) for k in rows])
    start = perf_counter()
    counts = Counter()
    cached = 0
    results = {}
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        tasks = {pool.submit(build_one,k,v):k for k,v in rows.items()}
        for i,task in enumerate(as_completed(tasks),1):
            try:
                status,hit = task.result()
            except Exception:
                for f in tasks:
                    f.cancel()
                raise
            counts[status] += 1
            results[tasks[task]] = status
            cached += hit
            if i%250==0 or i==len(tasks):
                print('MSVC',i,dict(counts),'reused',cached,round(perf_counter()-start,1),'s',flush=True)
    write(OUT/'compile-summary.json',dict(profile=PROFILE,tool=str(CL),flags=FLAGS,counts=counts,
                                         results=dict(sorted(results.items()))))


if __name__=='__main__':
    compile_corpus()
