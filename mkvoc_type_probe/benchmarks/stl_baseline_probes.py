"""Independent compiler checks of the changed SDK preconditions and overloads."""
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from stl_baseline import FIXTURE, ROOT, PROBE
from stl_physical import REPORT, inputs, lines
from stl_reference import runtime, profile

STORAGE = ('char','signed char','unsigned char','wchar_t','short','unsigned short',
           'int','unsigned int','long','unsigned long','long long','unsigned long long')
STREAM = {262:'unsigned long',362:'long long',380:'unsigned long long',398:'double',
          434:'long double',452:'const void*'}
SOURCE = """#include <intrin0.h>
#include <__msvc_all_public_headers.hpp>
#include <safeint.h>
namespace checks {
using namespace msl::utilities;
static_assert(!details::NumericType<bool>::isInt);
struct Unsupported {};
static_assert(!details::NumericType<Unsupported>::isInt);
template<class T> void instantiate() {
    using U = std::conditional_t<std::is_same_v<T, int>, short, int>;
    T exact{};
    U other{};
    SafeInt<U> wrapped(other);
    SafeInt<T> a, b(exact), c(false), d(wrapped), e(other);
}
"""


def source():
    src = SOURCE.splitlines()
    queries = {}
    for ty in STORAGE:
        src.append('template void instantiate<'+ty+'>();')
        src.append('static_assert(details::NumericType<'+ty+'>::isInt);')
        queries[len(src)] = ('isInt',ty)
    for ch in ('char','wchar_t'):
        src.append(f'void put_check(const std::num_put<{ch}>& facet, std::ostreambuf_iterator<{ch}> dest, std::ios_base& io) {{')
        for line,ty in STREAM.items():
            src.append('    facet.put(dest, io, '+ch+'{}, static_cast<'+ty+'>(0));')
            queries[len(src)] = ('put',line)
        src.append('}')
    src.extend(['}', ''])
    return src, queries


def verify(name):
    folder = REPORT/name/'compiler-recheck'
    folder.mkdir(parents=True,exist_ok=True)
    files = inputs()
    src,queries = source()
    code = '\n'.join(src)
    cl = Path(json.loads((ROOT/'msvc.json').read_bytes())['compiler'])
    if cl.parents[3]/'include'!=files['xmemory'].parent:
        raise ValueError('Unexpected MSVC toolchain')
    sdk = files['safeint.h'].parent.parent
    env = {k:v for k,v in os.environ.items() if k.upper() not in ('CL','_CL_','IFCPATH','INCLUDE')}
    env['INCLUDE'] = os.pathsep.join(map(str,[files['xmemory'].parent,
        *(sdk/h for h in ('ucrt','shared','um','winrt','cppwinrt'))]))
    path = folder/'overloads.cpp'
    path.write_text(code,encoding='utf8')
    for flags in (['/MT','/DNDEBUG'],['/MTd','/D_DEBUG']):
        cmd = [cl,'/nologo','/Zs','/std:c++23','/permissive-','/EHsc','/utf-8','/Zc:preprocessor',
               '/DNOMINMAX','/D_CRT_SECURE_NO_WARNINGS',*flags,path]
        proc = subprocess.run(cmd,cwd=folder,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
        (folder/(flags[0][1:]+'.log')).write_bytes(proc.stdout)
        if proc.returncode:raise ValueError(proc.stdout.decode('utf8','replace')[-1400:])
    _,ci,_ = runtime()
    tu,errors = profile(code)
    if errors:raise ValueError(errors[:4])
    evidence = []
    cases = json.loads(FIXTURE.read_bytes())
    for i,(word,key) in queries.items():
        col = src[i-1].index(word)+1
        ref = ci.Cursor.from_location(tu,tu.get_location(str(ROOT/'all.cpp'),(i,col))).referenced
        if not ref or ref.spelling!=word:raise ValueError((i,word))
        p = Path(str(ref.location.file))
        target = [p.name,ref.location.line,ref.location.column]
        if p!=files[p.name]:raise ValueError(p)
        if word=='put':
            match = [r['expected'] for r in cases if r['source'][1]==key and r['source'][3]=='put']
            if match!=[[target]]:raise ValueError(('Overload mismatch',key,target))
        evidence.append(dict(word=word,argument=key,target=target,line=i))
    points = sorted(r['target'] for r in evidence if r['word']=='isInt')
    storage = [r for r in cases if r['source'][3]=='isInt']
    if len(storage)!=5 or any(r['expected']!=points for r in storage):
        raise ValueError('Wrong precondition targets')
    result = dict(name=name,msvc=str(cl),profiles=['MT','MTd'],storage_types=len(STORAGE),constructors=5,
                  fixture=sha256(FIXTURE.read_bytes()).hexdigest(),source=sha256(path.read_bytes()).hexdigest(),
                  clang_declarations=evidence)
    (folder/'result.json').write_text(json.dumps(result,indent=2),encoding='utf8')
    print('MSVC /Zs MT and MTd, storage types',len(STORAGE),'constructor forms',5,'Clang references',len(evidence))


if __name__=='__main__':
    if not re.fullmatch(r'[A-Za-z0-9][\w.-]{0,79}',sys.argv[1]):raise ValueError('Invalid name')
    verify(sys.argv[1])
