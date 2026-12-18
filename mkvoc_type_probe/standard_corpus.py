"""Prepare the same Microsoft STL template files under three C++ language modes."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path

import modern_clang
import modern_sbr
from modern_frontends import CL,STD,run_msvc

OUTPUT = Path(__file__).resolve().parents[1]/'build/standard_matrix'
MODES = (17,20,23)
# All non-death test.cpp files in the pinned snapshot with usual_matrix.lst,
# no additional /D option, templates and both _HAS_CXX20 and _HAS_CXX23 gates.
CASES = (
    'Dev10_445289_make_shared','Dev11_0000000_tuple_cat','Dev11_0823534_transparent_lookup',
    'GH_000431_equal_family','GH_001858_iostream_exception','GH_003022_substr_allocator',
    'GH_004930_char_traits_user_specialization','P1425R4_queue_stack_constructors',
    'VSO_0000000_type_traits',
)


def reference(mode,name):
    return OUTPUT/'reference'/str(mode)/name


def root(mode):
    return OUTPUT/'buffers'/str(mode)


def prepare(mode):
    config = []
    for name in CASES:
        path = STD/'tests'/name/'test.cpp'
        file = root(mode)/path.relative_to(STD)
        file.parent.mkdir(parents=True,exist_ok=True)
        if not file.exists():
            file.write_bytes(path.read_bytes())
        if file.read_bytes()!=path.read_bytes():
            raise ValueError(f'Source copy differs: {file}')
        out = reference(mode,name)
        config.append(dict(file=str(file),directory=str(file.parent),arguments=[
            str(CL),f'/std:c++{mode}','/I'+str(STD/'include'),str(file)]))
        ms = run_msvc(path,mode=mode,out=out)
        sbr = modern_sbr.analyze(path,out=out)
        clang = modern_clang.analyze(path,mode=mode,out=out)
        print(mode,name,'MSVC',ms['status'],sbr.get('error',len(sbr['rows'])),
              'Clang',clang['status'],len(clang['rows']),flush=True)
    (root(mode)/'compile_commands.json').write_text(json.dumps(config,indent=1),encoding='utf8')


if __name__=='__main__':
    with ThreadPoolExecutor(len(MODES)) as pool:
        list(pool.map(prepare,MODES))
