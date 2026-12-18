"""Read CMake replies and per-translation-unit MSVC inputs without running build commands."""
from collections import defaultdict
from dataclasses import dataclass,field
from functools import lru_cache
import json, os, re
from pathlib import Path
from cpp_environment import arguments,extract
from cpp_include_paths import expand_responses
from cpp_dependencies import MODULES,CPP

def revision(p):
    try:
        s=p.stat()
        return s.st_mtime_ns,s.st_size,s.st_ino
    except OSError:
        return None

def local(base,name):
    if not name or '$' in name or name.startswith(('\\\\','//')):return None
    return Path(os.path.abspath(base/name))

@lru_cache(maxsize=512)
def load(path,version):
    data=json.loads(path.read_text(encoding='utf-8-sig'))
    if revision(path)!=version:raise ValueError('CMake input changed')
    return data

def read(p,watch):
    watch[p]=revision(p)
    return load(p,watch[p])

def child(folder,name):
    if not name or Path(name).name!=name:raise ValueError('Invalid reply file')
    return folder/name

def cmake_roots(path):
    manifests=[]
    for p in path.parents:
        if p==p.parent:break
        if any((p/name).is_file() for name in ('CMakeLists.txt','CMakePresets.json','compile_commands.json')) or (
            (p/'out/build').is_dir() or (p/'build/compile_commands.json').is_file()):
            manifests.append(p)
        if (p/'.git').exists():break
    return manifests

def sibling_build(root,config):
    """An out-of-source tree can be a sibling. Require an exact CMake source identity."""
    base=root.parent/'build'
    if not base.is_dir() or base.is_symlink() or os.path.isjunction(base):return
    found=[]
    pending=[base]
    for depth in range(3):
        children=[]
        for folder in pending:
            cache=folder/'CMakeCache.txt'
            if not cache.is_file():
                if depth<2:
                    children.extend(p for p in folder.iterdir() if p.is_dir() and not p.is_symlink()
                                    and not os.path.isjunction(p) and p!=root)
                continue
            if not (folder/'compile_commands.json').is_file():continue
            text=cache.read_text(encoding='utf-8',errors='replace')
            source=re.search(r'(?m)^CMAKE_HOME_DIRECTORY:INTERNAL=(.*)$',text)
            kind=re.search(r'(?m)^CMAKE_BUILD_TYPE:STRING=(.*)$',text)
            if not source or Path(source[1])!=root:continue
            if config and kind and kind[1] and kind[1].casefold()!=config.casefold():continue
            found.append(folder)
        pending=children
    if len(found)==1:return found[0]

def build_dirs(root,watch,chosen,config=''):
    if chosen:
        folder=local(root,chosen)
        if folder:yield folder
        return
    for file in ('CMakeUserPresets.json','CMakePresets.json'):
        p=root/file
        if not p.is_file():
            watch[p]=None
            continue
        try:
            for item in read(p,watch).get('configurePresets',[]):
                value=item.get('binaryDir','')
                if not value or item.get('hidden'):continue
                folder=local(root,value.replace('$'+'{sourceDir}',str(root)).replace('$'+'{presetName}',item['name']))
                if folder:yield folder
        except (ValueError,KeyError,TypeError,OSError):continue
    yield root
    for p in (root/'out/build',root/'build'):
        yield p
        if p.is_dir():
            for d in sorted(p.iterdir()):
                if d.is_dir() and not d.is_symlink() and not os.path.isjunction(d):yield d
    if not any((root/p/'compile_commands.json').is_file() for p in ('','build','out/build')):
        sibling=sibling_build(root,config)
        if sibling:yield sibling

def references(argv,folder):
    it=iter(argv)
    for arg in it:
        if arg.lower() not in ('/reference','-reference'):continue
        name,sep,value=next(it,'').partition('=')
        if sep and re.fullmatch(r'[\w.:]+',name):
            dest=local(folder,value)
            if dest:yield name,dest

@dataclass
class Target:
    key:tuple
    root:Path
    files:tuple
    profiles:dict=field(default_factory=dict)
    providers:dict=field(default_factory=dict)
    artifacts:dict=field(default_factory=dict)
    dependencies:dict=field(default_factory=dict)
    responses:dict=field(default_factory=dict)
    incomplete:bool=False
    authoritative:bool=True

def command_data(t,rows,watch,hints=()):
    src,build,config,target=t.key
    for p in t.files:
        items=rows.get(p,[])
        if len(items)>1:
            items=[r for r in items if target.partition('::')[0]+'.dir/' in r.get('output','').replace('\\','/')]
        if len(items)!=1:continue
        row=items[0]
        folder=Path(row['directory'])
        argv=list(row.get('arguments') or arguments(row.get('command','')))
        argv=expand_responses(argv,folder,arguments,watch)
        for token in tuple(argv):
            if not token.startswith('@') or not token.lower().endswith('.modmap'):continue
            f=local(folder,token[1:].strip('"'))
            if not f:continue
            watch[f]=revision(f)
            t.responses[p]=f
            try:
                extra=arguments(f.read_text(encoding='utf-8-sig'))
                if not extra or revision(f)!=watch[f]:raise ValueError('Incomplete response')
                argv.extend(extra)
            except (OSError,ValueError):t.incomplete=True
            ddi=f.with_suffix('.ddi')
            watch[ddi]=revision(ddi)
            if watch[ddi]:
                try:
                    for rule in read(ddi,watch)['rules']:
                        for prov in rule.get('provides',[]):
                            file=local(folder,prov.get('source-path',str(p)))
                            if file==p and prov.get('is-interface',True):
                                t.providers[prov['logical-name']]=p
                        t.dependencies[p]=tuple(x['logical-name'] for x in rule.get('requires',()))
                except (OSError,KeyError,TypeError,ValueError):t.incomplete=True
        refs=dict(references(argv,folder))
        t.artifacts[p]=refs
        for f in refs.values():watch[f]=revision(f)
        t.profiles[p]=extract(argv,folder,build/'compile_commands.json',watch=watch,hints=hints)
    for parent in {d for f in t.responses.values() for d in f.parents if d.name.endswith('.dir')}:
        f=parent/'CXXModules.json'
        watch[f]=revision(f)
        if watch[f]:
            try:
                for name,item in read(f,watch)['modules'].items():
                    bmi=local(build,item.get('bmi'))
                    if bmi and name in t.providers:
                        watch[bmi]=revision(bmi)
                        t.artifacts.setdefault(t.providers[name],{}).setdefault(name,bmi)
            except (ValueError,OSError,KeyError,TypeError):t.incomplete=True

@lru_cache(maxsize=12)
def _record_index(db,stamp):
    rows=defaultdict(list)
    if stamp:
        for row in load(db,stamp):
            p=local(Path(row['directory']),row['file'])
            if p:rows[p].append(row)
    return rows

def records(build,watch):
    db=build/'compile_commands.json'
    watch[db]=revision(db)
    return _record_index(db,watch[db])

class Ambiguous(ValueError):
    def __init__(self,message,variants=None):
        super().__init__(message)
        self.variants=variants or ()

def file_api(root,build,path,watch,config,preferred):
    reply=build/'.cmake/api/v1/reply'
    watch[reply]=revision(reply)
    if not watch[reply]:return
    index=max(reply.glob('index-*.json'),default=None)
    if not index:return
    objects=read(index,watch)['objects']
    obj=next((o for o in objects if o['kind']=='codemodel' and o['version']['major']==2),None)
    if not obj:return
    model=read(child(reply,obj['jsonFile']),watch)
    if Path(model['paths']['source'])!=root or Path(model['paths']['build'])!=build:return
    candidates=[]
    groups={}
    for configuration in model['configurations']:
        cfg=configuration['name']
        if config and config.casefold()!=cfg.casefold():continue
        targets={t['id']:t for t in configuration['targets'] if 'jsonFile' in t}
        @lru_cache(None)
        def info(key):
            return read(child(reply,targets[key]['jsonFile']),watch)
        for key,d in targets.items():
            if preferred and d['name']!=preferred:continue
            rec=info(key)
            own=[p for s in rec.get('sources',()) if (p:=local(root,s['path'])) and p.suffix.lower() in CPP|MODULES]
            if path not in own:continue
            other=[]
            todo=[x['id'] for x in rec.get('dependencies',())]
            seen={key}
            while todo:
                dep=todo.pop()
                if dep in seen or dep not in targets:continue
                seen.add(dep)
                item=info(dep)
                sets=item.get('fileSets',[])
                for row in item.get('sources',()):
                    ids=row.get('fileSetIndexes',[row.get('fileSetIndex',-1)])
                    if any(0<=i<len(sets) and sets[i]['type']=='CXX_MODULES' and
                           sets[i]['visibility']!='PRIVATE' for i in ids):
                        p=local(root,row['path'])
                        if p:other.append(p)
                todo.extend(x['id'] for x in item.get('dependencies',()))
            groups[cfg,key]=rec
            candidates.append(Target((root,build,cfg,key),local(root,rec['paths']['source']) or root,
                                     tuple(dict.fromkeys(own+other))))
    if len(candidates)==1:
        t=candidates[0]
        tool=next((o for o in objects if o['kind']=='toolchains'),None)
        tools=read(child(reply,tool['jsonFile']),watch)['toolchains'] if tool else ()
        compiler=next((x.get('compiler',{}) for x in tools if x.get('language')=='CXX'),{})
        hints=tuple(p for name in compiler.get('implicit',{}).get('includeDirectories',())
                    if (p:=local(build,name)))
        command_data(t,records(build,watch),watch,hints)
        rec=groups[t.key[2:]]
        for group in rec.get('compileGroups',()):
            if group.get('language')!='CXX':continue
            argv=[compiler.get('path') or 'cl.exe']
            for fragment in group.get('compileCommandFragments',()):
                argv.extend(arguments(fragment['fragment']))
            argv.extend('/D'+x['define'] for x in group.get('defines',()))
            argv.extend(('/external:I' if x.get('isSystem') else '/I')+x['path'] for x in group.get('includes',()))
            for i in group.get('sourceIndexes',()):
                f=local(root,rec['sources'][i]['path'])
                if f in t.files and f not in t.profiles:
                    t.profiles[f]=extract(argv,build,build/'compile_commands.json',watch=watch,hints=hints)
        return t
    if candidates:raise Ambiguous('Select the active configuration and target')

def database_target(root,build,path,watch,config,preferred):
    rows=records(build,watch)
    if path not in rows:return
    def group(row):
        out=row.get('output','').replace('\\','/')
        m=re.search(r'(^|/)([^/]+)\.dir/',out)
        return out[:m.end()] if m else ''
    choices={group(r) for r in rows[path] if not preferred or group(r).endswith(preferred+'.dir/')}
    if not choices:return
    if len(choices)!=1 or (not preferred and len(rows[path])>1):
        # Keep each command separate, even when there is no CMake target name.
        # Never union contradictory /D options or select the first command.
        variants=[]
        for i,row in enumerate(rows[path]):
            name=group(row).rstrip('/').split('/')[-1].removesuffix('.dir') or f'command {i+1}'
            env=extract(row.get('arguments') or arguments(row['command']),Path(row['directory']),
                        build/'compile_commands.json',watch=watch)
            variants.append((name,env))
        raise Ambiguous('Select a target',tuple(variants))
    groupid=choices.pop()
    selected={p:[r for r in rr if group(r)==groupid] for p,rr in rows.items()}
    if not groupid:
        selected={p:rr for p,rr in selected.items() if p.is_relative_to(root)}
    t=Target((root,build,config,groupid or 'compile_commands'),root,tuple(p for p,v in selected.items() if v))
    command_data(t,selected,watch)
    return t

def discover(path,watch,selection):
    for root in reversed(cmake_roots(path)):
        for build in dict.fromkeys(build_dirs(root,watch,*selection[:2])):
            if not build.is_dir():continue
            cache=build/'CMakeCache.txt'
            if cache.is_file():
                watch[cache]=revision(cache)
                text=cache.read_text(encoding='utf8',errors='replace')
                source=re.search(r'(?m)^CMAKE_HOME_DIRECTORY:INTERNAL=(.*)$',text)
                cfg=re.search(r'(?m)^CMAKE_BUILD_TYPE:STRING=(.*)$',text)
                if source and Path(source[1])!=root:continue
                if selection[1] and cfg and cfg[1] and cfg[1].casefold()!=selection[1].casefold():continue
            t=file_api(root,build,path,watch,*selection[1:])
            if t:return t
            t=database_target(root,build,path,watch,*selection[1:])
            if t:return t
    return None
