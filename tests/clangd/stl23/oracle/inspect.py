"""Extract source facts for review. No LSP response or historical expectation is read."""
import argparse
import ctypes
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import sys
from functools import lru_cache

HERE = Path(__file__).resolve().parent
IDENT = re.compile(rb'[a-zA-Z_]\w*')
SPECIAL = {'__msvc_math.hpp', '__msvc_inttypes.hpp', '__msvc_stdlib.hpp'}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def require(test, message):
    if not test:
        raise ValueError(message)


@lru_cache(maxsize=None)
def source(path):
    return path.read_bytes().removeprefix(b'\xef\xbb\xbf').split(b'\n')


def token(path, line, column):
    row = source(path)[line - 1]
    match = IDENT.match(row, column - 1)
    if not match or (column > 1 and re.match(rb'\w', row[column - 2:column - 1])):
        return None, 0
    return match[0].decode(), 1 + len(row[:column - 1].decode().encode('utf-16-le')) // 2


def annotate(ci, tu, path):
    file = tu.get_file(str(path))
    loc = ci.SourceLocation.from_position
    rows = source(path)
    span = ci.SourceRange.from_locations(loc(tu, file, 1, 1), loc(tu, file, len(rows), len(rows[-1])+1))
    lib = ci.conf.lib
    buf, n = ctypes.POINTER(ci.Token)(), ctypes.c_uint()
    lib.clang_tokenize(tu, span, ctypes.byref(buf), ctypes.byref(n))
    try:
        cursors = (ci.Cursor * n.value)()
        lib.clang_annotateTokens(tu, buf, n.value, cursors)
        for i in range(n.value):
            item = buf[i]
            if item.kind == ci.TokenKind.IDENTIFIER:
                item._tu = tu
                cur = cursors[i]
                cur._tu = tu
                yield item, cur
    finally:
        lib.clang_disposeTokens(tu, buf, n.value)


def kind(cur):
    try:
        return cur.kind.name
    except ValueError:
        return f'CX{cur._kind_id}'


def inspect(ci, files, resource, units, wanted, out):
    names = {p: h for h, p in files.items()}
    extra = {}
    spaces = {}

    @lru_cache(maxsize=None)
    def label(path):
        if path in names:
            return names[path]
        if path.is_relative_to(resource):
            h = '@clang/lib/clang/23/' + path.relative_to(resource).as_posix().lower()
            extra[h] = digest(path.read_bytes())
            return h

    def physical(loc, word):
        if loc.file:
            p = Path(loc.file.name)
            h = label(p)
            if h:
                spelling, col = token(p, loc.line, loc.column)
                if spelling == word:
                    return f'{h}:{loc.line}:{col}'

    def binding(ref, word):
        # The template cursor is at "template". The nested alias owns the name.
        if kind(ref) == 'TYPE_ALIAS_TEMPLATE_DECL':
            alias = next((c for c in ref.get_children()
                          if kind(c) == 'TYPE_ALIAS_DECL' and c.spelling == word), None)
            if alias:
                return [kind(ref), physical(alias.location, word), None]
        loc = ref.location
        at = physical(loc, word)
        if at is None and loc.file:
            file, line, col = ci.c_object_p(), ctypes.c_uint(), ctypes.c_uint()
            ci.conf.lib.clang_getSpellingLocation(loc, ctypes.byref(file), ctypes.byref(line),
                                                 ctypes.byref(col), None)
            if file:
                path = Path(ci.File(file).name)
                h = label(path)
                if h:
                    name, c = token(path, line.value, col.value)
                    if name == word:
                        at = f'{h}:{line.value}:{c}'
        definition = ref.get_definition() if kind(ref) not in ('MACRO_DEFINITION', 'NAMESPACE') else None
        body = physical(definition.location, word) if definition else None
        return [kind(ref), at, body if body != at else None]

    for h, points in wanted.items():
        tu = units.get(h, units['all'])
        path = files[h]
        for tok, cur in annotate(ci, tu, path):
            loc = tok.location
            word, col = token(path, loc.line, loc.column)
            at = f'{h}:{loc.line}:{col}'
            if kind(cur) == 'NAMESPACE' and word == cur.spelling and cur.location.offset == loc.offset:
                spaces[at] = cur.get_usr()
            if at not in points:
                continue
            require(points[at] == word == tok.spelling, at)
            k = kind(cur)
            ref = None if k.startswith('CX') or k in ('INVALID_FILE', 'NO_DECL_FOUND', 'NOT_IMPLEMENTED',
                                                      'INVALID_CODE') else cur.referenced
            if not ref or ref.spelling.split('<')[0] != word:
                cursor = ci.Cursor.from_location(tu, loc)
                if not kind(cursor).startswith('CX'):
                    direct = cursor.referenced
                    if direct and direct.spelling.split('<')[0] == word:
                        k, ref = kind(cursor), direct
            decls = []
            if ref and ref.spelling.split('<')[0] == word:
                if kind(ref) == 'OVERLOADED_DECL_REF':
                    lib = ci.conf.lib
                    decls = [binding(lib.clang_getOverloadedDecl(ref, i), word)
                             for i in range(lib.clang_getNumOverloadedDecls(ref))]
                    decls.sort(key=lambda x: (x[0], x[1] or '', x[2] or ''))
                    k = 'LOOKUP'
                else:
                    decls = [binding(ref, word)]
                    if kind(ref) == 'NAMESPACE' and decls[0][1]:
                        spaces[decls[0][1]] = ref.get_usr()
            print(json.dumps([at, k, decls], separators=(',', ':')), file=out)
    return extra, spaces


def main():
    parser = argparse.ArgumentParser()
    for name in ('wheel', 'dll', 'runtime', 'resource', 'paths', 'work'):
        parser.add_argument('--'+name, type=Path, required=True)
    parser.add_argument('--internal-check', action='store_true')
    parser.add_argument('--model', choices=['wide', 'narrow'])
    args = parser.parse_args()
    spec = json.loads((HERE / 'source.json').read_bytes())
    require(digest(args.dll.read_bytes()) == spec['libclang'], 'wrong libclang')
    require(digest(args.wheel.read_bytes()) == spec['wheel'], 'wrong bindings')
    sys.path.insert(0, str(args.wheel / 'libclang-18.1.1.data/platlib'))
    import clang.cindex as ci
    ci.Config.set_library_file(str(args.dll.resolve()))
    runtime = os.add_dll_directory(str(args.runtime.resolve()))
    files = {h: Path(p) for h, p in json.loads(args.paths.read_bytes())['byName'].items()}
    require({h: digest(p.read_bytes()) for h, p in files.items()} == spec['headers'], 'SDK changed')
    data = gzip.decompress((HERE / 'positions.jsonl.gz').read_bytes())
    require(digest(data) == spec['positions'], 'wrong positions')
    wanted = {}
    for row in data.splitlines():
        _, at, word = json.loads(row)
        wanted.setdefault(at.split(':')[0], {})[at] = word
    idx = ci.Index.create()
    args.work.mkdir(parents=True, exist_ok=True)
    src = str(args.work.resolve() / 'all.cpp')
    resource = args.resource.resolve()

    def parse(code, extra=()):
        unit = idx.parse(src, args=[*spec['flags'], '-resource-dir='+str(resource), *extra],
                         unsaved_files=[(src, code)], options=1)
        errors = [str(d) for d in unit.diagnostics if d.severity >= ci.Diagnostic.Error]
        require(not errors, errors[:3])
        return unit

    code = ''.join('#include <' + h + '>\r\n' for h in spec['includes'])
    require(digest(code.encode()) == spec['source'], 'aggregate source differs')
    if args.model:
        from witness import samples
        samples(ci, parse, code, files, wanted, token, HERE.parents[3] / 'tools/probes/sdk_samples',
                args.work, args.model)
        runtime.close()
        return
    if args.internal_check:
        # Separate counterfactual witness, never merged into the active context.
        tu = parse(code, ['-D_ENABLE_STL_INTERNAL_CHECK=1'])
        subset = {}
        for h, points in wanted.items():
            for at, word in points.items():
                row = source(files[h])[int(at.split(':')[1]) - 1].strip()
                if row.startswith((b'_STL_INTERNAL_STATIC_ASSERT(', b'_STL_INTERNAL_CHECK(')):
                    subset.setdefault(h, {})[at] = word
        included = {Path(e.include.name) for e in tu.get_includes()}
        require(all(files[h] in included for h in subset), 'internal check context')
        with (args.work / 'internal.jsonl').open('w', encoding='utf8', newline='\n') as out:
            inspect(ci, files, resource, {'all': tu}, subset, out)
        runtime.close()
        return
    tu = parse(code)
    units = {'all': tu, 'included': {Path(e.include.name) for e in tu.get_includes()}}
    for h in sorted(SPECIAL & wanted.keys()):
        units[h] = parse(f'#include <{h}>\n')
    # The resource directory shadows these MSVC headers. The second context
    # uses their physical owner, not Clang's declarations of the same name.
    intrinsics = parse('#include <intrin.h>\n', ['-nobuiltininc'])
    included = {Path(e.include.name) for e in intrinsics.get_includes()}
    for h in sorted(wanted):
        if files[h] in units['included'] or h in units:
            continue
        if files[h] in included and 'intrin' in h:
            units[h] = intrinsics
        elif h in ('stdarg.h', 'stddef.h', 'iso646.h'):
            units[h] = parse(f'#include <{h}>\n', ['-nobuiltininc'])
        else:
            raise ValueError(f'No source context for {h}')
    with (args.work / 'facts.jsonl').open('w', encoding='utf8', newline='\n') as out:
        extra, spaces = inspect(ci, files, resource, units, wanted, out)
    (args.work / 'resource.json').write_text(json.dumps(extra, sort_keys=True), encoding='utf8')
    (args.work / 'namespaces.json').write_text(json.dumps(spaces, sort_keys=True), encoding='utf8')
    runtime.close()


if __name__ == '__main__':
    main()
