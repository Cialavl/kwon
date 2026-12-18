"""Reverse a completed Ninja/MSVC include trace, without executing build commands."""
from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import os,re
from cpp_build_context import build_dirs,revision,load,local
from cpp_build_activity import target
from cpp_environment import arguments,extract

OBJECT=re.compile(r'^\[(\d+)/(\d+)\] Building (CXX|C) object (.+)$')
PREFIX=re.compile(r'^(?:注意: 包含文件:|Note: including file:)(\s+)(.+)$')

@dataclass(frozen=True)
class Choice:
    source:Path
    env:object
    target:str
    count:int
    version:tuple

@lru_cache(maxsize=8)
def inventory(root,db,log,ninja,version):
    """Partial or stale logs never prove that a file was left out of the build."""
    build=db.parent
    rows=load(db,version[0])
    known={build/s.split('\t')[3] for s in ninja.read_text(encoding='utf8',errors='replace').splitlines()
           if s.count('\t')>=4}
    objects={}
    sources={}
    for i,row in enumerate(rows):
        if Path(row['file']).suffix.lower() not in ('.c','.cpp','.cc','.cxx','.c++'):continue
        folder=Path(row['directory'])
        obj=local(folder,row.get('output',''))
        src=local(folder,row['file'])
        if not src or not obj or obj not in known or obj in objects:return
        if not (src.is_relative_to(root) or src.is_relative_to(build)):return
        if not obj.is_relative_to(build) or not obj.is_file():return
        objects[obj]=i
        sources[i]=src
    seen=set()
    headers=defaultdict(dict)
    current=None
    with log.open(encoding='utf8',errors='replace') as stream:
        for line in stream:
            if line.startswith('['):
                current=None
                m=OBJECT.match(line.rstrip())
                if not m:continue
                current=objects.get(build/m[4])
                if current is None or current in seen:return
                seen.add(current)
                if m[3]=='C':current=None
                continue
            if current is None:continue
            m=PREFIX.match(line.rstrip())
            if not m:continue
            path=os.path.normcase(os.path.normpath(m[2]))
            if not path.startswith(os.path.normcase(str(root))+os.sep):continue
            owners=headers[path]
            owners[current]=min(len(m[1]),owners.get(current,100000))
    if not headers or len(seen)!=len(objects):return
    if version!=tuple(revision(p) for p in (db,log,ninja)):return
    return rows,sources,headers,set(sources.values())

def build_inputs(root,selection):
    if not root:return
    watch={}
    for build in build_dirs(root,watch,*selection[:2]):
        db=build/'compile_commands.json'
        ninja=build/'.ninja_log'
        cache=build/'CMakeCache.txt'
        if not db.is_file() or not ninja.is_file() or not cache.is_file():continue
        text=cache.read_text(encoding='utf8',errors='replace')
        src=re.search(r'(?m)^CMAKE_HOME_DIRECTORY:INTERNAL=(.*)$',text)
        cfg=re.search(r'(?m)^CMAKE_BUILD_TYPE:STRING=(.*)$',text)
        if not src or Path(src[1])!=root:continue
        if selection[1] and cfg and cfg[1] and cfg[1].casefold()!=selection[1].casefold():continue
        for log in (build/'build.log',build.parent/'build.log'):
            if not log.is_file() or log.is_symlink():continue
            stamps=tuple(revision(p) for p in (db,log,ninja))
            if not all(stamps) or stamps[1][0]<max(stamps[0][0],stamps[2][0]):continue
            result=inventory(root,db,log,ninja,stamps)
            if result:return db,stamps,log

@lru_cache(maxsize=4096)
def select(root,db,version,file,preferred,log):
    index=inventory(root,db,log,db.parent/'.ninja_log',version)
    if not index:return
    rows,parents,headers,sources=index
    if file in sources:return
    edges=headers.get(os.path.normcase(str(file)))
    if not edges:return 'unobserved'
    choices=[i for i in edges if not preferred or target(rows[i])==preferred]
    if not choices:return
    def rank(i):
        source=parents[i]
        # Rank only actual including units. A representative is never a consensus.
        return (-len(os.path.commonpath([file.parent,source.parent])),
                not any(part.casefold() in ('src','source') for part in source.relative_to(root).parts[:-1])
                if source.is_relative_to(root) else True,edges[i],
                len(source.parts),str(source),i)
    i=min(choices,key=rank)
    row=rows[i]
    argv=row.get('arguments') or arguments(row['command'])
    if any(a.startswith('@') for a in argv):return
    env=extract(argv,Path(row['directory']),db)
    return Choice(parents[i],env,target(row),len(choices),version)

def lookup(workspace,file):
    root=workspace.workspace
    if not root or not file.is_relative_to(root):return
    try:
        result=build_inputs(root,workspace.selection)
        if not result:return
        db,stamps,log=result
        return select(root,db,stamps,file,workspace.selection[2],log)
    except (ValueError,KeyError,OSError,TypeError):
        return
