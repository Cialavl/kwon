"""Audit a dev replay independently of its navigation-coordinate score."""
import argparse
from collections import Counter
import csv
import json
import sqlite3

from opencvFull import bench, directory, readonly
from opencvScore import ORACLE, grade
from opencv_built_identity import symbol
from opencv_built_llvm import annotated, lines as file_lines, options, path_of, point, runtime


def template_at(tu, ci, loc, primary):
    # A spelling shared by multiple instantiations can yield any one of
    # their cursors. Require the actual primary template at this token.
    name, line, col = loc
    path = bench.SRC / name
    cursor = ci.Cursor.from_location(tu, primary.location)
    template = ci.conf.lib.clang_getSpecializedCursorTemplate(cursor) or cursor
    pos = template.location
    if not pos.file or path_of(pos.file.name) != path or pos.line != line:
        return False
    row = file_lines(path)[line - 1]
    return point(row, pos.column) + 1 == col and template.get_usr() == primary.get_usr()


def bindings(name, checksum, sites, owner):
    """Require a real, unambiguous compile command and a clean reference TU."""
    path = bench.SRC / name
    text = bench.read(path, checksum)
    unit = bench.SRC / owner if owner else path
    flags, profile = options(unit)
    if profile != 'direct':
        return {}
    _, ci, index = runtime()
    tu = index.parse(str(unit), args=flags, unsaved_files=[(str(path), text)], options=513)
    if any(d.severity >= 3 for d in tu.diagnostics):
        return {}
    included = {unit} | {path_of(h.include.name) for h in tu.get_includes() if h.include}
    if path not in included:
        return {}
    file = tu.get_file(str(path))
    lines = text.split('\n')
    results, cache = {}, {}
    # At constructor syntax a point lookup may give the call instead of the
    # type token. Use the same token annotation as the frozen LLVM reference.
    refs = {}
    if path == unit:
        for token, cur in annotated(tu, ci):
            loc = token.location
            key = (loc.line, point(lines[loc.line - 1], loc.column) + 1)
            if key in sites and token.spelling == sites[key]['word']:
                refs[key] = cur.referenced

    def target(loc, word):
        key = (*loc, word)
        if key not in cache:
            cache[key] = symbol(tu, ci, loc, word, included)
        return cache[key]

    for key, site in sites.items():
        line, col = key
        word = site['word']
        if site['state'] != 'single' or not site['actual'] or not site['reference']:
            continue
        hits = json.loads(site['actual'])
        if len(hits) != 1 or '"condition"' in (site['meta'] or ''):
            continue
        row = lines[line - 1]
        prefix = row.encode('utf-16-le')[:2*(col-1)].decode('utf-16-le')
        if not row[len(prefix):].startswith(word):
            continue
        pos = ci.SourceLocation.from_position(tu, file, line, 1+len(prefix.encode('utf-8')))
        ref = refs.get(key) if path == unit else ci.Cursor.from_location(tu, pos).referenced
        if not ref or not ref.get_usr():
            continue
        usr = ref.get_usr()
        # Verify all three ends inside this TU. Identical text and even an
        # equal USR looked up in an unrelated target are insufficient.
        expected = [target(p, word) for p in json.loads(site['reference'])]
        original = next((s for s in expected if s and s[0] == usr), None)
        actual = target(hits[0], word)
        if not actual:
            continue
        template_usr = ''
        if not original:
            # The source may refer to an instantiation while both destination
            # tokens name the primary template. Never conflate specializations.
            primary = ci.conf.lib.clang_getSpecializedCursorTemplate(ref)
            if (not primary or not primary.get_usr() or hits[0] not in json.loads(site['reference'])
                    or not template_at(tu, ci, hits[0], primary)):
                continue
            status = 'same_template'
            template_usr = primary.get_usr()
        elif actual[0] != usr:
            status = 'different_usr'
        elif original[1] == actual[1] == ci.CursorKind.NAMESPACE.value:
            status = 'same_namespace'
        else:
            status = 'same_usr'
        results[key] = (status, usr, actual[0], template_usr)
    return results


def audit(label):
    folder = directory(label)
    info = json.loads((folder / 'focus-input.json').read_bytes())
    score = json.loads((folder / 'focus.json').read_bytes())
    if info['label'] != label or score['queries'] != info['data']['sites']:
        raise ValueError('Expected a completed focus replay')
    counts, coords = Counter(), Counter()
    db = sqlite3.connect((folder / 'results.sqlite3').as_uri() + '?mode=ro', uri=True)
    db.row_factory = sqlite3.Row
    db.execute('ATTACH DATABASE ? AS frozen', (readonly(),))
    query = """SELECT s.line,s.col,s.word,r.targets AS reference,k.targets AS actual,k.state,k.meta
               FROM sites s JOIN frozen.results r ON r.site=s.id AND r.label=?
               JOIN results k ON k.site=s.id AND k.label=? WHERE s.file=? AND r.state='ref'"""
    with (folder / 'identity.csv').open('w', encoding='utf-8-sig', newline='') as out:
        writer = csv.writer(out)
        writer.writerow(['file','line','col','word','coordinate','identity','source_usr','target_usr',
                         'template_usr','reference','actual'])
        for f in db.execute("""SELECT f.*,r.meta FROM files f JOIN frozen.runs r
                               ON r.file=f.id AND r.label=? ORDER BY f.path""", (ORACLE,)):
            sites = {(s['line'], s['col']): s for s in db.execute(query, (ORACLE, label, f['id']))}
            if len(sites) != f['n']:
                raise ValueError('Incomplete coordinate set for ' + f['path'])
            meta = json.loads(f['meta'])
            if meta.get('group') == 'header' and not meta.get('owner'):
                raise ValueError('Missing header owner for ' + f['path'])
            verified = bindings(f['path'], f['sha'], sites, meta.get('owner'))
            for key, site in sites.items():
                coordinate = grade(json.loads(site['reference']), site['state'], site['actual'], site['meta'])
                identity, source, dest, primary = verified.get(key, ('unverified', '', '', ''))
                writer.writerow([f['path'], *key, site['word'], coordinate, identity, source, dest, primary,
                                 site['reference'], site['actual']])
                counts[identity] += 1
                coords[coordinate, identity] += 1
    db.close()
    if sum(counts.values()) != score['queries']:
        raise ValueError('Incomplete identity audit')
    report = dict(label=label, sites=score['queries'], identity=counts,
                  by_coordinate={k: dict((i, n) for (c, i), n in coords.items() if c == k)
                                 for k in sorted({c for c, _ in coords})})
    (folder / 'identity.json').write_text(json.dumps(report, indent=2), encoding='utf8')
    print(json.dumps(report))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('label')
    audit(parser.parse_args().label)
