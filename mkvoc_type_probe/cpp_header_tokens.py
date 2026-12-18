"""Physical token bindings for headers, independent of cursor-at-point heuristics."""
import ctypes
from functools import lru_cache
from pathlib import Path

from cpp_clang_api import runtime


@lru_cache(maxsize=10)
def annotations(tu,path,line_count,last_column):
    _,ci,_ = runtime()
    file = tu.get_file(str(path))
    begin = ci.SourceLocation.from_position(tu,file,1,1)
    end = ci.SourceLocation.from_position(tu,file,line_count,last_column)
    tokens = ctypes.POINTER(ci.Token)()
    count = ctypes.c_uint()
    lib = ci.conf.lib
    lib.clang_tokenize(tu,ci.SourceRange.from_locations(begin,end),
                       ctypes.byref(tokens),ctypes.byref(count))
    if not count.value:
        return {}
    # For a template body a point cursor can be a surrounding call, or
    # the first instantiation's declaration. Bind written tokens together.
    cursors = (ci.Cursor*count.value)()
    positions = {}
    try:
        lib.clang_annotateTokens(tu,tokens,count.value,cursors)
        for i in range(count.value):
            token = tokens[i]
            if token.kind==ci.TokenKind.IDENTIFIER:
                token._tu = tu
                pos = token.location
                positions[pos.line,pos.column] = i
    finally:
        lib.clang_disposeTokens(tu,tokens,count.value)
    return cursors,positions


def at(tu,path,lines,line,column):
    indexed = annotations(tu,path,len(lines),len(lines[-1].encode())+1)
    if not indexed:
        return None
    cursors,positions = indexed
    index = positions.get((line,column))
    if index is not None:
        cur = cursors[index]
        cur._tu = tu
        return cur


def locations(hit):
    if hit.kind.name=='TYPE_ALIAS_TEMPLATE_DECL':
        hit = next((p for p in hit.get_children() if p.kind.name=='TYPE_ALIAS_DECL'
                    and p.spelling==hit.spelling),hit)
    if hit.kind.name in ('CLASS_TEMPLATE','STRUCT_DECL','CLASS_DECL','CXX_METHOD',
                         'FUNCTION_TEMPLATE','FUNCTION_DECL'):
        definition = hit.get_definition()
        if definition:
            yield definition.location
    yield hit.location


def spelling(loc):
    # Macro arguments and namespace openers can point at the invocation
    # instead of the token. Let the preprocessor supply the spelled position.
    _,ci,_ = runtime()
    file = ci.c_object_p()
    line = ctypes.c_uint()
    col = ctypes.c_uint()
    ci.conf.lib.clang_getSpellingLocation(loc,ctypes.byref(file),
                                         ctypes.byref(line),ctypes.byref(col),None)
    if file:
        return Path(str(ci.File(file))),line.value,col.value
