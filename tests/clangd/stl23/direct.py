"""Compare two independent C++23 frontends reading the same raw MSVC STL."""
import argparse
import json
from pathlib import Path
import re

from compare import CL, DEV, HERE, INC, LLVM, compiler, invoke
from inspect_ast import bindings
from microsoft import CHECKS, NATIVE, checked, digest

COMPILERS = ('msvc', 'clang')
MATH = ('__msvc_math.hpp', '__msvc_inttypes.hpp', '__msvc_stdlib.hpp')


def flags(cc, std='23'):
    options = compiler(cc, std)
    if cc == 'msvc':
        options.append('/Zc:preprocessor')
    return options


def identifiers(out):
    cases = {
        'composed': 'int café, 한, q\u0301, 中文;',
        'escaped': r'int caf\u00e9;',
        'non_nfc': 'int cafe\u0301;',
        'non_nfc_ucn': r'int cafe\u0301;',
        'non_nfc_hangul': 'int \u1112\u1161\u11ab;',
        'non_nfc_macro': '#define cafe\u0301 9',
        'literal': 'const char* s = "cafe\u0301";',
    }
    records = {}
    for name, source in cases.items():
        src = out / (name + '.cpp')
        src.write_text(source + '\n', encoding='utf8')
        for std in ('20', '23'):
            row = records[name + std] = {}
            for cc in COMPILERS:
                tag = cc + '-' + name + std
                rc, log = invoke(out, tag, [*flags(cc, std), '/Zs', src])
                row[cc] = 'rejected' if rc else 'accepted'
                if cc == 'clang' and name.startswith('non_nfc') and std == '23':
                    if not rc or b'(NFC)' not in log:
                        raise ValueError(tag + ' missed NFC diagnostic')
                elif rc and (cc == 'clang' or not name.startswith('non_nfc')):
                    raise ValueError(tag + ' unexpectedly rejected')
    return records


def inventory(out):
    names = sorted(set(re.findall(r'^#define (__cpp_lib_\w+)',
                                  (INC / 'yvals_core.h').read_text(encoding='utf-8-sig'), re.M)))
    names += ['_MSVC_LIBC_MATH', '__clang__']
    src = out / 'version.cpp'
    src.write_text('#include <version>\n' + ''.join(
        f'#ifdef {n}\nFEATURE_{n} {n}\n#endif\n' for n in names), encoding='utf8')
    expected = json.loads((HERE / 'msvc23.json').read_bytes())
    versions = {}
    for cc in COMPILERS:
        for std in ('20', '23'):
            for mode, opts in [('default', []), ('on', ['/Zc:cmath']), ('off', ['/Zc:cmath-']),
                               ('on-off', ['/Zc:cmath', '/Zc:cmath-']),
                               ('off-on', ['/Zc:cmath-', '/Zc:cmath'])]:
                key = cc + std + '-' + mode
                data = checked(out, key, [*flags(cc, std), *opts, '/EP', src])
                table = dict(re.findall(r'FEATURE_(\w+)\s+(\d+)L?', data.decode('ascii', 'ignore')))
                if ('__clang__' in table) != (cc == 'clang'):
                    raise ValueError(key + ' compiler identity')
                enabled = mode in ('on', 'off-on')
                for macro, active in [('_MSVC_LIBC_MATH', enabled),
                                      ('__cpp_lib_constexpr_cmath', enabled and std == '23'),
                                      ('__cpp_lib_start_lifetime_as', std == '23')]:
                    if (macro in table) != active:
                        raise ValueError((key, macro, table.get(macro)))
                versions[key] = table
    (out / 'macros.json').write_text(json.dumps(versions, indent=2), encoding='utf8')
    for key, table in versions.items():
        if key.startswith('msvc'):
            other = versions[key.replace('msvc', 'clang')]
            differences = {k: (table.get(k), other.get(k)) for k in table.keys() | other.keys()
                           if k.startswith('__cpp_lib_') and table.get(k) != other.get(k)}
            if differences:
                raise ValueError((key, differences))
    for cc in COMPILERS:
        before, after = (versions[cc + s + '-on'] for s in ('20', '23'))
        delta = {k: v for k, v in after.items() if before.get(k) != v and k.startswith('__cpp_lib_')}
        if delta != expected:
            raise ValueError((cc, delta.items() ^ expected.items()))
    return len(expected)


def invalid_math(out):
    cases = {
        'null_exponent': 'std::frexp(1., nullptr)',
        'null_whole': 'std::modf(-1., static_cast<double*>(nullptr))',
        'null_quotient': 'std::remquo(1., 3., nullptr)',
        'domain': 'std::fmod(1., 0.)',
        'overflow': 'std::lround(0x1p40)',
        'zero_log': 'std::ilogb(0.)',
        'scale_range': 'std::scalbn(1., 20000)',
    }
    for name, expr in cases.items():
        src = out / (name + '.cpp')
        src.write_text(f'#include <cmath>\nconstexpr auto v = {expr};\n', encoding='utf8')
        for cc in COMPILERS:
            tag = cc + '-' + name
            rc, log = invoke(out, tag, [*flags(cc), '/Zc:cmath', '/Zs', src])
            diagnostic = b'C2131' if cc == 'msvc' else b'must be initialized by a constant expression'
            if not rc or diagnostic not in log:
                raise ValueError(tag + ' expected a constant-expression diagnostic')
    return list(cases)


def union_members(out):
    # [meta.member] restricts corresponding members to standard-layout
    # struct types. Keep the vendor result rather than using it as an oracle.
    src = out / 'union.cpp'
    src.write_text("""#include <type_traits>
#include <cstdio>
union U { int i; float f; };
static_assert(std::is_pointer_interconvertible_with_class(&U::i));
static_assert(std::is_pointer_interconvertible_with_class(&U::f));
constexpr bool result = std::is_corresponding_member(&U::i, &U::i);
int main() { std::printf("%d", int(result)); }
""", encoding='utf8')
    results = {}
    for cc in COMPILERS:
        tag = cc + '-union'
        checked(out, tag, [*flags(cc), '/Fe:' + tag + '.exe', '/Fo:' + tag + '.obj', src])
        results[cc] = int(checked(out, tag + '-run', [out / (tag + '.exe')]))
    if results['clang'] != 0:
        raise ValueError(('union is not a standard-layout struct', results))
    return results


def build(out, report):
    manifest = json.loads((NATIVE / 'manifest.json').read_bytes())
    if INC != Path(manifest['vc']):
        raise ValueError('MSVC toolset mismatch')
    files = {Path(entry['path']) for entry in manifest['files']}
    for entry in manifest['files']:
        info = Path(entry['path']).stat()
        if (info.st_size, info.st_mtime_ns) != (entry['size'], entry['time']):
            raise ValueError('STL changed ' + entry['path'])
    sources = (NATIVE / 'all.cpp', HERE / 'features.cpp')
    src = out / 'full.cpp'
    src.write_text('\n'.join(f'#include "{p.as_posix()}"' for p in sources) + CHECKS + """
#if defined(__clang__) != defined(__clang_major__)
#error compiler identity changed
#endif
static_assert(std::isfinite(1.0) && !std::isnan(0.0f));
static_assert(std::isgreater(2.0L, 1) && std::isless(0, 1.0f));
""", encoding='utf8')
    report['inputs'] = {str(p): digest(p) for p in (*sources, src)}
    commands = {cc: [*flags(cc), '/Zc:cmath'] for cc in COMPILERS}
    report['commands'] = {cc: list(map(str, cmd)) for cc, cmd in commands.items()}
    report['includes'] = {}
    outputs = {}
    for cc, args in commands.items():
        log = checked(out, cc + '-build', [*args, '/showIncludes', '/Fe:' + cc + '.exe',
                                           '/Fo:' + cc + '.obj', src])
        paths = {Path(p.strip()) for p in re.findall(r'[A-Za-z]:[\\/][^\r\n]*',
                                                      log.decode('utf8', 'replace'))}
        report['includes'][cc] = dict(count=len(files & paths),
                                      excluded=sorted(p.name for p in files - paths))
        for name in MATH:
            if INC / name not in paths:
                raise ValueError((cc, 'math header not selected', name))
        outputs[cc] = checked(out, cc + '-run', [out / (cc + '.exe')])
        print(cc, report['includes'][cc], outputs[cc].decode('utf8').strip(), flush=True)
    if outputs['msvc'] != outputs['clang'] or not outputs['msvc']:
        raise ValueError('runtime output mismatch or missing')
    report['identical_stdout'] = outputs['clang'].decode('utf8').strip()
    ast = out / 'full.ast'
    for stage, options in [('semantic', ['/Zs']),
                           ('archive', ['/clang:-emit-ast', '/clang:-Xclang',
                                        '/clang:-fpch-instantiate-templates', '/Fofull.ast'])]:
        log = checked(out, stage, [*commands['clang'], *options, src])
        report[stage] = dict(errors=log.count(b'error:'), warnings=log.count(b'warning:'))
    report['archive'].update(sha256=digest(ast), bytes=ast.stat().st_size,
                             reference_records=bindings(ast))
    if report['inputs'] != {str(p): digest(p) for p in (*sources, src)}:
        raise ValueError('source changed during comparison')
    print('AST', report['archive'])


def check_clangd(out, report):
    src = str(out / 'full.cpp')
    entry = dict(directory=str(out), file=src, arguments=report['commands']['clang'] + ['/c', src])
    (out / 'compile_commands.json').write_text(json.dumps([entry], indent=2), encoding='utf8')
    server = LLVM.with_name('clangd-dev.exe')
    log = checked(out, 'clangd-check', [server, '--check=' + src, '--compile-commands-dir=' + str(out),
                                      '--enable-config=0', '--background-index=0', '-j=2', '--log=info'])
    for marker in (b'Compile command from CDB', b'_MSVC_LIBC_MATH=1', b'Building AST',
                   b'All checks completed, 0 errors'):
        if marker not in log:
            raise ValueError(('missing clangd check', marker))
    return dict(binary=digest(server), errors=0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('out', type=Path)
    out = parser.parse_args().out.resolve()
    if not out.is_relative_to(DEV.resolve()):
        raise ValueError('use a build/dev/native output directory')
    out.mkdir(parents=True)
    report = {'binaries': {str(p): digest(p) for p in (CL, LLVM, LLVM.with_name('libclang.dll'))}}
    try:
        report['identifiers'] = identifiers(out)
        print('Identifier pairs', len(report['identifiers']), flush=True)
        report['cxx23_delta'] = inventory(out)
        print('C++23 delta', report['cxx23_delta'], flush=True)
        report['rejected_math'] = invalid_math(out)
        report['union_corresponding_member'] = union_members(out)
        print('Union results', report['union_corresponding_member'], flush=True)
        build(out, report)
        report['clangd'] = check_clangd(out, report)
        report['passed'] = True
    finally:
        (out / 'result.json').write_text(json.dumps(report, indent=2), encoding='utf8')


if __name__ == '__main__':
    main()
