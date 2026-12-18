"""Project individual translation-unit preprocessing results onto physical files."""
import ctypes
import os
import re
from collections import defaultdict
from functools import lru_cache
from pathlib import Path

@lru_cache(None)
def _readers(ci):
    # One process can have both a foreground editor and a background indexer.
    class Ranges(ctypes.Structure):
        _fields_=[('count',ctypes.c_uint),('ranges',ctypes.POINTER(ci.SourceRange))]
    lib=ci.conf.lib
    read=lib.clang_getSkippedRanges
    read.argtypes=[ci.TranslationUnit,ci.File]
    read.restype=ctypes.POINTER(Ranges)
    release=lib.clang_disposeSourceRangeList
    release.argtypes=[ctypes.POINTER(Ranges)]
    release.restype=None
    return read,release

def skipped(tu,ci,file):
    """Return zero-based half-open line intervals. Control directives are boundaries."""
    read,release=_readers(ci)
    data=read(tu,file)
    ranges=[]
    if data:
        try:
            for i in range(data.contents.count):
                item=data.contents.ranges[i]
                a,b=item.start.line,item.end.line-1
                if a<b:ranges.append((a,b))
        finally:
            release(data)
    return sorted(set(ranges))

def disabled_lines(ranges):
    return {i for a,b in ranges for i in range(a,b)}

def single_view(tu,ci,file,visits):
    if visits==1:return True
    if not visits:return False
    guarded=ci.conf.lib.clang_isFileMultipleIncludeGuarded
    guarded.argtypes=[ci.TranslationUnit,ci.File]
    guarded.restype=ctypes.c_uint
    return bool(guarded(tu,file))

@lru_cache(maxsize=32768)
def physical(path):
    return Path(os.path.abspath(path))

def command_context(row,db):
    from cpp_environment import arguments,extract
    args=row.get('arguments') or arguments(row['command'])
    return extract(args,Path(row['directory']),db)

def target(row):
    m=re.search(r'(?:^|/)([^/]+)\.dir/',row.get('output','').replace('\\','/'))
    return m[1] if m else ''

def inspect(row,db,tracked):
    """Parse the including file, never the header in isolation. No command execution."""
    from cpp_clang_api import runtime
    from cpp_header_index import compiler_args
    _,ci,index=runtime()
    path=physical(str(Path(row['directory'])/row['file']))
    env=command_context(row,db)
    tu=index.parse(str(path),args=compiler_args(path,env),options=513)
    errors=[d.spelling for d in tu.diagnostics if d.severity>=3]
    seen=defaultdict(list)
    if path in tracked:seen[path].append((str(path),0))
    for inc in tu.get_includes():
        if not inc.include:continue
        p=physical(inc.include.name)
        if p in tracked:
            seen[p].append((inc.include.name,inc.location.line))
    records={}
    for p,hits in seen.items():
        # Different expansions of an unguarded .inc need distinct FileIDs.
        # libclang's per-file ranges alone cannot certify a line in that case.
        ranges=None
        file=tu.get_file(hits[0][0])
        if not errors and single_view(tu,ci,file,len(hits)):
            ranges=skipped(tu,ci,file)
        records[tracked[p]]=(len(hits),ranges)
    return records,errors
