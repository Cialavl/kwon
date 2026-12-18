"""Temporary inventory cases with no compiler, build invocation or changes to user settings."""
from opencv_built import HOME
from cpp_build_inventory import lookup,Choice
from types import SimpleNamespace
from tempfile import TemporaryDirectory
from pathlib import Path
import json,os

def exercise():
    with TemporaryDirectory(dir=HOME) as folder:
        root=Path(folder)
        build=root/'build'
        build.mkdir()
        commands=build/'compile_commands.json'
        log=build/'build.log'
        ninja=build/'.ninja_log'
        cache=build/'CMakeCache.txt'
        cache.write_text(f'CMAKE_HOME_DIRECTORY:INTERNAL={root.as_posix()}\nCMAKE_BUILD_TYPE:STRING=Release\n')
        entries=[]
        lines=[]
        objs=[]
        for i,name in enumerate(('alpha','beta'),1):
            parent=root/(name+'.cpp')
            parent.write_text('#include "shared.hpp"\n')
            obj='CMakeFiles/'+name+'.dir/'+name+'.cpp.obj'
            (build/obj).parent.mkdir(parents=True)
            (build/obj).touch()
            entries.append(dict(file=str(parent),directory=str(build),output=obj,
                          arguments=['cl.exe','/DVALUE='+str(i),str(parent)]))
            objs.append('1\t2\t3\t'+obj+'\tdeadbeef\n')
            lines.append(f'[{i}/2] Building CXX object {obj}\nNote: including file:  {root / "shared.hpp"}\n')
        header=root/'shared.hpp'
        header.touch()
        other=root/'other'/'shared.hpp'
        other.parent.mkdir()
        other.touch()
        commands.write_text(json.dumps(entries))
        ninja.write_text(''.join(objs))
        def check(target='',config='Release',path=header):
            return lookup(SimpleNamespace(workspace=root,selection=(str(build),config,target)),path)
        assert check() is None
        log.write_text(lines[0])
        assert check() is None
        log.write_text(''.join(lines))
        assert isinstance(check(),Choice) and check().count==2
        assert check('alpha').source==root/'alpha.cpp'
        assert check('beta').source==root/'beta.cpp'
        assert check('other') is None and check(config='Debug') is None
        assert check(path=other)=='unobserved'
        log.write_text(''.join(lines).replace(str(header),str(other)))
        assert check()=='unobserved' and check(path=other).count==2
        stamp=log.stat().st_mtime_ns-1000000000
        os.utime(log,ns=(stamp,stamp))
        assert check() is None and check(path=other) is None
        print('Missing, partial, stale, changed, same-name, target and configuration checks passed.')

if __name__=='__main__':exercise()
