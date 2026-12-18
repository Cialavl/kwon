"""Follow instantiated calls from a real importer into generic lambda bodies."""
import argparse
from collections import defaultdict,deque
from hashlib import sha256
import json
from pathlib import Path
import re

import voc_clang as cc
from voc_kinds import cursor_kind
from voc_f12 import ROOT,OUT,relative


def supplement(file,rows,dependencies,kind,**metadata):
    # Keep the original reference index independent of the second pass.
    paths = dict.fromkeys([file,*sorted(dependencies),*sorted({t[0] for ts in rows.values() for t in ts})])
    inputs = []
    for i,p in enumerate(paths):
        paths[p] = i
        stat = p.stat()
        inputs.append([str(p),stat.st_mtime_ns,stat.st_size])
    data = dict(digest=sha256(cc.source(file).encode()).hexdigest(),inputs=inputs,
                kind=kind,rows=[[*site,paths[p],*target] for site,targets in sorted(rows.items())
                                for p,*target in sorted(targets)],**metadata)
    out = OUT/kind/(relative(file)+'.json')
    out.parent.mkdir(parents=True,exist_ok=True)
    temp = out.with_suffix('.tmp')
    temp.write_text(json.dumps(data,ensure_ascii=False,separators=(',',':')),encoding='utf-8')
    temp.replace(out)
    print(kind,relative(file),len(rows),'sites',len(data['rows']),'locations')


def compatible(tu,file,code,args):
    """Apply missing dependent-template disambiguators in memory only."""
    edits = defaultdict(dict)
    for d in tu.diagnostics:
        if d.severity<3 or not d.location.file or d.spelling!='expected expression':
            continue
        path = Path(str(d.location.file))
        if path not in cc.files:
            continue
        line = d.location.line
        row = cc.line_at(path,line)
        calls = list(re.finditer(r'(?:\.|->)\s*(\w+)\s*<[^;]+>\s*\(\s*\)',row))
        if len(calls)==1 and calls[0].start()<d.location.column<=calls[0].end()+1:
            edits[path][line] = calls[0].start(1)
    if edits:
        unsaved = [(str(file),code)]
        for path,changes in edits.items():
            lines = cc.source(path).split('\n')
            for n,col in changes.items():
                lines[n-1] = lines[n-1][:col]+'template '+lines[n-1][col:]
            unsaved.append((str(path),'\n'.join(lines)))
        tu = cc.idx.parse(str(file),args=args,unsaved_files=unsaved,options=513)
    errors = [str(d) for d in tu.diagnostics if d.severity>=3]
    if errors:
        raise ValueError(errors[:5])
    return tu,edits


def collect(importer,provider):
    doc = json.loads((cc.CACHE/(relative(importer)+'.json')).read_bytes())
    if sha256(cc.source(importer).encode()).hexdigest()!=doc['digest']:
        raise ValueError('outdated importer index')
    dependencies = {importer}
    for p,ns,size in doc['inputs']:
        p = Path(p)
        st = p.stat()
        if (st.st_mtime_ns,st.st_size)!=(ns,size):
            raise ValueError('outdated dependency '+str(p))
        dependencies.add(p)
    known = json.loads((cc.CACHE/(relative(provider)+'.json')).read_bytes())
    bound = {tuple(row[:3]) for row in known['rows']}
    copy = Path(cc.providers[cc.modules[provider]]['copy'])
    if cc.source(copy)!='#pragma once\n'+cc.project(cc.source(provider),cc.providers)[0]:
        raise ValueError('outdated module projection')
    def visit(file,tu,code,args):
        tu,edits = compatible(tu,file,code,args)
        queue = deque()
        for line,col,name,i,*_ in doc['rows']:
            if Path(doc['inputs'][i][0])!=provider:
                continue
            prefix = code.split('\n')[line].encode('utf-16-le')[:2*col].decode('utf-16-le')
            pos = cc.ci.SourceLocation.from_position(tu,tu.get_file(str(file)),line+1,len(prefix.encode())+1)
            ref = cc.ci.Cursor.from_location(tu,pos).referenced
            if ref and ref.spelling==name and ref.location.file and Path(str(ref.location.file))==copy:
                queue.append((ref,0))
        rows = defaultdict(set)
        roles = defaultdict(set)
        seen = set()
        while queue:
            cursor,depth = queue.popleft()
            if cursor.hash in seen or depth>16:
                continue
            if len(seen)>=2048:
                raise ValueError('instantiation traversal exceeded budget')
            seen.add(cursor.hash)
            body = next((k for k in cursor.get_children() if k.kind.name=='COMPOUND_STMT'),None)
            if not body:
                continue
            for node in body.walk_preorder():
                if node.kind.name=='CALL_EXPR':
                    ref = node.referenced
                    if not ref or not ref.location.file:
                        continue
                    # Follow forwarding templates only when they carry a
                    # closure from this provider, including nested invocations.
                    origin = Path(str(ref.location.file))
                    if ((origin==copy and ref.spelling=='operator()') or
                            copy.name in ref.type.get_canonical().spelling):
                        queue.append((ref,depth+1))
                elif node.kind.name=='MEMBER_REF_EXPR' and node.referenced:
                    pos = node.location
                    if not pos.file or Path(str(pos.file))!=copy or pos.line in edits.get(copy,{}):
                        continue
                    word = node.spelling
                    if not word.isidentifier() or node.referenced.spelling!=word:
                        continue
                    col = cc.utf16(cc.line_at(provider,pos.line-1),pos.column,word)
                    site = (pos.line-2,col,word)
                    if col is None or site in bound:
                        continue
                    target = cc.destination(node.referenced,word,{})
                    if target and len(target)==3 and (target[0],target[1])!=(provider,site[0]):
                        rows[site].add(target)
                        roles[site].add(cursor_kind(node.referenced))
        print('visited',len(seen),'specializations',[(k,len(v)) for k,v in sorted(rows.items())])
        if not rows:
            raise ValueError('no new instantiated member references')
        supplement(provider,rows,dependencies,'specializations',importer=relative(importer),
                   roles=[[*s,next(iter(r))] for s,r in roles.items() if len(r)==1 and None not in r],
                   edits={str(cc.files[p]):[l-1 for l in lines] for p,lines in edits.items()})
    cc.collect(importer,True,True,True,visitor=visit)


if __name__=='__main__':
    cli = argparse.ArgumentParser()
    cli.add_argument('importer')
    cli.add_argument('provider')
    args = cli.parse_args()
    cc.init()
    collect(ROOT/args.importer,ROOT/args.provider)
