"""Build and consume the unmodified Microsoft STL module interfaces on x64."""
import argparse
import json
from pathlib import Path

from compare import DEV, INC
from direct import COMPILERS, flags
from microsoft import checked, digest

CONSUMER = """import std;
import std.compat;
#ifdef _BUILD_STD_MODULE
#error global module fragment macros leaked through import
#endif
static_assert(std::is_same_v<std::size_t, ::size_t>);
static_assert(std::is_same_v<decltype(::strlen("")), std::size_t>);
struct Pair { int a, b; };
static_assert(std::is_pointer_interconvertible_with_class(&Pair::a));
static_assert(!std::is_corresponding_member(&Pair::a, &Pair::b));
#if __cplusplus >= 202302L
static_assert(std::byteswap(0x1234u) == 0x34120000u);
static_assert(std::isfinite(0.0) && std::floor(1.5) == 1.0);
int* f(void* p) { return std::start_lifetime_as<int>(p); }
#endif
int main() {
    std::vector<int> v{3, 5, 7};
    std::printf("%d %d %zu\\n", v.front(), v.back(), ::strlen("std.compat"));
}
"""


def test(out, cc, std):
    folder = out / (cc + std)
    folder.mkdir()
    source = folder / 'import.cpp'
    source.write_text(CONSUMER, encoding='utf8')
    common = [opt for opt in flags(cc, std) if opt != '/TP']
    if cc == 'clang':
        common += ['/clang:-Wno-reserved-module-identifier',
                   '/clang:-Wno-include-angled-in-module-purview']
    imports = []
    objs = []
    records = {}
    commands = []

    def run(tag, args, *, preprocess=True):
        # The PCM already contains its headers. /Zc:cmath only applies to source.
        command = [*common, *(['/Zc:cmath'] if preprocess else []), *imports, *args]
        commands.append(list(map(str, command)))
        (folder / 'commands.json').write_text(json.dumps(commands, indent=2), encoding='utf8')
        checked(folder, tag, command)

    for name in ('std', 'std.compat'):
        path = INC.parent / 'modules' / (name + '.ixx')
        obj = name + '.obj'
        if cc == 'clang':
            bmi = name + '.pcm'
            run(name, ['--precompile', '/clang:-o', '/clang:' + bmi, path])
            # Successful preprocessing alone can also create a file called *.pcm.
            with (folder / bmi).open('rb') as fp:
                if fp.read(4) != b'CPCH':
                    raise ValueError('missing serialized Clang AST for ' + name)
            run(name + '-obj', ['/c', '/Fo' + obj, bmi], preprocess=False)
            imports.append('/clang:-fmodule-file=' + name + '=' + bmi)
        else:
            bmi = name + '.ifc'
            run(name, ['/c', '/interface', '/ifcOutput', bmi, '/Fo' + obj, path])
            imports += ['/reference', name + '=' + bmi]
        records[name] = dict(source=digest(path), bmi=digest(folder / bmi))
        objs.append(obj)
    run('consumer', [source, *objs, '/Fe:import.exe'])
    data = checked(folder, 'run', [folder / 'import.exe'])
    if data.strip() != b'3 7 10':
        raise ValueError((cc, std, data))
    print(cc, std, data.strip(), flush=True)
    return dict(modules=records, stdout=data.decode('utf8'))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('out', type=Path)
    out = parser.parse_args().out.resolve()
    if not out.is_relative_to(DEV.resolve()):
        raise ValueError('use a build/dev/native output directory')
    out.mkdir(parents=True)
    results = {}
    for std in ('23', '20'):
        for cc in COMPILERS:
            results[cc + std] = test(out, cc, std)
            (out / 'result.json').write_text(json.dumps(results, indent=2), encoding='utf8')


if __name__ == '__main__':
    main()
