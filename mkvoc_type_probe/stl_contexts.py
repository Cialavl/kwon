"""Audit physical declarations and macro arguments without adding F12 targets."""
import csv
import json
from collections import Counter,defaultdict
from pathlib import Path
import sys

from cpp_header_tokens import spelling
from cpp_sdk_types import token
from stl_expressions import read
from stl_locations import split
from stl_reference import OUT,profile,source,runtime,save


def stringized(node):
    """Only the first, simple identifier argument used exclusively by #."""
    macro = node.referenced
    if not macro:
        return
    terms = [t.spelling for t in macro.get_tokens() if t.kind.name!='COMMENT']
    if len(terms)<5 or terms[1]!='(' or terms[3] not in (',',')') or ')' not in terms:
        return
    body = terms[terms.index(')')+1:]
    indexes = [i for i,t in enumerate(body) if t==terms[2]]
    if not indexes or not all(i and body[i-1]=='#' for i in indexes):
        return
    actual = list(node.get_tokens())
    if len(actual)>=4 and actual[1].spelling=='(' and actual[3].spelling in (',',')'):
        return spelling(actual[2].location),actual[2].spelling


def scan(sites):
    _,ci,_ = runtime()
    names = {s[3] for s in sites}
    wanted = {(p,l+1,token(p,l,c)[1],w):(p,l,c,w) for p,l,c,w in sites}
    lines = {(p,l) for p,l,_,_ in wanted}
    tu,errors = profile('#define _ENABLE_STL_INTERNAL_CHECK 1\n'+source())
    if errors:
        raise RuntimeError(errors[:3])
    found = defaultdict(set)
    decl = {kind.value for kind in ci.CursorKind.get_all_kinds() if kind.is_declaration()}
    macro = ci.CursorKind.MACRO_INSTANTIATION.value
    # Traverse the TU, including declarations whose annotation at the
    # same token is a constraint or a containing expression.
    for cur in tu.cursor.walk_preorder():
        if cur._kind_id==macro:
            pos = spelling(cur.location)
            if not pos or pos[:2] not in lines:
                continue
            entry = stringized(cur)
            if entry and entry[0]:
                s = wanted.get((*entry[0],entry[1]))
                if s:
                    found[s].add('stringized')
        elif cur._kind_id in decl and cur.spelling in names:
            pos = spelling(cur.location)
            if pos:
                s = wanted.get((*pos,cur.spelling))
                if s:
                    found[s].add('declaration')
    return found


def main(run):
    old = read('round18')
    rows = read(run)
    work = {s:r for s,r in rows.items() if old[s]['relation'] in ('no_target','unconfirmed')}
    assert len(work)==4098
    dest = OUT/run
    sites = set(work)
    for s,r in work.items():
        sites.update((*t,s[3]) for t in split(r['current']))
    found = scan(sites)
    counts = defaultdict(Counter)
    with (dest/'contexts.csv').open('w',encoding='utf-8-sig',newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(['file','line','column','word','old_group','status','origin','current','unchecked_declarations'])
        for s,r in sorted(work.items()):
            p,l,c,w = s
            targets = list(split(r['current']))
            group = 'returned' if old[s]['current'] else 'expression' if r['origin']=='expression' else 'other'
            unchecked = sum('declaration' not in found[(*t,w)] for t in targets)
            if targets:
                status = 'needs_context' if unchecked else 'physical_declarations'
            elif found[s]:
                status = '+'.join(sorted(found[s]))
            else:
                status = r['origin']
            counts[group][status] += 1
            writer.writerow([p,l+1,c+1,w,group,status,r['origin'],r['current'],unchecked])
    save(dest/'contexts.json',counts)
    print(dict(counts))


if __name__=='__main__':
    main(sys.argv[1])
