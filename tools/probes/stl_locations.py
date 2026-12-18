"""Check physical declarations independently on every returned follow-up destination."""
from collections import Counter,defaultdict
import csv
from functools import lru_cache
from pathlib import Path
import sys

from cpp_header_tokens import annotations
from stl_reference import OUT,source,profile,runtime,kind,physical,SPECIAL,rows,save


def split(cell):
    for entry in cell.split(' | ') if cell else []:
        p,l,c = entry.rsplit(':',2)
        yield Path(p),int(l)-1,int(c)-1


def inspect():
    _,ci,_ = runtime()
    units = {}
    tokens = {}
    def unit(p):
        name = p.name if p.name in SPECIAL else None
        if name not in units:
            view,errors = profile(('#include <'+name+'>\n' if name else source()))
            units[name] = view if not errors else None
        return units[name]
    @lru_cache(maxsize=None)
    def declaration(point,word):
        p,l,c = point
        tu = unit(p)
        if tu is None:
            return None
        data = rows(p)[l]
        before = data.decode('utf8','replace').encode('utf-16-le')[:2*c].decode('utf-16-le')
        if p not in tokens:
            tokens[p] = annotations(tu,p,len(rows(p)),len(rows(p)[-1])+1)
        if not tokens[p]:
            return None
        cursors,positions = tokens[p]
        i = positions.get((l+1,len(before.encode())+1))
        if i is None:
            return None
        cur = cursors[i]
        cur._tu = tu
        loc = ci.SourceLocation.from_position(tu,tu.get_file(str(p)),l+1,len(before.encode())+1)
        for node in (cur,ci.Cursor.from_location(tu,loc)):
            if kind(node)[2:].isdigit():
                continue
            if node.kind.is_declaration() and physical(node,word)==point:
                return node
            if node.referenced and node.referenced.kind.is_declaration() and physical(node.referenced,word)==point:
                return node.referenced
            if kind(node)=='MACRO_DEFINITION' and node.spelling==word:
                return node
    return declaration


def related(a,b):
    if a.canonical==b.canonical or (a.get_usr() and a.get_usr()==b.get_usr()):
        return 'same_decl'
    for typedef,tag in ((a,b),(b,a)):
        if kind(typedef) in ('TYPE_ALIAS_DECL','TYPEDEF_DECL') and kind(tag) in ('STRUCT_DECL','CLASS_DECL','UNION_DECL','ENUM_DECL'):
            if typedef.underlying_typedef_type.get_canonical().get_declaration().canonical==tag.canonical:
                return 'same_record'
    if kind(a)==kind(b)=='PARM_DECL':
        x,y = a.semantic_parent,b.semantic_parent
        if x and y and x.canonical==y.canonical:
            def ordinal(param,scope):
                return next((n for n,q in enumerate(scope.get_children()) if q==param),None)
            ia,ib = ordinal(a,x),ordinal(b,y)
            if ia is not None and ia==ib:
                return 'parameter_redeclaration'
    return 'different_declarations'


def main(run):
    folder = OUT/run
    find = inspect()
    totals = defaultdict(Counter)
    with (folder/'locations.csv').open('w',encoding='utf-8-sig',newline='') as stream:
        report = csv.writer(stream)
        report.writerow(['file','line','column','word','source','result','current','other'])
        for name in ('followup','independent'):
            with (folder/(name+'.csv')).open(encoding='utf-8-sig') as src:
                for r in csv.DictReader(src):
                    cohort = name=='followup'
                    if not cohort and r['relation']!='disjoint':
                        continue
                    current = r['current'] if cohort else r['actual']
                    if not current:
                        continue
                    word = r['token'] if cohort else r['word']
                    label = r['group'] if cohort else r['source']
                    candidates = [find(q,word) for q in split(current)]
                    other = '' if cohort else r['expected']
                    expected = [find(q,word) for q in split(other)]
                    if any(x is None for x in candidates):
                        reason = 'target_needs_context'
                    elif cohort:
                        reason = 'declaration_location'
                    elif any(x is None for x in expected):
                        reason = 'reference_needs_context'
                    elif len(expected)==len(candidates)==1:
                        reason = related(expected[0],candidates[0])
                    else:
                        reason = 'multiple_declarations'
                    totals[label][reason] += 1
                    report.writerow([r['file'],r['line'],r['column'],word,label,reason,current,other])
    print(dict(totals))
    save(folder/'locations.json',totals)


if __name__=='__main__':
    main(sys.argv[1])
