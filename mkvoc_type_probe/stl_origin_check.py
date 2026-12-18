"""Re-annotate the entire previous unverified cohort without reading editor results."""
from collections import defaultdict,Counter
import csv
import json
from pathlib import Path
import re

from stl_native_browse import ROOT,expanded,generate
from stl_reference import OUT,SPECIAL,kind,profile,source,physical,targets,save,batch,word_at,runtime


def pending():
    groups = defaultdict(dict)
    with (OUT/'round8'/'review.csv').open(encoding='utf-8-sig') as stream:
        for row in csv.DictReader(stream):
            if not row['reference'] or row['status'] in ('partial','different'):
                key = int(row['line'])-1,int(row['column'])-1,row['token']
                groups[Path(row['file'])][key] = row['status']
    assert sum(map(len,groups.values()))==5948
    return groups


def audit(tu,path,queries):
    _,ci,_ = runtime()
    for tok,cur in batch(tu,path):
        loc = tok.location
        word,col = word_at(path,loc.line,loc.column)
        site = loc.line-1,col,word
        if site not in queries:
            continue
        k = kind(cur)
        ref = None if k[2:].isdigit() else cur.referenced
        usable = ref and ref.spelling.split('<')[0]==word
        pts = set()
        if usable:
            pts = {pt for pt,k0 in targets(ref,word)}
        here = (path,site[0],col)
        category = 'no_binding'
        if pts-{here}:
            category = 'other_source'
        elif here in pts:
            category = 'same_source'
        elif usable and not ref.location.file:
            category = 'compiler_symbol'
        elif k in ('UNEXPOSED_ATTR','ALIGNED_ATTR','CXX_OVERRIDE_ATTR') or (
                k in ('UNEXPOSED_STMT','DECL_STMT') and word in ('fallthrough','maybe_unused')):
            category = 'attribute'
        elif k=='MACRO_INSTANTIATION':
            category = 'macro'
        elif cur.spelling==word and cur.kind.is_declaration() and physical(cur,word)==here:
            category = 'declaration'
        elif k in ('MEMBER_REF_EXPR','DECL_REF_EXPR','CALL_EXPR'):
            category = 'expression'
        elif k=='INVALID_FILE':
            category = 'unannotated'
        t = ''
        if k in ('MEMBER_REF_EXPR','DECL_REF_EXPR'):
            obj = next(cur.get_children(),None)
            if obj is not None:
                t = obj.type.get_canonical().spelling
        yield site,dict(cursor=k,ref=kind(ref) if ref else '',category=category,
            points=[[str(p),l,c]for p,l,c in sorted(pts-{here})],receiver=t,
            usr=ref.get_usr() if usable else '')


def main():
    queries = pending()
    generate(OUT/'all.cpp','warnings',['/U_CRT_SECURE_NO_WARNINGS','/U_CRT_NONSTDC_NO_WARNINGS'],preprocess=True)
    release = expanded(ROOT/'public.i',set(queries))
    debug = expanded(ROOT/'checks.i',set(queries))
    results = []
    units = []
    for name in [None,*SPECIAL]:
        code = source() if name is None else '#include <'+name+'>\n'
        tu,errors = profile('#define _ENABLE_STL_INTERNAL_CHECK 1\n'+code)
        units.append([name,errors])
        if not name and errors:
            raise RuntimeError(errors[:3])
        for path,sites in queries.items():
            if (path.name if path.name in SPECIAL else None)!=name:
                continue
            hits = dict(audit(tu,path,sites))
            for (l,c,w),status in sites.items():
                rec = hits.get((l,c,w),dict(category='untokenized',cursor='',ref='',points=[],receiver='',usr=''))
                pattern = rb'\b'+re.escape(w.encode())+rb'\b'
                active = next((tag for tag,index in [('release',release),('checks',debug)]
                              if re.search(pattern,index[path].get(l,b''))),'not_on_line')
                results.append([str(path),l,c,w,dict(**rec,msvc=active,clean=not errors)])
        del tu
    save(ROOT/'origins.json',dict(units=units,rows=results))
    print(len(results),Counter(row[-1]['category'] for row in results))
    from stl_clangd import check
    selected = {(p,*site) for p,items in queries.items() for site,status in items.items()
                if status=='symbol_without_other_location'}
    check('self',selected=selected,keep_self=True)


if __name__=='__main__':
    main()
