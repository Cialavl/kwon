"""Shared, lazy libclang runtime for the local C++23 indexes."""
from functools import lru_cache
import os
from pathlib import Path
import sys

from cpp_environment import SNAPSHOT

LLVM = Path.home()/'.pixi/envs/llvm/Library'
CACHE = SNAPSHOT/'voc-f12'


@lru_cache(maxsize=1)
def runtime():
    bindings = next((CACHE/'llvm18').glob('*.data/platlib'),None)
    if not bindings:
        raise ImportError('Missing local libclang bindings')
    dlls = os.add_dll_directory(str(LLVM/'bin'))
    sys.path.insert(0,str(bindings))
    try:
        import clang.cindex as ci
    finally:
        sys.path.pop(0)
    if not ci.Config.loaded:
        ci.Config.set_library_file(str(CACHE/'llvm23/Library/bin/libclang-13.dll'))
    try:
        return dlls,ci,ci.Index.create()
    except ci.LibclangError as exc:
        raise ImportError(str(exc)) from exc
