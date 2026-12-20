"""Read binding evidence from SDK sample bodies. Never build expected target sets here."""
from collections import defaultdict
from pathlib import Path
import hashlib
import json


def collect(ci, unit, files, wanted, token):
    names = {p: h for h, p in files.items()}
    result = defaultdict(set)
    seeds = [decl for decl in unit.cursor.get_children()
             if decl.spelling == 'kwon_sdk' and decl.kind == ci.CursorKind.NAMESPACE]
    pending = [fn for ns in seeds for fn in ns.get_children() if fn.spelling == 'instantiate']
    if not pending:
        raise ValueError('missing entry point')
    visited = set()
    # Keep only a concrete declaration selected in an instantiated expression.
    kinds = {ci.CursorKind.MEMBER_REF_EXPR.value, ci.CursorKind.DECL_REF_EXPR.value}
    declarations = {ci.CursorKind.CXX_METHOD.value, ci.CursorKind.FUNCTION_DECL.value,
                    ci.CursorKind.FIELD_DECL.value, ci.CursorKind.ENUM_CONSTANT_DECL.value,
                    ci.CursorKind.PARM_DECL.value, ci.CursorKind.VAR_DECL.value}

    def physical(location, word):
        if not location.file:
            return None
        p = Path(location.file.name)
        name = names.get(p)
        if name:
            spelling, col = token(p, location.line, location.column)
            if spelling == word:
                return f'{name}:{location.line}:{col}'

    while pending:
        fn = pending.pop()
        if fn in visited:
            continue
        visited.add(fn)
        for use in fn.walk_preorder():
            if use._kind_id == ci.CursorKind.CALL_EXPR.value:
                ref = use.referenced
                if ref and ref._kind_id in declarations:
                    body = ref.get_definition()
                    if body and body not in visited:
                        pending.append(body)
            if use._kind_id not in kinds:
                continue
            ref = use.referenced
            if not ref or ref._kind_id not in declarations or not ref.spelling.isidentifier():
                continue
            at = physical(use.location, ref.spelling)
            if at not in wanted:
                continue
            target = physical((ref.get_definition() or ref).location, ref.spelling)
            if target and target != at:
                result[at].add(target)
    return {k: sorted(v) for k, v in sorted(result.items())}


def samples(ci, parse, code, files, wanted, token, directory, work, model):
    points = {key for rows in wanted.values() for key in rows}
    element, char = ('long', 'wchar_t') if model == 'wide' else ('unsigned long long', 'char')
    prelude = (code + '#define KWON_SDK_PREAMBLE\nusing KwonElement = ' + element
               + ';\nusing KwonChar = ' + char + ';\n')
    for path in sorted(directory.glob('*.cpp')):
        if path.name == 'containers_inst.cpp':
            continue
        key = path.stem + '-' + model
        content = prelude + path.read_text(encoding='utf-8-sig')
        signature = hashlib.sha256(content.encode()).hexdigest()
        filename = work / (key + '.json')
        unit = parse(content)
        rows = collect(ci, unit, files, points, token)
        filename.write_text(json.dumps(dict(source=signature, rows=rows), sort_keys=True), encoding='utf8')
        print(key, len(rows), flush=True)
        del unit
