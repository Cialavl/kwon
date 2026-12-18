"""Independent LLVM parse of each physical file in a reference-only search environment."""
from functools import lru_cache
from pathlib import Path
from collections import Counter
import ctypes,os
from opencv_sites import BASE
from opencv_inputs import source_dirs,SDK
from cpp_clang_api import runtime,LLVM
from cpp_environment import system_roots

@lru_cache(maxsize=1)
def directories():
    return tuple(p for p in (*source_dirs(BASE),BASE/'modules/core/src',BASE/'modules/ts/src',
                     SDK,SDK/'opencv2',*system_roots()) if p.is_dir())

@lru_cache(maxsize=4096)
def path_of(s):
    return Path(os.path.abspath(s))

@lru_cache(maxsize=320)
def lines(p):
    try:return p.read_text(encoding='utf-8-sig',errors='replace').split('\n')
    except OSError:return []

def relative(p):
    return p.relative_to(BASE).as_posix() if p.is_relative_to(BASE) else str(p)

def skipped(tu,ci,file):
    class Ranges(ctypes.Structure):
        _fields_=[('count',ctypes.c_uint),('ranges',ctypes.POINTER(ci.SourceRange))]
    lib=ci.conf.lib
    lib.clang_getSkippedRanges.argtypes=[ci.TranslationUnit,ci.File]
    lib.clang_getSkippedRanges.restype=ctypes.POINTER(Ranges)
    lib.clang_disposeSourceRangeList.argtypes=[ctypes.POINTER(Ranges)]
    lib.clang_disposeSourceRangeList.restype=None
    data=lib.clang_getSkippedRanges(tu,file)
    if not data:return set()
    try:
        result=set()
        for i in range(data.contents.count):
            r=data.contents.ranges[i]
            result.update(range(r.start.line+1,r.end.line))
        return result
    finally:lib.clang_disposeSourceRangeList(data)

def annotated(tu,ci):
    # Annotate every token in one native call rather than issuing millions of cursor searches.
    lib=ci.conf.lib
    ptr=ctypes.POINTER(ci.Token)()
    n=ctypes.c_uint()
    lib.clang_tokenize(tu,tu.cursor.extent,ctypes.byref(ptr),ctypes.byref(n))
    try:
        cursors=(ci.Cursor*n.value)()
        lib.clang_annotateTokens(tu,ptr,n.value,cursors)
        for i in range(n.value):
            t=ptr[i];t._tu=tu
            if t.kind!=ci.TokenKind.IDENTIFIER:continue
            cur=cursors[i];cur._tu=tu
            yield t,cur
    finally:
        lib.clang_disposeTokens(tu,ptr,n.value)

def point(row,byte):
    if row.isascii():return byte-1
    return len(row.encode('utf8')[:byte-1].decode('utf8').encode('utf-16-le'))//2

def run(path,text,sites):
    _,ci,index=runtime()
    flags=['-x','c++','-std=c++17','--target=x86_64-pc-windows-msvc','-fms-extensions',
           '-fms-compatibility-version=19.52','-resource-dir='+str(LLVM/'lib/clang/23'),
           '-w','-ferror-limit=100','-nostdinc','-DNOMINMAX','-D_MT','-DNDEBUG','-D_WINDOWS','-DWIN32']
    if path.is_relative_to(BASE/'modules') and 'src' in path.relative_to(BASE).parts:
        flags+=['-D__OPENCV_BUILD=1']
    flags.extend('-I'+str(p) for p in directories())
    tu=index.parse(str(path),args=flags,unsaved_files=[(str(path),text)],options=513)
    errors=[d for d in tu.diagnostics if d.severity>=3]
    details={'errors':len(errors),'examples':[d.spelling[:200] for d in errors[:4]]}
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
        sig=ref.displayname if kind in (8,21,24,25,26,30) else ''
        choices=[dest]
        if sig:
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
