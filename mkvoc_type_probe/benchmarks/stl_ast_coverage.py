"""Persist and reopen Clang translation units for the frozen MSVC STL manifest."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'mkvoc_type_probe'))
from cpp_clang_api import CACHE
import os

DEV = ROOT / 'build/dev/native'
NATIVE = ROOT / 'build/mkvoc_type_probe/stdlib-f12/native'


def feature_bindings(ci, tu, path):
    """Record declared targets and expression types, including static_assert bodies."""
    result = []
    kinds = (ci.CursorKind.CALL_EXPR.value, ci.CursorKind.DECL_REF_EXPR.value,
             ci.CursorKind.MEMBER_REF_EXPR.value)
    for decl in tu.cursor.get_children():
        if decl._kind_id in (501, 502, 503) or not decl.location.file or Path(decl.location.file.name) != path:
            continue
        for cursor in decl.walk_preorder():
            if cursor._kind_id not in kinds:
                continue
            target = cursor.referenced
            if not target or not target.location.file:
                continue
            result.append((cursor.location.line, cursor.spelling, cursor.type.spelling,
                           target.spelling, Path(target.location.file.name).name, target.location.line))
    required = [
        ('expected', 'transform transform_error'), ('bit', 'byteswap'),
        ('generator', 'yield_value initial_suspend final_suspend'), ('print', 'println'),
        ('mdspan', 'operator[]'), ('flat_map', 'at'), ('flat_set', 'size'),
        ('ranges', 'as_const as_rvalue cartesian_product chunk chunk_by enumerate join_with '
                   'repeat slide stride zip zip_transform adjacent'),
        ('algorithm', 'contains contains_subrange find_last fold_left starts_with ends_with shift_left'),
        ('functional', 'bind_back move_only_function'), ('charconv', 'to_chars from_chars'),
        ('utility', 'to_underlying forward_like unreachable'), ('bitset', 'flip count'),
        ('optional', 'and_then'), ('tuple', 'apply'), ('xutility', 'invoke_r'),
        ('type_traits', 'is_scoped_enum_v is_implicit_lifetime_v '
                        'reference_constructs_from_temporary_v reference_converts_from_temporary_v'),
        ('format', 'format'), ('stacktrace', 'current'), ('spanstream', 'span'),
        ('xmemory', 'allocate_at_least from_range'), ('__msvc_ranges_to.hpp', 'to'),
    ]
    missing = {(h, w) for h, names in required for w in names.split()} - {
        (h, name) for _, name, _, target, h, _ in result if name == target}
    if missing:
        raise ValueError(('missing C++23 bindings', sorted(missing)))
    if not any(name == 'operator[]' and header == 'mdspan' and typ == 'int'
               for _, name, typ, _, header, _ in result):
        raise ValueError('incorrect mdspan element type')
    return sorted(result)


def math_calls(ci, tu):
    """Collect the actual callees in the alternate SDK math overloads."""
    from collections import Counter
    names = ('fpclassify', 'isgreater', 'isgreaterequal', 'isless',
             'islessequal', 'islessgreater', 'isunordered')
    expected = {'__builtin_' + op + s: 5 if op == 'fpclassify' else 1
                for s in 'fl' for op in names}
    calls = Counter()
    for cursor in tu.cursor.walk_preorder():
        if cursor._kind_id != ci.CursorKind.CALL_EXPR.value:
            continue
        callee = cursor.referenced
        if not callee or callee.spelling not in expected:
            continue
        if not cursor.location.file or Path(cursor.location.file.name).name != '__msvc_math.hpp':
            continue
        args = list(cursor.get_arguments())
        name = callee.spelling
        fp = 'float' if name.endswith('f') else 'long double'
        types = ['int'] * 5 + [fp] if 'fpclassify' in name else [fp, fp]
        if cursor.type.spelling != 'int' or [a.type.spelling for a in args] != types:
            raise ValueError((name, cursor.type.spelling, [a.type.spelling for a in args]))
        calls[name] += 1
    if calls != expected:
        raise ValueError(('unexpected builtin calls', calls, expected))
    return dict(calls)


def parse_unit(ci, index, out, name, source, flags, files):
    path = out / (name + '.cpp')
    guard = '\n#if __cplusplus != 202302L || _MSVC_LANG != 202302L\n#error wrong standard\n#endif\n'
    path.write_text(source + guard, encoding='utf8')
    tu = index.parse(str(path), args=flags, options=ci.TranslationUnit.PARSE_DETAILED_PROCESSING_RECORD)
    errors = [str(d) for d in tu.diagnostics if d.severity >= d.Error]
    entered = {Path(i.include.name) for i in tu.get_includes() if i.include} & files
    evidence = dict(command=flags, errors=errors, entered=sorted(map(str, entered)))
    if not errors:
        archive = path.with_suffix('.ast')
        tu.save(str(archive))
        loaded = index.read(str(archive))
        # A serialized translation unit can omit its include event stream.
        # Verify physical file identities and usable source locations after reload.
        for header in entered:
            f = loaded.get_file(str(header))
            pos = ci.SourceLocation.from_position(loaded, f, 1, 1)
            if not pos.file or Path(pos.file.name) != header:
                raise ValueError(('file not restored', name, header))
        if name == 'cxx23':
            live = feature_bindings(ci, tu, path)
            restored = feature_bindings(ci, loaded, path)
            if live != restored:
                raise ValueError('C++23 bindings changed after reload')
            evidence['bindings'] = len(restored)
            with (out / 'bindings.csv').open('w', encoding='utf8', newline='') as fp:
                writer = csv.writer(fp)
                writer.writerow(['line', 'symbol', 'type', 'target', 'header', 'target_line'])
                writer.writerows(restored)
        if name == 'header-__msvc_math.hpp':
            evidence['calls'] = math_calls(ci, loaded)
            if evidence['calls'] != math_calls(ci, tu):
                raise ValueError('math AST changed after reload')
        evidence.update(archive=archive.name, bytes=archive.stat().st_size,
                        sha256=hashlib.sha256(archive.read_bytes()).hexdigest())
    print(name, len(entered), 'headers', len(errors), 'errors', errors[:1], flush=True)
    return evidence


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('run', type=Path, help='dev F12 replay folder containing input.json')
    cli.add_argument('--out', type=Path, required=True)
    args = cli.parse_args()
    manifest = json.loads((NATIVE / 'manifest.json').read_bytes())
    files = {Path(row['path']) for row in manifest['files']}
    for row in manifest['files']:
        st = Path(row['path']).stat()
        if (st.st_size, st.st_mtime_ns) != (row['size'], row['time']):
            raise ValueError('SDK changed ' + row['path'])
    replay = json.loads((args.run / 'input.json').read_bytes())
    sites = {Path(f['file']) for f in replay['files']}
    if not sites <= files:
        raise ValueError('F12 input outside frozen manifest')
    out = args.out.resolve()
    if not out.is_relative_to(DEV.resolve()):
        raise ValueError('use a build/dev/native output directory')
    out.mkdir(parents=True, exist_ok=False)
    binary_dir = DEV / 'clangd/bin'
    library = binary_dir / 'libclang.dll'
    dlls = os.add_dll_directory(str(binary_dir))
    bindings = next((CACHE / 'llvm18').glob('*.data/platlib'))
    sys.path.insert(0, str(bindings))
    import clang.cindex as ci
    sys.path.pop(0)
    ci.Config.set_library_file(str(library))
    index = ci.Index.create()
    print('dev libclang', library, hashlib.sha256(library.read_bytes()).hexdigest())
    sdk = DEV / 'clangd/lib/clang/23'
    flags = ['--driver-mode=cl', '/nologo', '/TP', '/std:c++23', '/MT',
             '/EHsc', '/utf-8', '/permissive-', '/clang:-resource-dir=' + str(sdk),
             '/clang:-ferror-limit=0']
    units = {}
    def add(name, source, extra=()):
        units[name] = parse_unit(ci, index, out, name, source, flags + list(extra), files)
        (out / 'units.json').write_text(json.dumps(units, indent=2), encoding='utf8')
    def missing():
        return files - {Path(p) for u in units.values() if 'archive' in u for p in u['entered']}

    add('all', (args.run / 'all.cpp').read_text(encoding='utf-8-sig'))
    # Keep the native intrinsics separate from Clang's own replacement headers.
    add('intrinsics', '#include <intrin.h>\n#include <immintrin.h>\n', ['/clang:-nobuiltininc'])
    for path in sorted(missing()):
        if path in missing():
            add('header-' + path.name, '#include "' + path.as_posix() + '"\n')
    add('cxx23', (ROOT / 'tests/clangd/stl23/features.cpp').read_text(encoding='utf8'),
        ['/clang:-fno-delayed-template-parsing'])
    with (out / 'coverage.csv').open('w', encoding='utf-8-sig', newline='') as fp:
        writer = csv.writer(fp)
        writer.writerow(['path', 'in_f12', 'verified_archives', 'units_with_errors'])
        for path in sorted(files):
            hits = [n for n, u in units.items() if path in map(Path, u['entered'])]
            writer.writerow([path, int(path in sites),
                             '|'.join(n for n in hits if 'archive' in units[n]),
                             '|'.join(n for n in hits if units[n]['errors'])])
    print(len(files) - len(missing()), '/', len(files), 'F12 headers', len(sites),
          'outstanding', [p.name for p in missing()])
    return int(bool(missing()) or any(u['errors'] for u in units.values()))


if __name__ == '__main__':
    raise SystemExit(main())
