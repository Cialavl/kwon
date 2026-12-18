"""Verify typed references in a reloaded raw or MSVC-expanded STL unit."""
import csv
import ctypes
import os
from pathlib import Path
import sys

from compare import LLVM, ROOT


def bindings(archive):
    sys.path.insert(0, str(ROOT / 'mkvoc_type_probe'))
    from cpp_clang_api import CACHE
    sys.path.pop(0)
    dlls = os.add_dll_directory(str(LLVM.parent))
    sys.path.insert(0, str(next((CACHE / 'llvm18').glob('*.data/platlib'))))
    import clang.cindex as ci
    sys.path.pop(0)
    ci.Config.set_library_file(str(LLVM.with_name('libclang.dll')))
    index = ci.Index.create()
    tu = index.read(str(archive))
    errors = [str(d) for d in tu.diagnostics if d.severity >= d.Error]
    if errors:
        raise ValueError(errors[:5])

    # The expanded case needs #line to recover the original file and line.
    # Raw input already carries physical locations in the original headers.
    presumed = ci.conf.lib.clang_getPresumedLocation
    presumed.argtypes = [ci.SourceLocation, ctypes.POINTER(ci._CXString),
                         ctypes.POINTER(ctypes.c_uint), ctypes.POINTER(ctypes.c_uint)]
    presumed.restype = None

    def location(cursor):
        file = ci._CXString()
        line, col = ctypes.c_uint(), ctypes.c_uint()
        presumed(cursor.location, ctypes.byref(file), ctypes.byref(line), ctypes.byref(col))
        return Path(ci._CXString.from_result(file) or '').name, line.value, col.value

    references = []
    kinds = (ci.CursorKind.CALL_EXPR.value, ci.CursorKind.DECL_REF_EXPR.value,
             ci.CursorKind.MEMBER_REF_EXPR.value)
    for decl in tu.cursor.get_children():
        if decl._kind_id not in (ci.CursorKind.FUNCTION_DECL.value, ci.CursorKind.STATIC_ASSERT.value):
            continue
        if location(decl)[0] not in ('features.cpp', 'full.cpp'):
            continue
        for node in decl.walk_preorder():
            if node._kind_id not in kinds:
                continue
            target = node.referenced
            if target and target.location.file:
                references.append((*location(node), node.spelling, node.type.spelling,
                                   target.spelling, *location(target)))
    with archive.with_name(archive.stem + '-bindings.csv').open('w', newline='', encoding='utf-8-sig') as fp:
        writer = csv.writer(fp)
        writer.writerow('file line column name type target header decl_line decl_column'.split())
        writer.writerows(references)

    required = {
        ('memory', 'start_lifetime_as', 'int *'),
        ('memory', 'start_lifetime_as_array', 'int *'),
        ('type_traits', 'is_pointer_interconvertible_with_class', 'bool'),
        ('type_traits', 'is_corresponding_member', 'bool'),
        ('__msvc_math.hpp', 'floor', 'double'),
        ('mdspan', 'operator[]', 'int'),
        ('bit', 'byteswap', 'unsigned int'),
        ('print', 'println', 'void'),
        ('generator', 'yield_value', 'suspend_always'),
        ('__msvc_ranges_to.hpp', 'to', 'std::vector<int>'),
    }
    missing = required - {(r[6], r[5], r[4]) for r in references if r[3] == r[5]}
    if missing:
        raise ValueError(('Missing typed references after AST reload', missing))
    return len(references)
