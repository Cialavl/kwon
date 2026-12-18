"""Read the explicit fixed-source catalog. Never discover suites from live projects."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[2]
LIBS = Path('C:/Cpp_Libs/src')
LOCK = Path(__file__).with_name('fixed_sources.json')
CXX = frozenset('.c .h .cc .cpp .cxx .hxx .hh .hpp .inc .ipp .inl .tcc .tpp .ixx .cppm .cxxm .cu .cuh'.split())
FUNCTIONAL = frozenset({'mkvoc', 'mkui', 'imgui_mk', 'mkui_learn', 'mkui-learn'})

def git(folder, *args):
    return subprocess.check_output(['git','-C',str(folder),*args],encoding='utf8').strip()

def git_head(folder):
    # Shallow checkouts have a detached HEAD. No status command or index writes.
    head = folder/'.git/HEAD'
    if head.is_file():
        value = head.read_text(encoding='ascii').strip()
        if re.fullmatch('[0-9a-f]{40}', value):
            return value
    return git(folder,'rev-parse','HEAD')

def root_for(entry):
    base=LIBS.resolve()
    raw=base/entry['dir']
    root=raw.resolve(strict=True)
    if (entry['root']!='src' or root.parent!=base or raw!=root or not root.is_dir()
            or raw.is_symlink() or raw.is_junction()):
        raise ValueError('Outside corpus root: '+str(root))
    if root.name.casefold() in FUNCTIONAL:
        raise ValueError('Live project is functional only: '+str(root))
    return root

def catalog(path=LOCK):
    spec=json.loads(path.read_text(encoding='utf8'))
    if spec['format']!=1:
        raise ValueError('Unsupported source catalog')
    live=FUNCTIONAL | {item.casefold() for item in spec.get('functional_only',())}
    seen,roots,origins=set(),set(),set()
    for entry in spec['fixed']:
        key=entry['id'].casefold()
        directory=entry['dir']
        if (entry['root']!='src' or not directory or Path(directory).name!=directory
                or directory in ('.','..') or directory.casefold() in live):
            raise ValueError('Invalid fixed directory: '+directory)
        if key in live or key in seen or not re.fullmatch(r'[a-z0-9][a-z0-9._-]*',key):
            raise ValueError('Invalid or duplicate fixed suite: '+key)
        origin=(entry['upstream'].rstrip('/').removesuffix('.git').casefold(),entry['revision'])
        if (not re.fullmatch('[0-9a-f]{64}',entry['sha256']) or entry['files']<1
                or entry['kind'] not in ('git','archive') or not origin[0] or not origin[1]):
            raise ValueError('Invalid source lock: '+key)
        root=(entry['root'],entry['dir'].casefold())
        if root in roots or origin in origins:
            raise ValueError('Duplicate source snapshot: '+key)
        seen.add(key)
        roots.add(root)
        origins.add(origin)
    return {item['id']:item for item in spec['fixed']}

def check_origin(entry,folder):
    if entry['kind']=='archive':
        return
    if entry['kind']!='git' or git_head(folder)!=entry['revision']:
        raise ValueError('Checkout revision changed: '+str(folder))
    if entry.get('submodules'):
        # The superproject pins each library's gitlink. Do not follow branch tips.
        records=git(folder,'ls-tree','-r','HEAD','--',entry['submodules']).splitlines()
        libs=[s.split('\t',1) for s in records if s.startswith('160000 commit ')]
        if not libs:
            raise ValueError('Missing library gitlinks')
        for meta,name in libs:
            child=folder/name
            if not (child/'.git').exists() or git_head(child)!=meta.split()[2]:
                raise ValueError('Wrong or missing library checkout: '+name)

def paths(folder):
    for path,dirs,files in os.walk(folder,onerror=raise_error):
        parent=Path(path)
        dirs[:]=[d for d in dirs if d not in ('.git','.vs','build','out','__pycache__')]
        for d in dirs:
            if (parent/d).is_symlink() or (parent/d).is_junction():
                raise ValueError('Unexpected directory link: '+str(parent/d))
        for name in files:
            suffix=os.path.splitext(name)[1].lower()
            if suffix in CXX or (not suffix and parent==folder/'stl/inc'):
                file=parent/name
                if file.is_symlink():
                    raise ValueError('Unexpected source link: '+str(file))
                yield file

def raise_error(error):
    raise error

def fingerprint(folder):
    # Hash raw bytes and relative paths, independent of mtime and traversal order.
    files=sorted(paths(folder),key=lambda f:f.relative_to(folder).as_posix())
    if not files:
        raise ValueError('Empty snapshot: '+str(folder))
    digest=hashlib.sha256()
    for f in files:
        digest.update(f.relative_to(folder).as_posix().encode('utf8')+b'\0')
        digest.update(hashlib.sha256(f.read_bytes()).digest())
    return files,digest.hexdigest()

def sources(entry):
    folder=root_for(entry)
    check_origin(entry,folder)
    files,digest=fingerprint(folder)
    if len(files)!=entry['files'] or digest!=entry['sha256']:
        raise ValueError('Source files changed; keep the old lock: '+entry['id'])
    return files

def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('names',nargs='*',help='Exact IDs in fixed_sources.json. Default: all fixed roots.')
    cli.add_argument('--files',action='store_true',help='Print only absolute source paths')
    a=cli.parse_args()
    entries=catalog()
    if len(set(a.names))!=len(a.names) or any(n not in entries for n in a.names):
        cli.error('Select distinct fixed suite IDs only')
    selected=[entries[n] for n in (a.names or entries)]
    # No output until every selected source passed its lock.
    results=[(e,sources(e)) for e in selected]
    for e,files in results:
        if a.files:
            for f in files:print(f)
        else:print(e['id'],len(files),e['sha256'])

if __name__=='__main__':
    main()
