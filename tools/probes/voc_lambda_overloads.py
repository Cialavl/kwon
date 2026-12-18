"""Resolve lambda callbacks which CXIndex exposes only as dependent lookups."""
from collections import defaultdict
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import voc_clang as cc
from voc_f12 import OUT,ROOT,relative
from voc_overloads import candidates,inputs,load


def expressions(node):
    if node.get('kind')=='DeclRefExpr':
        yield node
    for child in node.get('inner',()):
        yield from expressions(child)


def inspect(file,scope):
    doc = load(file)
    sites = candidates(doc)
    deps = list(inputs(file,doc))
    def visit(path,tu,code,args):
        command = [str(cc.LLVM/'bin/clang-23.exe'),*args,'-fsyntax-only',
                   '-Xclang','-detailed-preprocessing-record','-Xclang','-ast-dump=json',
                   '-Xclang','-ast-dump-filter='+scope,'-']
        res = subprocess.run(command,input=code.encode(),cwd=file.parent,capture_output=True,timeout=120)
        # For each concrete specialization, use a second, unambiguous call
        # with the same foundReferencedDecl ID *within this AST only*.
        data = code.encode()
        positions = {}
        offset = 0
        for i,row in enumerate(code.split('\n')):
            positions[i] = offset
            offset += len(row.encode())+1
        def point(l,c):
            prefix = code.split('\n')[l].encode('utf-16-le')[:c*2].decode('utf-16-le')
            return positions[l]+len(prefix.encode())
        targets = {(point(l,c),w):(l,c,w) for l,c,w in sites}
        words = {w for l,c,w in sites}
        anchors = defaultdict(set)
        requests = defaultdict(dict)
        stream = res.stdout.decode('utf8').strip()
        while stream:
            tree,n = json.JSONDecoder().raw_decode(stream)
            stream = stream[n:].lstrip()
            for expr in expressions(tree):
                decl = expr.get('foundReferencedDecl',{})
                if decl.get('kind')!='FunctionTemplateDecl' or decl['name'] not in words:
                    continue
                w = decl['name']
                end = expr['range']['end']
                offset = end.get('offset')
                if offset is None or not data.startswith(w.encode(),offset) or end.get('includedFrom'):
                    continue
                if site := targets.get((offset,w)):
                    requests[site][decl['id']] = expr['type']['qualType']
                else:
                    pos = cc.ci.SourceLocation.from_offset(tu,tu.get_file(str(path)),offset)
                    ref = cc.ci.Cursor.from_location(tu,pos).referenced
                    if ref and ref.spelling==w and ref.kind.name=='FUNCTION_DECL':
                        target = cc.destination(ref,w,{})
                        if target and len(target)==3:
                            anchors[decl['id']].add((*target,pos.line))
        records = []
        for site,groups in requests.items():
            rows = []
            for key,signature in groups.items():
                hits = {a[:3] for a in anchors[key]}
                if len(hits)!=1 or not hits<=sites[site]:
                    break
                p,l,c = hits.pop()
                lines = sorted({a[-1] for a in anchors[key]})
                rows.append([relative(file),*site,relative(p),l,c,'template-identity',signature,
                             scope,'same template as '+str(lines)])
            else:
                records.extend(rows)
        print(relative(file),scope,len(records),'matches',len(requests),'sites',flush=True)
        if not records:
            raise ValueError(res.stderr[:220])
        data = dict(consumer=relative(file),errors=res.stderr.decode('utf8','replace').splitlines()[:5],
                    records=records,conflicts=[],digest=hashlib.sha256(cc.source(file).encode()).hexdigest(),
                    inputs=[[str(p),p.stat().st_mtime_ns,p.stat().st_size] for p in deps])
        out = OUT/'overload-traces'/(relative(file)+'.lambda.json')
        out.parent.mkdir(parents=True,exist_ok=True)
        out.write_text(json.dumps(data,ensure_ascii=False),encoding='utf-8')
    cc.collect(file,True,True,True,visitor=visit)


if __name__=='__main__':
    cc.init()
    for arg in sys.argv[1:]:
        file,scope = arg.split('=',1)
        inspect(ROOT/file,scope)
