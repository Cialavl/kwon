"""Independently check erased tokens and the external fancy pointer requirement."""
import json
import os
import re
from hashlib import sha256
from pathlib import Path
import subprocess
import sys

from stl_physical import inputs, lines, ROOT, SYMBOLS
from stl_dispatch import PROBE,fixtures
from stl_coverage import HISTORY

POINTERS = """#include <memory>
namespace verification {
struct First {
    using element_type = int;
    int tag;
    static constexpr First pointer_to(int&) noexcept { return {17}; }
};
struct Second {
    using element_type = int;
    int tag;
    static constexpr Second pointer_to(int&) noexcept { return {53}; }
};
constexpr bool check() {
    int value{};
    return std::pointer_traits<First>::pointer_to(value).tag == 17
        && std::pointer_traits<Second>::pointer_to(value).tag == 53
        && std::pointer_traits<int*>::pointer_to(value) == &value;
}
static_assert(check());
}
"""


def verify(name):
    folder=HISTORY/'reports'/'msvc-stl-cxx23'/name/'no-target'
    folder.mkdir(parents=True,exist_ok=True)
    paths=inputs()
    decl=json.loads((SYMBOLS/'decl.json').read_bytes())
    msvc=json.loads((ROOT/'msvc.json').read_bytes())
    cl=Path(msvc['compiler'])
    if cl.parents[3]/'include'!=paths['xutility'].parent:raise ValueError('Unexpected toolset')
    sdk=paths['conio.h'].parent.parent
    env={k:v for k,v in os.environ.items() if k.upper() not in ('CL','_CL_','INCLUDE','IFCPATH')}
    env['INCLUDE']=os.pathsep.join(map(str,[paths['xutility'].parent,*(sdk/s for s in ('ucrt','shared','um','winrt','cppwinrt'))]))
    flags=[cl,'/nologo','/std:c++23','/Zc:preprocessor','/utf-8','/EHsc','/MT','/DNDEBUG',
           '/D_CRT_SECURE_NO_WARNINGS','/DNOMINMAX','/permissive-','/TP']
    def compile_text(file,source,mode):
        (folder/file).write_text(source,encoding='utf8')
        proc=subprocess.run([*flags,mode,file],env=env,cwd=folder,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        (folder/(file+'.log')).write_bytes(proc.stderr)
        if proc.returncode:raise RuntimeError((proc.stdout+proc.stderr).decode('utf8','replace')[-1600:])
        return proc.stdout.decode('utf8','replace')

    cases=[r for r in fixtures() if not r['expected']]
    if cases!=json.loads((PROBE/'stl_absent_cases.json').read_bytes()):
        raise ValueError('Stale negative fixtures')
    source=['#include <sal.h>','#include <conio.h>','#include <tchar.h>']
    for n,row in enumerate(cases):
        if row['kind']!='absent':continue
        header,line,_,_=row['source']
        source.extend([f'KWON_OPEN_{n}',lines(paths[header])[line-1],f'KWON_CLOSE_{n}'])
    expanded=compile_text('erased.cpp','\n'.join(source)+'\n','/EP')
    checks=[]
    for n,row in enumerate(cases):
        header,line,col,word=row['source']
        if row['kind']=='absent':
            match=re.search(rf'\bKWON_OPEN_{n}\b(.*?)\bKWON_CLOSE_{n}\b',expanded,re.S)
            if not match:raise ValueError(row['source'])
            value=match[1].strip()
            tokens=re.sub(r'"(?:\\.|[^"\\])*"','',value)
            if re.search(r'\b'+re.escape(word)+r'\b',tokens):raise ValueError(value)
            if header=='conio.h' and (decl.get(word) or '"_cgets"' not in value):raise ValueError(value)
            if header=='sal.h' and value:raise ValueError(value)
            if header=='tchar.h' and ('__DECLARE' in lines(paths[header])[line-1])!=bool(value):raise ValueError(value)
            checks.append(dict(source=row['source'],expanded=value))
        else:
            found={(f,l,k,owner) for f,l,c,k,owner,*_ in decl.get(word,())}
            if found!={('xutility',692,'CXX_METHOD','_Ptr_traits_base'),('xutility',723,'CXX_METHOD','pointer_traits')}:
                raise ValueError(found)
            if '_Ty::pointer_to(_Val)' not in lines(paths[header])[line-1]:raise ValueError(row)
            out=compile_text('pointers.cpp',POINTERS,'/Zs')
            (folder/'pointers.log').write_text(out,encoding='utf8')
            checks.append(dict(source=row['source'],declarations=sorted(found),msvc_static_assert=True))
    result=dict(run=name,compiler=str(cl),headers=sha256((ROOT/'manifest.json').read_bytes()).hexdigest(),
                fixtures=sha256((PROBE/'stl_absent_cases.json').read_bytes()).hexdigest(),checks=checks)
    (folder/'evidence.json').write_text(json.dumps(result,indent=2),encoding='utf8')
    print('MSVC preprocessing and receiver checks:',len(checks))


if __name__=='__main__':
    if not re.fullmatch(r'[A-Za-z0-9][\w.-]{0,79}',sys.argv[1]):raise ValueError('Invalid run name')
    verify(sys.argv[1])
