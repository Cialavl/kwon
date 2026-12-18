"""Run existing syntax examples before focused clangd checks. No project build."""
import argparse
import json
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[2]
PROBE = ROOT / 'mkvoc_type_probe'
sys.path[:0] = [str(PROBE), str(PROBE / 'cppreference'), str(ROOT / 'tests/protocol')]
from ast_cases import run_cases
from cpp_ast import Parser
from controls import CASES, INTERFACES, shape_checks
from corpus import put
from analyze import analyze, clean
from cases import navigation


def clangd_navigation():
    # The P2 wire protocol called the declaration operation 'definition'.
    # Keep both original assertions and check native F12 at the same calls.
    batches = list(navigation())
    bodies = {(r['path'], r['version'], r['line'], r['character']): expected
              for batch in batches for _, r, expected in batch
              if r['op'] == 'implementation' and expected.get('value')}
    for batch in batches:
        for name, request, expected in batch:
            site = tuple(request[k] for k in ('path', 'version', 'line', 'character'))
            if request['op'] == 'definition' and site in bodies:
                yield [(name + ' declaration', dict(request, op='declaration'), expected)]
                yield [(name + ' F12', dict(request, files=[], closed=[]), bodies[site])]
            else:
                yield [(name, request, expected)]


def examples():
    dest = ROOT / 'build/dev/native/p3/syntax-controls'
    files = {}
    with Parser() as parser:
        original = run_cases(parser)
        print(f'PASS editor syntax {len(original)}', flush=True)
        for name, (kinds, source) in CASES.items():
            file = dest / (name + ('.ixx' if name in INTERFACES else '.cpp'))
            put(file, source.lstrip().encode('utf8'))
            files[name] = file
            row = analyze(parser, file)
            missing = set(kinds.split()).difference(row.get('kinds', {}))
            if not clean(row) or missing:
                raise AssertionError((name, missing, row.get('error'), row.get('first')))
    for name, passed in shape_checks(files).items():
        if not passed:
            raise AssertionError(name)
    print(f'PASS cppreference C++23 syntax {len(files)}', flush=True)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    group = cli.add_mutually_exclusive_group()
    group.add_argument('--examples-only', action='store_true')
    group.add_argument('--case', choices=['nested', 'stdlib', 'overload', 'lambda'])
    args = cli.parse_args()
    examples()
    if args.examples_only:
        return
    selected = [args.case] if args.case else []
    subprocess.run(['node', 'tests/clangd/msvc.js', *selected], cwd=ROOT, check=True)
    if not args.case:
        subprocess.run(['node', 'tests/clangd/modules.js'], cwd=ROOT, check=True)
        subprocess.run(['node', 'tests/clangd/navigation.js'], cwd=ROOT, check=True,
                       input=json.dumps(list(clangd_navigation())).encode('utf8'))


if __name__ == '__main__':
    main()
