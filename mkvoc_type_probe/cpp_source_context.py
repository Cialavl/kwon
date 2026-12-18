"""Project-local source inventory and inferred include roots for unconfigured TUs."""
from collections import defaultdict
from dataclasses import replace
from functools import lru_cache
from pathlib import Path
import os
from cpp_include_paths import revision,local
from cpp_source_cmake import settings,language_hint
from cpp_environment import default_environment,Environment
from cpp_dependencies import CPP,MODULES,directives

SKIP={'.git','.vs','.vscode','build','out','cmakefiles','node_modules','.cache','__pycache__'}
HEADERS={'.h','.hpp','.hh','.hxx','.inc','.ipp','.inl','.tpp','.tcc','.cuh','.h++'}
VENDOR={'3rdparty','thirdparty','third_party','third-party','vendor','external','_deps'}
PUBLIC={'include','includes','inc','public'}

def source_root(file,workspace=None):
    """A workspace or repo boundary is stronger than a nested CMakeLists."""
    if workspace and file.is_relative_to(workspace) and workspace not in (Path.home(),workspace.parent):
        return workspace
    outer=source=None
    for folder in file.parents:
        if folder==folder.parent or folder==Path.home():break
        if (folder/'CMakeLists.txt').is_file():outer=folder
        if (folder/'.git').exists():return folder
        if folder.name.lower() in ('src','source') and not source:source=folder
    if outer:return outer
    if source and (source.parent/'include').is_dir():return source.parent
    return source or file.parent

@lru_cache(maxsize=8192)
def literals(path,version):
    try:return directives(path.read_text(encoding='utf-8-sig',errors='replace')).includes
    except OSError:return ()


class SourceIndex:
    def __init__(self,root,*,isolated=False):
        self.isolated=isolated
        self.root=root
        self.dirs={}
        self.units=[]
        self.names=defaultdict(list)
        self.public=defaultdict(list)
        self.errors={}
        self.choices=lru_cache(maxsize=8192)(self._choices)
        self.common=()
        self.language=None
        exclude=SKIP|VENDOR if isolated else SKIP
        if not local(root) or root in (root.parent,Path.home()):return
        def error(exc):self.errors[str(exc.filename)]=str(exc)
        for folder,dirs,entries in os.walk(root,onerror=error):
            base=Path(folder)
            self.dirs[base]=revision(base)
            dirs[:]=sorted(d for d in dirs if d.lower() not in exclude and not d.startswith(('.','cmake-build-'))
                           and not os.path.isjunction(base/d) and not (base/d).is_symlink())
            for name in entries:
                path=base/name
                if isolated and name.lower()=='cmakelists.txt' and not path.is_symlink():
                    self.dirs[path]=revision(path)
                suffix=path.suffix.lower()
                if suffix and suffix not in HEADERS|CPP|MODULES:continue
                if path.is_symlink():continue
                if suffix in CPP|MODULES:
                    self.units.append(path)
                else:
                    self.names[name.lower()].append(path)
                    for d in path.parents:
                        if not d.is_relative_to(root):break
                        if d.name.lower() in PUBLIC:
                            self.public[path.relative_to(d)].append((d,path))
                            break
        self.units.sort()
        # Never let arbitrary enumeration order select duplicate public headers.
        dirs={d for rows in self.public.values() for d,_ in rows}
        conflicts={d for rows in self.public.values() if len(rows)>1 for d,_ in rows}
        self.common=tuple(sorted(dirs-conflicts))
        manifest=root/'CMakeLists.txt'
        if isolated and manifest.is_file() and not manifest.is_symlink():
            self.dirs[manifest]=revision(manifest)
            try:
                text=manifest.read_text(encoding='utf-8-sig',errors='replace')
                self.language=language_hint(root,text,self.dirs)
            except (ValueError,OSError):pass

    def changed(self):
        return any(revision(d)!=v for d,v in self.dirs.items())

    def _choices(self,rel):
        if rel.anchor or '..' in rel.parts or not rel.name:return ()
        if rel in self.public:return tuple(sorted(f for _,f in self.public[rel]))
        return tuple(sorted(p for p in self.names.get(rel.name.lower(),())
                            if len(p.relative_to(self.root).parts)>=len(rel.parts)
                            and Path(*p.parts[-len(rel.parts):])==rel))

    def profile(self,path,watch=None,preferred='',text=None):
        files=[]
        for parent in reversed(path.parents):
            if not parent.is_relative_to(self.root):continue
            f=parent/'CMakeLists.txt'
            if self.isolated and f.is_symlink():continue
            stamp=revision(f)
            if watch is not None:watch[f]=stamp
            if stamp:files.append((f,stamp))
        explicit,flags,language=settings(self.root,path,files,preferred)
        env=Environment(implicit=()) if self.isolated else default_environment()
        dirs=dict.fromkeys((*explicit,*self.common))
        # For nonstandard layouts derive the search prefix by removing the
        # literal include suffix, never by matching the basename alone.
        includes=directives(text).includes if text is not None else literals(path,revision(path))
        ambiguous=set()
        for label,quoted in includes:
            rel=Path(label)
            if rel.anchor or '..' in rel.parts:continue
            if quoted and (path.parent/rel).is_file():continue
            choices=self.choices(rel)
            if len(choices)>1:
                ambiguous.update(f.parents[len(rel.parts)-1] for f in choices)
            if len(choices)!=1:continue
            d=choices[0].parents[len(rel.parts)-1]
            if d in dirs or any((e/rel).is_file() for e in explicit):continue
            if any((e/rel).is_file() for e in env.system):continue
            dirs[d]=None
        # A unique second include must not resolve the first ambiguous
        # name as a side effect. Literal CMake order is authoritative.
        inferred=tuple(d for d in dirs if d in explicit or d not in ambiguous)
        return replace(env,includes=inferred,flags=env.flags+flags,
                       language=language or self.language or env.language,origin='isolated' if self.isolated else 'source')
