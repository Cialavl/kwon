"""Run in the x64 MSVC developer shell, against the project dev Clang only."""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
DEV = ROOT / 'build/dev/native'
INC = Path(os.environ['VCToolsInstallDir']) / 'include'
CL = Path(shutil.which('cl.exe')).resolve()
LLVM = DEV / 'clangd/bin/clang.exe'
FLAGS = ['/nologo', '/TP', '/MT', '/EHsc', '/utf-8', '/permissive-', '/Zc:__cplusplus']


def invoke(out, name, cmd):
    process = subprocess.run(cmd, cwd=out, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, timeout=180)
    (out / (name + '.log')).write_bytes(process.stdout)
    return process.returncode, process.stdout


def compiler(cc, standard):
    if cc == 'msvc':
        return [CL, *FLAGS, '/std:c++' + standard]
    return [LLVM, '--driver-mode=cl', *FLAGS, '/std:c++' + standard,
            '/clang:-fno-delayed-template-parsing', '/clang:-Werror=unused-command-line-argument']


def macros(out):
    names = sorted(set(re.findall(r'^#define (__cpp_lib_\w+)', (INC / 'yvals_core.h').read_text(
        encoding='utf-8-sig'), re.M)))
    probe = out / 'version.cpp'
    probe.write_text('#include <version>\n' + ''.join(
        f'#ifdef {n}\nSTL_{n} {n}\n#endif\n' for n in names), encoding='utf8')
    data = {}
    for cc in ('msvc', 'clang'):
        for std in ('20', '23'):
            label = cc + std
            rc, text = invoke(out, label, [*compiler(cc, std), '/EP', probe])
            if rc:
                raise RuntimeError('preprocessing ' + label)
            data[label] = dict(re.findall(r'STL_(__cpp_lib_\w+)\s+(\d+)L?', text.decode('ascii', 'ignore')))
            if '__cpp_lib_ranges' not in data[label]:
                raise ValueError('missing <version> output ' + label)
    diff = []
    with (out / 'macros.csv').open('w', newline='', encoding='utf8') as fp:
        writer = csv.writer(fp)
        writer.writerow(['macro', *data])
        for n in names:
            if any(data[cc + '23'].get(n) != data[cc + '20'].get(n) for cc in ('msvc', 'clang')):
                writer.writerow([n, *(d.get(n, '') for d in data.values())])
                if data['msvc23'].get(n) != data['clang23'].get(n):
                    diff.append(n)
    print('C++23 macro differences', diff)
    return diff


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('out', type=Path)
    args = cli.parse_args()
    out = args.out.resolve()
    if not out.is_relative_to(DEV.resolve()):
        raise ValueError('use a build/dev/native output directory')
    out.mkdir(parents=True)
    result = dict(binaries={str(f): hashlib.sha256(f.read_bytes()).hexdigest() for f in (CL, LLVM)})
    result['macro_differences'] = macros(out)
    cases = result['cases'] = {}
    positive = ('features', 'math', 'lifetime', 'cmath', 'builtin_lifetime', 'builtin_members')
    for name in positive:
        cases[name] = {}
        for cc in ('msvc', 'clang'):
            tag = cc + '-' + name
            command = compiler(cc, '23')
            if name == 'cmath':
                command.append('/Zc:cmath')
            command += ['/Fe:' + tag + '.exe', '/Fo:' + tag + '.obj', HERE / (name + '.cpp')]
            rc, log = invoke(out, tag, command)
            report = dict(command=list(map(str, command)), compile=rc)
            if not rc:
                code, output = invoke(out, tag + '-run', [out / (tag + '.exe')])
                report.update(exit=code, stdout=output.decode('utf8', 'replace'))
            cases[name][cc] = report
            print(tag, rc, report.get('exit'), flush=True)
    for name, bad in [('arity', '__builtin_islessf(1.f)'),
                      ('pointer', '__builtin_isgreaterl(nullptr, 1.L)'),
                      ('classification', '__builtin_fpclassifyf(0,1,2,3,4,nullptr)'),
                      ('bad_count', '__builtin_start_lifetime_as_array<int>((void*)0, nullptr) != nullptr')]:
        source = out / (name + '.cpp')
        source.write_text('int probe() { return ' + bad + '; }\n', encoding='utf8')
        cases[name] = {}
        for cc in ('msvc', 'clang'):
            code, output = invoke(out, cc + '-' + name, [*compiler(cc, '23'), '/Zs', source])
            cases[name][cc] = dict(compile=code)
        print(name, cases[name])
    (out / 'result.json').write_text(json.dumps(result, indent=2), encoding='utf8')
    failed = [name for name, pair in cases.items() if name in positive and
              (any(d.get('exit') != 0 for d in pair.values()) or
               pair['clang']['stdout'] != pair['msvc']['stdout'])]
    print('Unmatched', failed)
    return int(bool(failed) or any(not d['compile'] for name in ('arity', 'pointer', 'classification', 'bad_count')
                                   for d in cases[name].values()) or bool(result['macro_differences']))


if __name__ == '__main__':
    raise SystemExit(main())
