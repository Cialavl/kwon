"""Offline lesson01 proof of concept. Run with the dedicated Python, no dependencies."""
import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from time import perf_counter_ns

from ifc_reader import index_interfaces

DEFAULT = Path(__file__).resolve().parents[1] / 'build' / 'mkui_type_probe'
STRING = re.compile(r'Mk::wg2::FixedString<(\d+)>\{char\{([0-9,-]+)\}\}')
EXPR = re.compile(r'\s*(\w+)\s*\[\s*"([^"\\]*)"_id\s*]\s*(?:\.(\w*))?\s*')
EXAMPLE = 'panel["hint"_id]'


def decode_id(m):
    array = bytes(int(n) & 255 for n in m[2].split(','))
    if len(array) != int(m[1]) or not array.endswith(b'\0'):
        raise ValueError('Malformed FixedString')
    return json.dumps(array[:-1].decode(), ensure_ascii=False)


def simplify(sig):
    sig = re.sub(r'\b(struct|class) ', '', sig).replace('[mkui]', '')
    return STRING.sub(decode_id, re.sub(r'\s+>', '>', sig)).strip()


def split_type(s, template):
    """Split ordinary nested arguments from this sample's demangled type names."""
    if not s.startswith(template + '<') or not s.endswith('>'):
        raise ValueError(s)
    body = s[len(template) + 1:-1]
    args, depth, start = [], 0, 0
    for tok in re.finditer(r'"(?:[^"\\]|\\.)*"|[<>,]', body):
        if tok[0] == ',' and depth == 0:
            args.append(body[start:tok.start()].strip())
            start = tok.end()
        depth += (tok[0] == '<') - (tok[0] == '>')
    if depth:
        raise ValueError(s)
    return args + [body[start:].strip()]


def symbols_and_mounts(base):
    # DUMPBIN /SYMBOLS and /RELOCATIONS from the same copied bigobj.
    lines = (base / 'symbols.txt').read_bytes().decode('ascii', 'replace').splitlines()
    functions = {}
    for pos, line in enumerate(lines, 1):
        if 'notype ()' not in line or ' | ' not in line:
            continue
        left, right = line.split(' | ', 1)
        key, _, section = left.split()[:3]
        _, _, demangled = right.partition(' (')
        if demangled:
            functions[key] = (section, pos, demangled.removesuffix(')'))
    ctor, = [key for key, (_, _, sig) in functions.items()
             if re.match(r'public: __cdecl [^:]+::LabelsScreen::LabelsScreen\(', sig)]
    section = functions[ctor][0].removeprefix('SECT')
    trace = (base / 'relocs.txt').read_text(encoding='ascii', errors='replace')
    rels = trace.split(f'RELOCATIONS #{section}\n', 1)[1].split('RELOCATIONS #', 1)[0]
    mounts = []
    for offset, key in re.findall(r'(?m)^ *([\dA-F]+)\s+REL32\s+\S+\s+([\dA-F]+)\s+', rels):
        if key not in functions:
            continue
        _, line, sig = functions[key]
        if 'Mk::window::createContent<' not in sig:
            continue
        view = simplify(sig.split(' __cdecl ')[0].split(': ', 1)[1])
        root, = split_type(view, 'Mk::ui::detail::LayoutView')
        args = split_type(root, root.partition('<')[0])
        spec = simplify(sig.split(' __cdecl Mk::window::createContent<', 1)[1].split('>(', 1)[0])
        if split_type(spec, spec.partition('<')[0])[0] != root:
            raise ValueError('Spec/View type mismatch')
        mounts.append(dict(offset=offset, key=key, line=line, raw=sig, view=view, spec=spec,
                           root=root, root_id=json.loads(args[0])))
    return functions, mounts, section


def bind(source, mounts, aliases=None):
    # Only the straight-line LabelsScreen of this sample. Do not extract child names
    # or types from the source. Only associate current member names with the three
    # verified mount sites in declaration order, checking each root id.
    code = re.sub(r'//[^\n]*', '', source)
    screen = code.split('struct LabelsScreen {', 1)[1]
    fields = re.findall(r'LabelsUI::(\w+View)\s+(\w+)\s*;', screen)
    inits = re.findall(r'(\w+)\(win\.mountLayout\(LabelsUI::(\w+)\(\)\)\)', screen)
    if not mounts or [v for _, v in fields] != [v for v, _ in inits]:
        raise ValueError('Unexpected constructor or field order')
    specs = dict(re.findall(r'\busing\s+(\w+)\s*=\s*decltype\((\w+)\(\)\)\s*;', code))
    views = dict(re.findall(r'\busing\s+(\w+)\s*=\s*(\w+)::View\s*;', code))
    direct = dict(re.findall(r'\busing\s+(\w+)\s*=\s*decltype\((\w+)\(\)\)::View\s*;', code))
    result = {}
    for (alias, var), (_, factory), site in zip(fields, inits, mounts, strict=True):
        head = re.search(r'\bauto\s+' + re.escape(factory) + r'\(\)\s*\{\s*return\s+\w+\("([^"]+)"_id', code)
        if not head or head[1] != site['root_id']:
            raise ValueError('Source does not match the order in the object file')
        if specs.get(views.get(alias)) != factory and direct.get(alias) != factory:
            raise ValueError('Unresolved view alias')
        result[var] = site['root']
        if aliases is not None:
            entry = {'type': site['view'], 'nested_alias': site['view_location']}
            aliases[alias] = entry
            aliases[f'decltype({factory}())::View'] = entry
            if alias in views:
                aliases[views[alias]] = {'type': site['spec']}
                aliases[views[alias] + '::View'] = entry
    return result


def query(env, members, expr):
    # MKUI-specific evaluation of LayoutView::operator[] and BasicVBoxStorage::at.
    # No result memoization. For the supported direct Label child, widgetRef(W&) -> W&.
    m = EXPR.fullmatch(expr)
    if m is None:
        return {'error': 'unsupported syntax'}
    var, key, prefix = m.groups()
    if var not in env:
        return {'error': 'unknown variable'}
    root = env[var]
    box = 'Mk::wg2::BasicVBoxStorage'
    if not root.startswith(box + '<'):
        return {'error': 'unsupported root'}
    children = split_type(root, box)[3:]
    hits = []
    for pos, child in enumerate(children):
        template = child.partition('<')[0]
        ident = json.loads(split_type(child, template)[0])
        if ident == key:
            hits.append((pos, template, child))
    if len(hits) != 1:
        return {'error': 'unknown id' if not hits else 'ambiguous id'}
    pos, template, child = hits[0]
    if template != 'Mk::wg2::Label':
        return {'error': 'unsupported child'}
    return dict(index=pos, decltype=child + '&', category='lvalue',
                suggestions=[] if prefix is None else [k for k in members if k.startswith(prefix)])


def timed(fn, repeats):
    for _ in range(100):
        fn()
    samples = []
    for _ in range(repeats):
        start = perf_counter_ns()
        fn()
        samples.append(perf_counter_ns() - start)
    samples.sort()
    return {'n': repeats, **{f'p{p}_us': samples[repeats * p // 100] / 1000 for p in (50, 95, 99)}}


def read_index(base):
    units, declarations, members = index_interfaces(base / 'bmi')
    functions, mounts, section = symbols_and_mounts(base)
    source = (base / 'main.cpp').read_text(encoding='utf-8-sig')
    sites = {entry['name']: entry['location'] for entry in declarations if entry['table'] == 'decl.alias'}
    for site in mounts:
        spec_name = site['spec'].partition('<')[0].split('::')[-1]
        site['view_location'] = sites[spec_name + '::View']
    names = {}
    env = bind(source, mounts, names)
    return source, env, members, units, declarations, functions, mounts, section, names


def verify(base):
    start = perf_counter_ns()
    source, env, members, units, declarations, funcs, mounts, section, names = read_index(base)
    index_ms = (perf_counter_ns() - start) / 1e6
    if EXAMPLE in re.sub(r'//[^\n]*', '', source):
        raise AssertionError('This case must be an uncompiled expression')
    assert len(units) == 20 and all(u['source'] in u['matching_sources']
                                    for k, u in units.items() if k.startswith('mkui'))
    assert [m['view_location'] for m in mounts] == [
        'builder.cppm:107', 'builder.cppm:29', 'builder.cppm:168']
    assert 'operator""_id' in {d['name'] for d in declarations}
    assert len(members) == 16 and members['text']['location'] == 'controls_atoms.cppm:18'

    entry = query(env, members, EXAMPLE)
    ty = entry['decltype']
    checks = {exp: query(env, members, exp) for exp in
              [EXAMPLE, EXAMPLE + '.te', 'panel["hinit"_id]', 'panel["title"_id]',
               'missing["hint"_id]', 'frames["hint"_id]']}
    assert ty == 'Mk::wg2::Label<"hint",void>&' and entry['index'] == 0
    assert checks[EXAMPLE + '.te']['suggestions'] == ['text', 'textFn', 'textColor']
    assert checks['panel["hinit"_id]']['error'] == checks['panel["title"_id]']['error'] == 'unknown id'
    assert checks['missing["hint"_id]']['error'] == 'unknown variable'
    assert checks['frames["hint"_id]']['error'] == 'unsupported root'
    # Only rename the view member in memory, leaving root and child ids unchanged.
    renamed = source.replace('PanelView panel;', 'PanelView box;').replace('panel(win.', 'box(win.')
    alt = bind(renamed, mounts)
    checks['box["hint"_id]'] = query(alt, members, 'box["hint"_id]')
    assert checks['box["hint"_id]'] == entry and 'panel' not in alt
    aliases = dict(re.findall(r'using (\w+) = (decltype\(\w+\(\)\));', source))
    direct = source
    for alias, value in aliases.items():
        direct = direct.replace(f'using {alias} = {value};', '').replace(f'{alias}::View', f'{value}::View')
    direct_names = {}
    assert bind(direct, mounts, direct_names) == env
    assert names['TitleSpec']['type'] == 'Mk::ui::CaptionSpec<Mk::wg2::Label<"title",void>>'
    for label in ('Title', 'Frames', 'Panel'):
        assert direct_names[label + 'View'] == names[label + 'Spec::View'] == names[label + 'View']
    # A synthetic control changes the compiled type model, not the source files.
    other = {'v': 'Mk::wg2::BasicVBoxStorage<"other",void,std::tuple<>,'
                  'Mk::wg2::Label<"first",void>,Mk::wg2::Label<"second",void>>'}
    assert query(other, members, 'v["second"_id]')['index'] == 1
    assert query(other, members, 'v["hint"_id]')['error'] == 'unknown id'
    assert query(other, members, 'v["first"_id]')['decltype'] == 'Mk::wg2::Label<"first",void>&'
    # Independent OBJ evidence: look up only the concrete mutable reference overloads.
    witness = {}
    for key, (_, line, raw) in funcs.items():
        f = simplify(raw)
        if f.startswith(ty[:-1] + ' & __cdecl ') and ('::widgetRef<' in f or 'std::get<0,' in f):
            witness[key] = dict(line=line, signature=f)
    assert all(any(token in rec['signature'] for rec in witness.values())
               for token in ('::widgetRef<', 'std::get<0,'))
    brackets = [simplify(raw) for _, _, raw in funcs.values() if '::operator[]' in raw]
    assert not any('LayoutView<' in x or 'BasicVBoxStorage<' in x for x in brackets)
    symbols = (base / 'symbols.txt').read_bytes()
    aliases_seen = [name for name in [*aliases, 'TitleView', 'FramesView', 'PanelView']
                    if name.encode() in symbols]
    assert not aliases_seen
    cases = [EXAMPLE, 'panel["hin"_id]', EXAMPLE + '.te', 'panel["no"_id]']
    query_times = {
        'type': timed(lambda: query(env, members, EXAMPLE), 20000),
        'completion': timed(lambda: query(env, members, EXAMPLE + '.te'), 20000),
        'changed_expression_batch_of_4': timed(lambda: [query(env, members, e) for e in cases], 5000),
        'scan_snapshot_bind_and_query': timed(lambda: query(bind(source, mounts), members, EXAMPLE), 5000)}
    print('OBJ constructor section:', section, 'IFC files:', len(units))
    print('Variables:', env, '\nEvidence:', witness, '\nQueries:', checks)
    print('Index (ms):', index_ms, '\nTimings:', query_times)
    print('PASS')
    return dict(inputs={f: hashlib.sha256((base / f).read_bytes()).hexdigest() for f in
                        ['main.cpp', 'main.cpp.obj', 'main.cpp.obj.modmap', 'symbols.txt', 'relocs.txt']},
                ifc_version='0.44', modules=units, declarations=declarations, label_members=members,
                constructor_section=section, compiled_mounts=mounts, reference_overloads=witness,
                directly_emitted_subscript_symbols=brackets, source_aliases_seen_in_symbols=aliases_seen,
                two_step_and_direct_forms_bind_identically=True, alias_queries=names, root_types=env, checks=checks,
                index_ms_excluding_dumpbin_and_startup=index_ms, microbenchmarks=query_times,
                python=sys.version)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base', type=Path, default=DEFAULT)
    parser.add_argument('--report', type=Path)
    parser.add_argument('expressions', nargs='*')
    args = parser.parse_args()
    if args.expressions:
        _, bindings, fields, *_, aliases = read_index(args.base)
        for expr in args.expressions:
            result = aliases.get(expr.removeprefix('LabelsUI::')) or query(bindings, fields, expr)
            print(expr, json.dumps(result, ensure_ascii=False))
    else:
        if not __debug__:
            raise RuntimeError('Run without -O for verification')
        report = verify(args.base)
        if args.report:
            args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
