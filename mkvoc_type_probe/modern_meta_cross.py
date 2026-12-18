"""Audit the fixed cross-file cohort without changing the reference or Kwon."""
from collections import Counter,defaultdict
from hashlib import sha256
import sys

from standard_matrix import OUTPUT,Parser,Project,fingerprint,read,write,meta,modern


def cohort():
    source = meta.BASE/'reference.json'
    audit = read(meta.BASE/'declaration-sites.json')
    digest = sha256(source.read_bytes()).hexdigest()
    if digest!=audit['digest']:
        raise ValueError('Declaration audit belongs to another corpus')
    declarations = defaultdict(set)
    for *anchor,kind in audit['declarations']:
        declarations[tuple(anchor)].add(kind)
    sites = {}
    for file,line,col,name,ms,cc in read(source)['rows']:
        refs = modern.comparison_targets(ms,cc)
        target = refs.get('union')
        if not target or file==target[0]:
            continue
        key = (file,line,col,name)
        origin = declarations.get(key,set())
        dest = declarations.get((*target,name),set())
        # SBR line locations can point at an enclosing declaration. Exclude
        # only incompatible entities at BOTH ends, never e.g. a using-declaration.
        incompatible = (('ParmVarDecl' in origin and 'FieldDecl' in dest) or
                        ('FunctionDecl' in origin and 'CXXMethodDecl' in dest))
        group = next(k for k in ('both','msvc_only','clang_only') if k in refs)
        sites[key] = dict(target=target,sourceKinds=sorted(origin),targetKinds=sorted(dest),
                          group=group,collision=False)
        if group!='msvc_only' or not incompatible:
            continue
        regions = [(begin,end,fn) for source,begin,end,_,_,fn in audit['functions']
                   if source==file and begin<=line<=end]
        if len(regions)==1:
            sites[key]['function'] = regions[0]
    # Require a unique real member access, at the same Clang destination,
    # within the very function whose signature received the SBR reference.
    for (file,line,col,name),record in sites.items():
        if 'function' not in record:
            continue
        begin,end,_ = record['function']
        uses = [k for k,v in sites.items() if v['group'] in ('clang_only','both')
                and k[0]==file and k[3]==name and begin<=k[1]<=end
                and v['target']==record['target'] and not v['sourceKinds']]
        if len(uses)==1:
            record.update(collision=True,actualUse=uses[0])
    return digest,sites


def normalized(locations):
    return sorted((file.casefold(),line,col) for file,line,col in locations)


def single_document(sites):
    results = {}
    with Parser() as parser:
        for file in sorted({k[0] for k in sites}):
            project = Project(parser,'')
            path = meta.ROOT/file
            project.change(str(path),path.read_text(encoding='utf-8-sig'),1)
            for key in sites:
                source,line,col,_ = key
                if source==file:
                    results[key] = modern.query(project,path,line,col,root=meta.ROOT)
    return results


def summarize(label):
    digest,sites = cohort()  # No predictions are read before this point.
    out = OUTPUT/label
    summary = read(out/'summary.json')
    if summary['reflection']['digest']!=digest or summary['version']!=fingerprint():
        raise ValueError('Reference digest mismatch')
    failures = {tuple(e[:4]):e[5] for e in read(out/'meta-errors.json') if 'union' in e[4]}
    host = read(meta.BASE/'host-cross.json')
    cross = host['crossFile']
    queries = {tuple(q[:4]):q[4:] for q in cross['queries']}
    if host.get('error') or queries.keys()!=sites.keys() or cross['total']!=len(sites):
        raise ValueError('VS Code queries do not match reference cohort')
    solo = single_document(sites)
    counts = defaultdict(Counter)
    rows = []
    for key,record in sites.items():
        target = record['target']
        expected,actual = queries[key]
        predicted = failures.get(key,[target])
        if tuple(expected)!=target or normalized(actual)!=normalized(predicted):
            raise ValueError(f'Host and backend disagree at {key}')
        if normalized(solo[key])!=normalized(predicted):
            raise ValueError(f'Single document and all documents disagree at {key}')
        correct = normalized(actual)==normalized([target])
        for group in ('raw',record['group'],'declaration_collision' if record['collision'] else 'audited'):
            counts[group]['total'] += 1
            counts[group]['correct'] += int(correct)
        rows.append(dict(site=key,**record,actual=actual,correct=correct))
    if counts['raw']['correct']!=cross['correct']:
        raise ValueError('Incorrect host aggregate')
    write(out/'cross-file.json',dict(digest=digest,vscode=host['vscode'],counts=counts,
                                     singleDocumentMatches=len(solo),closed=host['closed'],rows=rows))
    print({k:dict(v) for k,v in counts.items()})


if __name__=='__main__':
    if len(sys.argv)!=2 or not sys.argv[1].isidentifier():
        raise SystemExit('usage: modern_meta_cross.py LABEL')
    summarize(sys.argv[1])
