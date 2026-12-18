"""Independent reference parse using the real compilation database and the build's SDK paths."""
import os,re,json
from pathlib import Path
from collections import defaultdict
from functools import lru_cache
from opencv_built import SRC,BUILD,COMMANDS,relative
from opencv_oracle import annotated,skipped,path_of,lines,point
from cpp_clang_api import runtime,LLVM

def context(p):
    parts=p.relative_to(SRC).parts
    if len(parts)>=3 and parts[0]=='modules':
        return parts[1],parts[2] if parts[2] in ('test','perf') else 'src'
    return None

@lru_cache(maxsize=1)
def profiles():
    items=defaultdict(list)
    groups=defaultdict(list)
    for row in json.loads(COMMANDS.read_bytes()):
        path=Path(row['directory'])/row['file']
        if not path.is_relative_to(SRC) or path.suffix.lower() not in {'.cc','.cpp','.cxx'}:continue
        items[path].append(row)
        if context(path):groups[context(path)].append(path)
    return dict(items),groups

def options(path):
    items,groups=profiles()
    commands=items.get(path,())
    source='direct' if len(commands)==1 else 'ambiguous' if commands else 'fallback'
    if not commands and context(path):
        choices=groups[context(path)]
        if choices:
            # For header-only files the context is a proxy. Never label it as a real TU.
            nearest=min(choices,key=lambda p:(-len(os.path.commonpath([str(p.parent),str(path.parent)])),p))
            commands=items[nearest]
            source='proxy'
    flags=['-x','c++','--target=x86_64-pc-windows-msvc','-fms-extensions',
           '-fms-compatibility-version=19.52','-resource-dir='+str(LLVM/'lib/clang/23'),'-w',
           '-ferror-limit=100','-nostdlibinc','-D_MT']
    standard='17'
    if commands:
        row=commands[0]
        argv=row.get('arguments')
        if not argv:
            argv=[s.replace('"','').replace('\x01','"') for s in re.findall(r'(?:[^\s"]|"[^"]*")+',row['command'].replace('\\"','\x01'))]
        args=iter(argv)
        for arg in args:
            if arg in ('-MD','/MD'):flags.append('-D_DLL')
            elif arg.startswith(('/std:c++','-std:c++')):standard=arg[8:]
            elif arg.lower() in ('-arch:avx2','/arch:avx2'):flags+=['-mavx2','-mfma','-mf16c']
            elif arg.startswith(('/D','-D','/U','-U')):
                val=arg[2:] or next(args,'')
                if val:flags.append('-'+arg[1]+val)
            elif arg.startswith(('/I','-I','/external:I','-external:I')):
                val=arg[11:] if 'external:' in arg else arg[2:]
                val=val or next(args,'')
                if val:flags.append('-I'+str(Path(row['directory'])/val))
            elif arg.startswith(('-FI','/FI')):flags+=['-include',arg[3:] or next(args,'')]
    else:
        flags+=['-DNDEBUG','-DWIN32','-D_WINDOWS','-D_DLL']
        flags+=['-I'+str(p) for p in (BUILD,SRC/'include',*sorted(SRC.glob('modules/*/include')),SRC/'3rdparty/dlpack/include')]
    flags+=['-std=c++'+standard]
    system=[s for s in os.environ.get('INCLUDE','').split(';') if s]
    if not system:raise ValueError('MSVC environment is missing')
    flags+=['-isystem'+p for p in system]
    return flags,source

def oracle(path,text,sites):
    _,ci,index=runtime()
    flags,source=options(path)
    tu=index.parse(str(path),args=flags,unsaved_files=[(str(path),text)],options=513)
    errors=[d for d in tu.diagnostics if d.severity>=3]
    details={'profile':source,'errors':len(errors),'examples':[d.spelling[:200] for d in errors[:4]]}
    bad={d.location.line for d in errors if d.location.file and path_of(d.location.file.name)==path}
    disabled=skipped(tu,ci,tu.get_file(str(path)))
    table={(line,col):(sid,w,role) for sid,off,line,col,w,role in sites}
    rows={}
    here=text.split('\n')
    for event in tu.get_includes():
        src=event.source
        if not event.include or not src or path_of(src.name)!=path:continue
        p=path_of(event.include.name)
        if not p.is_file():continue
        rows[('include',event.location.line)]=('ref',[[relative(p),1,1]],['include',''])
    def anchor(ref,word):
        location=ref.location
        if not location.file:return
        dest=path_of(location.file.name)
        if str(dest).startswith('\\\\'):return
        body=here if dest==path else lines(dest)
        l=location.line
        if not 1<=l<=len(body):return
        row=body[l-1]
        col=point(row,location.column)
        tail=row[col:] if row.isascii() else row.encode('utf-16-le')[col*2:].decode('utf-16-le')
        if not tail.startswith(word) or (len(tail)>len(word) and (tail[len(word)].isalnum() or tail[len(word)]=='_')):return
        return [relative(dest),l,col+1]
    for token,cur in annotated(tu,ci):
        loc=token.location
        if not 1<=loc.line<=len(here):continue
        col=point(here[loc.line-1],loc.column)+1
        item=table.get((loc.line,col))
        if not item:continue
        sid,word,role=item
        if token.spelling!=word:continue
        if cur._kind_id==501:
            rows[sid]=('declaration',[],['macro',''])
            continue
        ref=cur.referenced
        if not ref:continue
        if ref._kind_id==49:
            rows[sid]=('overload_unresolved',[],None)
            continue
        dest=anchor(ref,word)
        if not dest:continue
        kind=ref._kind_id
        if dest==[relative(path),loc.line,col]:
            if cur._kind_id not in range(1,41) and cur._kind_id not in (601,):continue
            rows[sid]=('declaration',[],[kind,''])
            continue
        if cur._kind_id in range(1,41):
            rows[sid]=('recovery',[dest],[kind,cur._kind_id])
            continue
        sig=ref.displayname if kind in (8,21,24,25,26,30) else ''
        choices=[dest]
        if sig or kind in (2,3,4,5,31,32):
            definition=ref.get_definition()
            if definition and ref.get_usr() and definition.get_usr()==ref.get_usr():
                alt=anchor(definition,word)
                if alt and alt!=dest:choices.append(alt)
        rows[sid]=('ref',choices,[kind,sig])
    result=[]
    for sid,off,l,c,word,role in sites:
        row=rows.get(('include',l) if role=='include' else sid)
        if l in disabled:row=('inactive',[],None)
        if not row:row=('unresolved',[],None)
        state,targets,info=row
        if state=='ref':
            if l in bad:state='error_line'
            elif errors:state='partial'
        result.append((sid,state,targets,info))
    return result,details
