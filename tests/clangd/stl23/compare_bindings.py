"""Compare unresolved F12 results with MSVC-expanded Clang bindings, read only."""
import argparse
import csv
from collections import Counter, defaultdict
import ctypes
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import re
import sys

from compare import DEV, LLVM, ROOT


def read(path):
    with path.open(encoding='utf-8-sig', newline='') as stream:
        yield from csv.DictReader(stream)


@lru_cache(None)
def lines(file):
    return file.read_bytes().decode('utf-8-sig').splitlines()


def unique_token(line, word):
    matches = list(re.finditer(r'(?<!\w)' + re.escape(word) + r'(?!\w)', line))
    if len(matches) == 1:
        return len(line[:matches[0].start()].encode('utf8')) + 1


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('archive', type=Path)
    cli.add_argument('issues', type=Path)
    args = cli.parse_args()
    root = args.archive.resolve().parent
    if not root.is_relative_to(DEV.resolve()):
        raise ValueError('use an isolated dev run')
    pp = root / 'full.ii'
    metadata = json.loads(args.archive.with_suffix('.json').read_bytes())
    if hashlib.sha256(pp.read_bytes()).hexdigest() != metadata['input'] or (
            hashlib.sha256(args.archive.read_bytes()).hexdigest() != metadata['archive']['sha256']):
        raise ValueError('MSVC input or serialized AST changed')
    sys.path.insert(0, str(ROOT / 'mkvoc_type_probe'))
    from cpp_clang_api import CACHE
    dlls = os.add_dll_directory(str(LLVM.parent))
    sys.path.insert(0, str(next((CACHE / 'llvm18').glob('*.data/platlib'))))
    import clang.cindex as ci
    ci.Config.set_library_file(str(LLVM.with_name('libclang.dll')))
    tu = ci.Index.create().read(str(args.archive.resolve()))
    if Path(tu.spelling) != pp:
        raise ValueError('unexpected translation unit')
    presumed = ci.conf.lib.clang_getPresumedLocation
    presumed.argtypes = [ci.SourceLocation, ctypes.POINTER(ci._CXString),
                         ctypes.POINTER(ctypes.c_uint), ctypes.POINTER(ctypes.c_uint)]
    presumed.restype = None

    def location(cursor):
        f = ci._CXString()
        l, c = ctypes.c_uint(), ctypes.c_uint()
        presumed(cursor.location, ctypes.byref(f), ctypes.byref(l), ctypes.byref(c))
        return Path(ci._CXString.from_result(f) or ''), l.value, c.value

    cases = list(read(args.issues))
    manifest = json.loads((args.issues.parent / 'input.json').read_bytes())['files']
    sdk = {Path(v['file']).name: Path(v['file']) for v in manifest}
    if len(sdk) != len(manifest) or any(hashlib.sha256(Path(v['file']).read_bytes()).hexdigest()
                                       != v['sha'] for v in manifest):
        raise ValueError('Ambiguous or modified SDK files')
    wanted = {(sdk[v['file']], int(v['line'])) for v in cases}
    positions = defaultdict(list)
    name, line = None, 0
    for pos, text in enumerate(lines(pp), 1):
        if mark := re.match(r'^#line\s+(\d+)\s+"([^"]+)"', text):
            name = Path(mark[2].replace('\\\\', '\\'))
            line = int(mark[1])
            continue
        if (name, line) in wanted:
            positions[name, line].append((pos, text))
        line += 1

    file = tu.get_file(str(pp))
    def judge(case):
        word = case['word']
        src, n = sdk[case['file']], int(case['line'])
        original = lines(src)[n - 1]
        if unique_token(original, word) != int(case['column']):
            return 'ambiguous_source', ''
        mapped = positions[src, n]
        if len(mapped) != 1:
            return 'absent_or_multiple', ''
        physical, text = mapped[0]
        col = unique_token(text, word)
        if not col:
            return 'absent_or_expanded', ''
        point = ci.SourceLocation.from_position(tu, file, physical, col)
        cursor = ci.Cursor.from_location(tu, point)
        if not cursor or cursor.spelling != word or not cursor.referenced:
            return 'no_direct_binding', ''
        decl = cursor.referenced
        if decl.spelling != word or not decl.location.file:
            return 'no_direct_binding', ''
        path, num, column = location(decl)
        if not path.is_file() or path == pp or not num:
            return 'unmapped_target', ''
        # Never transfer a post-expansion column to the original header.
        target_col = unique_token(lines(path)[num - 1], word)
        if not target_col or unique_token(lines(pp)[decl.location.line - 1], word) != column:
            return 'ambiguous_target', ''
        if path == src and num == n:
            return 'self', ''
        target = f'{path.as_posix().lower()}:{num}:{target_col}'
        if case['targets'].split(' | ') == [target]:
            return 'single_target_agrees', target
        if target in case['targets'].split(' | '):
            return 'one_of_several', target
        if target in case['reference'].split(' | '):
            return 'historical_reference', target
        return 'different_binding', target

    counts = Counter()
    with (root / 'expanded-bindings.csv').open('w', encoding='utf-8-sig', newline='') as fp:
        writer = csv.DictWriter(fp, fieldnames=[*cases[0], 'evidence', 'msvc_binding'])
        writer.writeheader()
        for case in cases:
            evidence, target = judge(case)
            counts[evidence] += 1
            writer.writerow(dict(case, evidence=evidence, msvc_binding=target))
    print(counts)


if __name__ == '__main__':
    main()
