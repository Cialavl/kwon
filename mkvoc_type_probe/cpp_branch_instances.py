"""Group Clang preprocessor ranges by physical inclusion, including repeated .inc files."""
from collections import Counter,defaultdict
from functools import lru_cache
import ctypes
from cpp_build_activity import _readers, physical

@lru_cache(None)
def readers(ci):
    one,release=_readers(ci)
    read=ci.conf.lib.clang_getAllSkippedRanges
    read.argtypes=[ci.TranslationUnit]
    read.restype=one.restype
    return read,release

def instances(tu,ci,expected):
    """Return one set of skipped line intervals per observed file instance, or None."""
    grouped=defaultdict(lambda:defaultdict(set))
    actual=Counter(physical(e.include.name) for e in tu.get_includes() if e.include)
    read,release=readers(ci)
    result=read(tu)
    if not result:return {}
    try:
        for i in range(result.contents.count):
            span=result.contents.ranges[i]
            a=span.start
            file=a.file
            if not file:continue
            path=physical(file.name)
            if path not in expected:continue
            b=span.end
            # File source locations grow by the byte offset from a distinct
            # base per FileID. Reject synthetic macro and cross-file spans.
            base=a.int_data-a.offset
            if a.int_data & 0x80000000 or base!=b.int_data-b.offset:
                grouped[path][None].add(())
            elif a.line<b.line-1:
                grouped[path][base].add((a.line,b.line-1))
    finally:release(result)
    answers={}
    for path,total in expected.items():
        sets=grouped[path]
        if None in sets or actual[path]!=total or len(sets)>total:continue
        # An inclusion without a skipped branch has no entry in the ranges list.
        answers[path]=[sorted(s) for s in sets.values()]+[[] for _ in range(total-len(sets))]
    return answers
