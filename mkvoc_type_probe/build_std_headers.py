"""Create a source-only SDK view with MSVC headers instead of Clang's overlays."""
from collections import defaultdict
import json
from pathlib import Path

from cpp_clang_api import CACHE,runtime
from cpp_index_events import visit
from msvc_frontend import SDK,TOOLS

FOLDER = CACHE/'sdk'
HEADER = FOLDER/'standard.hpp'
PCH = FOLDER/'standard.pp.pch'
MANIFEST = FOLDER/'inputs.json'
EVENTS = FOLDER/'events.json'


def arguments(options):
    # No project include directories or implicit LLVM replacements.
    return tuple(a for a in options if not a.startswith('-I') or
                 Path(a[2:]).is_relative_to(TOOLS) or Path(a[2:]).is_relative_to(SDK))+('-nobuiltininc',)


def index_events():
    """Preserve compiler index events that have no point cursor in a PCH."""
    stamp = PCH.stat().st_mtime_ns
    if EVENTS.exists() and json.loads(EVENTS.read_bytes())['pch']==stamp:
        return
    _,ci,index = runtime()
    tu = index.read(str(PCH))
    files = {}
    table = defaultdict(set)
    def record(loc,word,entity):
        target = entity.location
        if not target.file or not loc.file or entity.spelling!=word:
            return
        origin = files.setdefault(str(loc.file),len(files))
        dest = files.setdefault(str(target.file),len(files))
        if (origin,loc.line,loc.column)!=(dest,target.line,target.column):
            table[origin,loc.line,loc.column,word].add((dest,target.line,target.column))
    visit(tu,record)
    records = [[*key,sorted(value)] for key,value in sorted(table.items())]
    tmp = EVENTS.with_suffix('.tmp.json')
    tmp.write_text(json.dumps(dict(pch=stamp,files=list(files),records=records)),encoding='utf8')
    tmp.replace(EVENTS)
    print('Saved',len(records),'source bindings from the SDK index')


def prepare():
    args = arguments(json.loads((CACHE/'interfaces/options.json').read_bytes()))
    vc = next(Path(a[2:]) for a in args if a.startswith('-I') and Path(a[2:]).is_relative_to(TOOLS))
    std = vc.parent/'modules/std.ixx'
    includes = [line for line in std.read_text().splitlines() if line.startswith('#include <')]
    # MSVC implicitly introduces intrin0. Complete the module's header list
    # with the compatibility/CRT headers listed by the installed toolset.
    code = '\n'.join(['#include <intrin0.h>',*includes,'#include <__msvc_all_public_headers.hpp>',''])
    FOLDER.mkdir(exist_ok=True)
    if PCH.is_file() and MANIFEST.is_file() and HEADER.is_file() and HEADER.read_text()==code:
        prior = json.loads(MANIFEST.read_bytes())
        if tuple(prior['args'])==args and all(Path(p).is_file() and Path(p).stat().st_mtime_ns==stamp
                                             for p,stamp in prior['inputs'].items()):
            print('Reusing',PCH)
            return
    HEADER.write_text(code,encoding='utf8')
    _,ci,idx = runtime()
    tu = idx.parse(str(HEADER),args=['-x','c++-header',*args[2:]],options=16|1)
    errors = [str(d) for d in tu.diagnostics if d.severity>=ci.Diagnostic.Error]
    if errors:
        raise RuntimeError(errors[:4])
    paths = {Path(str(item.include)) for item in tu.get_includes()}
    info = dict(args=args,inputs={str(p):p.stat().st_mtime_ns for p in sorted(paths)})
    tmp = PCH.with_suffix('.tmp.pch')
    tu.save(str(tmp))
    tmp.replace(PCH)
    MANIFEST.write_text(json.dumps(info,indent=2),encoding='utf8')
    print('Indexed',len(paths),'SDK headers',PCH)


if __name__=='__main__':
    prepare()
    index_events()
