"""Per-session target ownership. A source scope exists even before the first build."""
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
import os,re,struct,sys
from pathlib import Path
from time import monotonic
from cpp_build_context import Target,discover,revision,Ambiguous
from cpp_dependencies import CPP,MODULES,directives,layers
from cpp_ast import ParseError
from cpp_source_context import source_root,SourceIndex,SKIP
from cpp_symbols import Unit
from cpp_navigation import path_key,source_roots,listed_sources
import cpp_workspace_cache as cache

POOL=ThreadPoolExecutor(max_workers=6,thread_name_prefix='kwon-file')
@lru_cache(maxsize=8192)
def inspect(path,version):
    text=path.read_text(encoding='utf-8-sig')
    info=directives(text)
    return info.module,info.exported,tuple(n for n,_ in info.imports),cache.digest(text)

def scan_one(item):
    p,version=item
    try:return str(p),inspect(p,version)
    except (OSError,UnicodeError):return str(p),('',False,(),'')

def folder_for(file):
    source=None
    for p in file.parents:
        if (p/'CMakeLists.txt').is_file():return p
        if p.name.lower() in ('src','source') and source is None:source=p
        if p==p.parent or (p/'.git').exists():break
    return source or file.parent

def unconfigured(path,watch):
    root=folder_for(path)
    files=set()
    # Never walk an entire drive, home or the output tree looking for a module.
    recurse=root.name.lower() in ('src','source') or (root/'CMakeLists.txt').is_file()
    manifest=root/'CMakeLists.txt'
    if manifest.is_file():
        watch[manifest]=revision(manifest)
        files.update(p for p in listed_sources(manifest,watch[manifest]) if p.is_file())
    for folder,dirs,entries in os.walk(root):
        d=Path(folder)
        watch[d]=revision(d)
        dirs[:]=[s for s in dirs if recurse and s.lower() not in SKIP and not s.startswith('.')
                 and not os.path.isjunction(d/s) and not (d/s/'CMakeLists.txt').exists()]
        files.update(d/n for n in entries if Path(n).suffix.lower() in MODULES|CPP)
    files.add(path)
    return Target((root,None,'','sources'),root,tuple(sorted(files)),authoritative=False)

@lru_cache(maxsize=256)
def checked_source(path,version):
    from ifc_cpp import Interface
    from ifc_bindings import original
    try:
        if not version or version[1]<72:return None
        unit=Interface(path)
        source=original(unit)
        if source.drive.startswith('\\\\') or not source.is_absolute():return None
        from hashlib import sha256
        if source.is_file():
            expected=sha256(source.read_bytes()).digest()
            for i in range(unit.count('.msvc.trait.file-hash')):
                row=unit.row('.msvc.trait.file-hash',i)
                if row[-1]==3 and struct.pack('<8I',*row[1:-1])==expected:
                    return source
        return None
    except (OSError,ValueError,KeyError,IndexError,struct.error):return None

def files_for(t,watch):
    excluded=tuple(root for root,_ in source_roots())
    def include(p):
        return (p.name not in ('std.ixx','std.compat.ixx') and not any(p.is_relative_to(lib) for lib in excluded))
    files={p for p in t.files if include(p)}
    linked={}
    for refs in t.artifacts.values():
        for name,p in refs.items():
            if name.partition(':')[0] in ('std',):continue
            if name in t.providers and not include(t.providers[name]):continue
            if p in linked:continue
            source=checked_source(p,watch.get(p))
            linked[p]=source
            if source and include(source) and source.is_file() and source.suffix.lower() in MODULES|CPP:
                files.add(source)
            elif not source:t.incomplete=True
    return sorted(files),linked

class TargetCatalog:
    def __init__(self,t,watch,parser):
        self.target=t
        self.parser=parser
        self.watch=dict(watch)
        self.files,self.links=files_for(t,self.watch)
        self.stamps={p:revision(p) for p in self.files}
        self.watch.update(self.stamps)
        self.watch.update({p.parent:revision(p.parent) for p in self.files})
        self.fast={p:s for p,s in self.watch.items() if p in self.stamps or p in self.links or
                   p.suffix in ('.modmap','.ddi','.ifc','.bmi','.rsp','.cmake','.yaml') or p.is_dir() or
                   p.name in ('compile_commands.json','CMakeCache.txt','CMakeLists.txt','CXXModules.json')}
        self.retry=monotonic()+3
        previous=cache.previous(t.key,self.watch)
        if previous and set(previous['modules'])==set(map(str,self.files)):
            self.records=previous['modules']
        else:
            self.records=dict(POOL.map(scan_one,self.stamps.items()))
        self.members=defaultdict(list)
        self.names=defaultdict(set)
        for file,(name,interface,imports,sha) in self.records.items():
            if not name:continue
            path=Path(file)
            self.members[name.partition(':')[0]].append(path)
            if interface or ':' in name:self.names[name].add(path)
        nodes={p:i for i,p in enumerate(self.files)}
        graph=[sorted(nodes[q] for n in self.records[str(p)][2] for q in self.names[n]) for p in self.files]
        self.order=tuple(self.files[i] for layer in layers(graph) for group in layer for i in group)
        self.parsed=lru_cache(maxsize=192)(self.parse)
        if not previous and all(x[3] for x in self.records.values()) and all(revision(p)==v for p,v in self.watch.items()):
            cache.publish(t,self.records,self.watch)

    def parse(self,path):
        text=path.read_text(encoding='utf-8-sig')
        profile=self.target.profiles.get(path)
        if profile is None and not self.target.authoritative:
            profile=self.target.source_index.profile(path,self.watch,text=text)
        context=cache.grammar()+repr((self.target.key,profile))
        tree=cache.tree(context,path,text)
        unit=Unit(tree or self.parser.parse(text,path,profile),path)
        if not tree:cache.save(context,path,unit)
        unit.compile_profile=profile
        unit.source_index=getattr(self.target,'source_index',None)
        for p in (*unit.tree.headers,*unit.tree.external_headers,*getattr(unit.tree,'include_watch',{})):
            self.watch[p]=self.fast[p]=revision(p)
        return unit

    def bind(self,opened,all_open):
        t=self.target
        providers={n:set(paths) for n,paths in self.names.items()}
        overrides={}
        for u in all_open.values():
            p=Path(u.path)
            if p not in self.stamps and p not in opened:continue
            overrides[p]=u
            name=self.records.get(str(p),[''])[0]
            if name in providers:providers[name].discard(p)
            if u.module and any(decl and (node.attrs.get('exportLoc') or ':' in u.module)
                                for _,node,decl in u.module_sites):
                providers.setdefault(u.module,set()).add(p)
        loaded={}
        todo=list(opened.values())
        visited=set()
        while todo:
            u=todo.pop()
            path=Path(u.path)
            if path in visited:continue
            visited.add(path)
            u.module_members=tuple(self.members.get(u.module.partition(':')[0],()))
            u.target_files=self.files
            u.module_candidates={}
            names=set(u.imports)
            if u.module and ':' not in u.module:names.add(u.module)
            for name in names:
                choices=providers.get(name,set())
                if len(choices)>1:
                    exact=t.artifacts.get(path,{}).get(name)
                    selected=self.links.get(exact)
                    if selected in choices:choices={selected}
                if len(choices)>1:
                    u.module_candidates[name]=tuple(sorted(choices))
                if len(choices)!=1:continue
                p=next(iter(choices))
                if p in visited:continue
                try:
                    other=overrides.get(p) or self.parsed(p)
                    if other.module!=name:continue
                    if p not in opened:loaded[path_key(p)]=other
                    todo.append(other)
                except (OSError,ValueError,ParseError,UnicodeError):continue
        # Publish dependency components before consumers, independent of scan order.
        return {path_key(p):loaded[path_key(p)] for p in self.order if path_key(p) in loaded}

class LocalModules:
    def __init__(self,parser):
        self.parser=parser
        self.directories={}
        self.lookup={}
        self.selection=('','','')
        self.workspace=None
        self.sources={}
        self.dirty=False
        self.last=0
        self.next_full=0
        self.next_discovery=monotonic()+5

    def select(self,selection,folder=''):
        workspace=Path(folder) if folder and Path(folder).is_absolute() else None
        if selection!=self.selection or workspace!=self.workspace:
            self.workspace=workspace
            self.selection=selection
            self.lookup.clear()
            self.dirty=True

    def changed(self,force=False):
        now=monotonic()
        if self.dirty:return True
        if not force and now-self.last<.35:return False
        self.last=now
        full=force or now>=self.next_full
        if now>=self.next_full:
            self.next_full=now+2
            if any(index.changed() for index in self.sources.values()):return True
        if now>=self.next_discovery:
            self.next_discovery=now+5
            for p,(t,_) in self.lookup.items():
                if not t.authoritative:
                    try:
                        if discover(p,{},self.selection):return True
                    except (ValueError,TypeError,KeyError,OSError,IndexError,AttributeError):pass
        for c in self.directories.values():
            if c.target.incomplete and now>=c.retry:return True
            watch=c.watch if full else c.fast
            if any(revision(p)!=old for p,old in watch.items()):return True
        return False

    def context(self,p,text=None):
        if p in self.lookup:
            t,watch=self.lookup[p]
            if text is not None and not t.authoritative:
                t.profiles[p]=t.source_index.profile(p,watch,self.selection[2],text)
            return t,watch
        watch={}
        try:
            t=discover(p,watch,self.selection)
        except Ambiguous as e:
            print(str(e),file=sys.stderr)
            t=Target((p,None,'','ambiguous'),p.parent,(p,),incomplete=not e.variants)
            t.variants=e.variants
        except (ValueError,TypeError,KeyError,OSError,IndexError,AttributeError) as e:
            print('CMake metadata unavailable:',e,file=sys.stderr)
            old=next((c for c in self.directories.values() if p in c.files and c.target.authoritative),None)
            if old:
                from dataclasses import replace
                t=replace(old.target,incomplete=True)
            else:t=None
        if not t:
            t=unconfigured(p,watch)
            root=source_root(p,self.workspace)
            if root not in self.sources:self.sources[root]=SourceIndex(root)
            t.source_index=index=self.sources[root]
            for db in (root/'compile_commands.json',root/'build/compile_commands.json'):
                watch[db]=revision(db)
            t.profiles[p]=index.profile(p,watch,self.selection[2],text)
        self.lookup[p]=(t,watch)
        return t,watch

    def bind(self,opened,catalogs):
        indexed={k for _,catalog in catalogs.values() for k in catalog.roots}
        groups=defaultdict(dict)
        scopes={}
        loaded={}
        current={}
        if self.dirty:
            # Content edits invalidate macro/AST records, but do not normally
            # change the file inventory. Rewalk only roots with directory changes.
            self.sources={root:index for root,index in self.sources.items() if not index.changed()}
            self.lookup.clear()
            self.dirty=False
        for key,u in opened.items():
            if key in indexed or not (u.module or u.imports or getattr(u,'compile_profile',None)
                                       or getattr(u,'header_variants',())
                                       or getattr(u.tree,'include_watch',None)):continue
            p=Path(u.path).absolute()
            t,watch=self.context(p,u.tree.text if p not in self.lookup else None)
            groups[t.key][p]=u
            if t.key not in current:
                prev=self.directories.get(t.key)
                if not prev or prev.target is not t:
                    prev=TargetCatalog(t,watch,self.parser)
                current[t.key]=prev
            else:
                current[t.key].watch.update(watch)
                current[t.key].fast.update(watch)
        for key,units in groups.items():
            for p,unit in units.items():
                owner=self.lookup[p][0]
                profile=owner.profiles.get(p)
                stale=any(revision(f)!=v for f,v in getattr(unit.tree,'include_watch',{}).items())
                if stale or profile!=getattr(unit,'compile_profile',None):
                    text=unit.tree.text
                    parent=getattr(unit,'header_parent',None) if not owner.authoritative else None
                    from cpp_fast_bind import parse_document
                    parsed=parse_document(self.parser,self,text,p,profile,parent,getattr(owner,'variants',()))
                    unit.__dict__.clear()
                    unit.__init__(parsed,p)
                    unit.compile_profile=profile
                    if parent:unit.header_parent=parent
                unit.source_index=getattr(owner,'source_index',None)
                unit.header_variants=getattr(owner,'variants',())
                for f in (*unit.tree.headers,*unit.tree.external_headers,*getattr(unit.tree,'include_watch',{})):
                    current[key].watch[f]=current[key].fast[f]=revision(f)
            found=current[key].bind(units,opened)
            loaded.update(found)
            for unit in (*units.values(),*found.values()):scopes[unit]=key
        self.directories=current
        live={c.target.source_index.root for c in current.values() if not c.target.authoritative}
        self.sources={root:index for root,index in self.sources.items() if root in live}
        self.lookup={p:v for p,v in self.lookup.items() if path_key(p) in opened}
        return loaded,scopes
