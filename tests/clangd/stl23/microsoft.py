"""Require a verified native MSVC C++23 input before asking dev Clang to parse it."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re

from compare import CL, DEV, FLAGS, HERE, INC, LLVM, ROOT, invoke
from inspect_ast import bindings

NATIVE = ROOT / 'build/mkvoc_type_probe/stdlib-f12/native'
CL_FLAGS = [CL, *FLAGS, '/Zc:cmath', '/Zc:preprocessor']
CHECKS = """
#ifndef __cpp_lib_start_lifetime_as
#error lifetime disabled
#endif
#ifndef __cpp_lib_constexpr_cmath
#error constexpr math disabled
#endif
static_assert(__cplusplus == 202302L && _MSVC_LANG == 202302L && _HAS_CXX23 && !_HAS_CXX26);
static_assert(std::fpclassify(0.0L) == FP_ZERO && std::isless(1.0f, 2.0f));
static_assert(std::floor(-1.25) == -2.0 && std::abs(-3.5f) == 3.5f);
int* lifetime_probe(void* raw) { return std::start_lifetime_as<int>(raw); }
int* array_probe(void* raw) { return std::start_lifetime_as_array<int>(raw, 2); }
struct Left { int x; int y; };
struct Right { int a; int b; char c; };
static_assert(std::is_pointer_interconvertible_with_class(&Left::x));
static_assert(!std::is_pointer_interconvertible_with_class(&Left::y));
static_assert(std::is_corresponding_member(&Left::y, &Right::b));
static_assert(!std::is_corresponding_member(&Left::x, &Right::b));
static_assert(std::ceil(0.5) == 1 && std::trunc(-1.9f) == -1 && std::round(-1.5L) == -2);
static_assert(std::is_same_v<decltype(std::start_lifetime_as<int>(
    static_cast<const volatile void*>(nullptr))), const volatile int*>);
struct RuntimeLifetime {
    RuntimeLifetime() {
        alignas(int) unsigned char raw[sizeof(int) * 2]{};
        *lifetime_probe(raw) = 13;
        int n = 1;
        int* p = std::start_lifetime_as_array<int>(raw, ++n);
        if (n != 2 || p[0] != 13) std::abort();
    }
} check_lifetime;
"""


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def checked(out, tag, command):
    rc, data = invoke(out, tag, command)
    if rc or b'D9002' in data:
        raise RuntimeError(f'{tag} failed or ignored an option. Check {out / (tag + ".log")}')
    return data


def prepare(out):
    out.mkdir(parents=True)
    manifest = json.loads((NATIVE / 'manifest.json').read_bytes())
    if INC != Path(manifest['vc']):
        raise ValueError('MSVC toolset mismatch')
    files = {Path(row['path']) for row in manifest['files']}
    for row in manifest['files']:
        stat = Path(row['path']).stat()
        if (stat.st_size, stat.st_mtime_ns) != (row['size'], row['time']):
            raise ValueError('STL changed ' + row['path'])
    names = sorted(set(re.findall(r'^#define (__cpp_lib_\w+)',
                                  (INC / 'yvals_core.h').read_text(encoding='utf-8-sig'), re.M)))
    probe = '#include <version>\n' + ''.join(
        f'#ifdef {n}\nFEATURE_{n} {n}\n#endif\n' for n in names)
    (out / 'version.cpp').write_text(probe, encoding='utf8')
    versions = {}
    for std in ('20', '23'):
        data = checked(out, 'v' + std, [*CL_FLAGS, '/std:c++' + std, '/EP', 'version.cpp'])
        versions[std] = dict(re.findall(r'FEATURE_(__cpp_lib_\w+)\s+(\d+)L?', data.decode('ascii', 'ignore')))
    delta = {k: v for k, v in versions['23'].items() if versions['20'].get(k) != v}
    (out / 'delta.json').write_text(json.dumps(delta, indent=2), encoding='utf8')
    expected = json.loads((HERE / 'msvc23.json').read_bytes())
    if not versions['20'] or delta != expected:
        raise ValueError('C++23 feature inventory changed. Inspect delta.json before parsing.')
    source = '\n'.join(f'#include "{p.as_posix()}"' for p in (NATIVE / 'all.cpp', HERE / 'features.cpp'))
    (out / 'full.cpp').write_text(source + CHECKS, encoding='utf8')
    cl = [*CL_FLAGS, '/std:c++23']
    checked(out, 'preprocess', [*cl, '/P', '/Fifull.ii', 'full.cpp'])
    pp = out / 'full.ii'
    text = pp.read_text(encoding='utf-8-sig')
    if re.search(r'^\s*#\s*(include|if|define)\b', text, re.M):
        raise ValueError('Unexpanded preprocessor directives')
    inputs = {Path(p.replace('\\\\', '\\')) for p in re.findall(r'^#line \d+ "([^"]+)"', text, re.M)}
    skipped = sorted(p.name for p in files - inputs)
    if skipped != ['corecrt_math.h', 'inttypes.h', 'math.h', 'stdlib.h']:
        raise ValueError(('Unexpected UCRT selection', skipped))
    for name in ('__msvc_math.hpp', '__msvc_stdlib.hpp', '__msvc_inttypes.hpp'):
        if INC / name not in inputs:
            raise ValueError(name)
    for name in ('__builtin_start_lifetime_as<', '__builtin_start_lifetime_as_array<',
                 '__builtin_fpclassifyf', '__is_corresponding_member(', 'lifetime_probe('):
        if name not in text:
            raise ValueError('Not enabled: ' + name)
    checked(out, 'msvc', [*cl, '/Fe:msvc.exe', 'full.cpp'])
    checked(out, 'msvc-run', [out / 'msvc.exe'])
    checked(out, 'msvc-expanded', [*cl, '/Zs', pp])
    evidence = dict(cl=list(map(str, cl)), macros=len(delta), included=len(files & inputs),
                    excluded=skipped, sha256=digest(pp), bytes=pp.stat().st_size,
                    headers=sorted(map(str, files & inputs)))
    (out / 'verified.json').write_text(json.dumps(evidence, indent=2), encoding='utf8')
    print('MSVC verified', len(delta), 'features', len(files & inputs), 'headers', digest(pp), flush=True)


def parse(out, label):
    pp = out / 'full.ii'
    verified = json.loads((out / 'verified.json').read_bytes())
    if digest(pp) != verified['sha256']:
        raise ValueError('MSVC input changed')
    # MSVC /P leaves __pragma in the byte stream. Clang's cpp-output mode
    # disables its built-in preprocessing operators. No includes or branches
    # remain, and no source rewriting or compatibility macros are injected.
    command = [LLVM, '-x', 'c++', '-std=c++23', '-fms-extensions', '-fms-compatibility',
               '-fms-compatibility-version=' + '.'.join(INC.parent.name.split('.')[:2]).replace('14.', '19.', 1),
               '-fno-delayed-template-parsing', '-ferror-limit=0', '-fno-color-diagnostics', pp]
    report = dict(input=digest(pp), clang=digest(LLVM), command=list(map(str, command)))
    ast = out / (label + '.ast')
    if ast.exists():
        raise FileExistsError(ast)
    for name, options in [('semantic', ['-fsyntax-only']), ('archive', ['-Xclang', '-fpch-instantiate-templates', '-emit-ast', '-o', ast])]:
        code, log = invoke(out, label + '-' + name, [*command, *options])
        lines = log.decode('utf8', 'replace').splitlines()
        errors = [l for l in lines if re.search(r': (?:fatal )?error:', l)]
        warnings = Counter(l.split('[')[-1].rstrip(']') for l in lines if ': warning: ' in l)
        report[name] = dict(exit=code, errors=errors, warnings=warnings)
        print(name, code, len(errors), 'errors', sum(warnings.values()), 'warnings', flush=True)
    passed = not any(report[k]['exit'] or report[k]['errors'] for k in ('semantic', 'archive'))
    if passed:
        checked(out, label + '-reload', [LLVM, '-cc1', '-ast-dump-all', '-ast-dump-filter=lifetime_probe', ast])
        dump = (out / (label + '-reload.log')).read_bytes()
        if not all(token in dump for token in (b'lifetime_probe', b'CallExpr', b"'int *'", b"'start_lifetime_as'")):
            raise ValueError('Missing bound lifetime call after reload')
        # Check the compiler and runtime on the same expanded bytes as the AST.
        exe = out / (label + '.exe')
        checked(out, label + '-build', [LLVM, '--driver-mode=cl', *FLAGS, '/std:c++23',
                '/clang:-fno-delayed-template-parsing', '/Fe:' + str(exe),
                '/Fo:' + str(exe.with_suffix('.obj')), pp])
        output = checked(out, label + '-run', [exe])
        if output != (out / 'msvc-run.log').read_bytes():
            raise ValueError('Runtime output differs from MSVC')
        report['identical_stdout'] = output.decode('utf8').strip()
        report['archive']['sha256'] = digest(ast)
        report['archive']['reference_records'] = bindings(ast)
    (out / (label + '.json')).write_text(json.dumps(report, indent=2), encoding='utf8')
    return int(not passed)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('out', type=Path)
    parser.add_argument('--replay', help='reuse the MSVC-verified input and name this new run')
    args = parser.parse_args()
    out = args.out.resolve()
    if not out.is_relative_to(DEV.resolve()):
        raise ValueError('use a build/dev/native output directory')
    if args.replay and not re.fullmatch(r'[\w-]+', args.replay):
        raise ValueError('invalid replay name')
    if not args.replay:
        prepare(out)
    raise SystemExit(parse(out, args.replay or 'clang'))
