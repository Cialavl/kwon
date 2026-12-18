"""Record the native MSVC include inventory and syntax-check the SDK inputs."""
import json
import os
from pathlib import Path
import re
import subprocess

from msvc_frontend import SDK
from stl_reference import VC,OUT,save
from build_std_instances import SAMPLE
from build_sdk_models import generate, RELEASE, SOURCE
from build_std_paths import OPERATIONS,EXTENDED


def main():
    env = {k:v for k,v in os.environ.items() if k.upper() not in ('CL','_CL_','INCLUDE','IFCPATH')}
    env['INCLUDE'] = os.pathsep.join(map(str,[VC,*(SDK/name for name in ('ucrt','shared','um','winrt','cppwinrt'))]))
    cl = VC.parent/'bin/Hostx64/x64/cl.exe'
    result = subprocess.run([cl,'/nologo','/Zs','/TP','/std:c++23','/EHsc','/MT','/utf-8',
                             '/Zc:preprocessor','/permissive-','/FC','/showIncludes','/DNOMINMAX',
                             '/DNDEBUG','/D_CRT_SECURE_NO_WARNINGS',OUT/'all.cpp',SAMPLE,
                             SAMPLE.with_name('dependent.cpp'),SAMPLE.with_name('library_paths.cpp'),
                             SAMPLE.with_name('policies.cpp'),SAMPLE.with_name('formatters.cpp'),
                             SAMPLE.with_name('storage.cpp'),*(SAMPLE.with_name(x) for x in OPERATIONS+EXTENDED)],
                            cwd=OUT,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
    generate()
    for path,flag in ((RELEASE,'/MT'),(SOURCE,'/MTd')):
        checked = subprocess.run([cl,'/nologo','/Zs','/TP','/std:c++23','/EHsc',flag,'/utf-8','/Zc:preprocessor',
                                  '/permissive-','/FC','/DNOMINMAX','/D_CRT_SECURE_NO_WARNINGS',path],
                                 cwd=OUT,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
        path.with_suffix('.log').write_bytes(checked.stdout)
        checked.check_returncode()
    log = result.stdout.decode('utf8','replace')
    (OUT/'msvc.log').write_bytes(result.stdout)
    result.check_returncode()
    # /FC also emits absolute paths in diagnostics. Restrict the inventory
    # to the two localized prefix fields of /showIncludes.
    included = {Path(x) for x in re.findall(r'(?m)^[^:\\\r\n]+:[ \t]+[^:\\\r\n]+:[ \t]+([A-Za-z]:\\[^\r\n]+)',log)}
    warnings = sorted(set(re.findall(r'\bwarning (C\d+):',log)))
    manifest = json.loads((OUT/'manifest.json').read_bytes())
    files = {Path(f['path']) for f in manifest['files']}
    save(OUT/'msvc.json',dict(compiler=str(cl),includes=sorted(map(str,included)),warnings=warnings,
                              missing=sorted(map(str,included-files)),extra=sorted(map(str,files-included))))
    print('MSVC include coverage',len(included&files),'/',len(included))
    if not included or included-files:
        raise RuntimeError('Missing native includes')


if __name__=='__main__':
    main()
