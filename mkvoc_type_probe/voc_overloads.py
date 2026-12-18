"""Separate dependent lookup sets from actual instantiations in the saved index.

No report/answer file is an input. Keep the raw index immutable for comparison.
"""
import argparse
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor,as_completed
import hashlib
import json
from pathlib import Path
import re
import time

import voc_clang as cc
from voc_f12 import OUT,ROOT,relative,sources
from voc_specializations import supplement


def load(file):
    return json.loads((cc.CACHE/(relative(file)+'.json')).read_bytes())


def inputs(file,doc):
    if hashlib.sha256(cc.source(file).encode()).hexdigest()!=doc['digest']:
        raise ValueError('stale source '+str(file))
    for path,ns,size in doc['inputs']:
        p = Path(path)
        stat = p.stat()
        if (stat.st_mtime_ns,stat.st_size)!=(ns,size):
            raise ValueError('stale dependency '+path)
        yield p


def candidates(doc):
    rows = defaultdict(set)
    for l,c,w,i,a,b,*tail in doc['rows']:
        if not tail:
            rows[l,c,w].add((Path(doc['inputs'][i][0]),a,b))
    return {s:h for s,h in rows.items() if len(h)>1}


def plan():
    files = list(sources())
    cases = {}
    for file in files:
        doc = load(file)
        if rows := candidates(doc):
            cases[file] = rows
    work = defaultdict(dict)
    for consumer in files:
        doc = load(consumer)
        if consumer in cases:
            work[consumer][consumer] = cases[consumer]
        # Identify actual importers via references to symbols declared in the
        # provider. The dependency list alone includes transitive imports.
        if consumer.suffix not in ('.cpp','.ixx'):
            continue
        refs = {i for l,c,w,i,*rest in doc['rows'] if i}
        for i in refs:
            provider = Path(doc['inputs'][i][0])
            if provider in cases and provider.suffix=='.ixx':
                work[consumer][provider] = cases[provider]
    return cases,work


class Instances:
    def __init__(self,sites):
        self.sites = sites
        self.words = {s[2] for rows in sites.values() for s in rows}
        self.lines = {(f,l+1) for f,rows in sites.items() for l,c,w in rows}
        self.visited = set()
        self.hits = defaultdict(dict)
        self.ambiguous = {}

    def add(self,file,site,ref,owner,source):
        if not ref or ref.kind.name=='OVERLOADED_DECL_REF' or ref.spelling!=site[2]:
            return
        target = cc.destination(ref,site[2],{})
        if not target or len(target)!=3:
            return
        key = file,site
        if target not in self.sites[file][site]:
            self.ambiguous[key] = str(target)
            return
        if target not in self.hits[key]:
            self.hits[key][target] = (source,ref.type.spelling[:240],
                                      owner.displayname[:200] if owner else '',ref.get_usr()[:350])

    def record(self,tu,r,path,line,byte,word):
        file = cc.files.get(path,path)
        line -= int(path in cc.files)
        if (file,line) not in self.lines:
            return
        col = cc.utf16(cc.line_at(file,line),byte,word)
        site = line-1,col,word
        if site not in self.sites[file]:
            return
        owner = r.container.contents if r.container else None
        if owner:
            owner._tu = tu
        node = r.cursor
        node._tu = tu
        # The index callback's entity may be just one item of an
        # OverloadExpr. Only use a ref actually selected by the expression.
        self.add(file,site,node.referenced,owner,'bound-reference')
        if not owner or owner.kind.name not in ('FUNCTION_DECL','CXX_METHOD','CONSTRUCTOR',
                'CONVERSION_FUNCTION','DESTRUCTOR') or owner.hash in self.visited:
            return
        self.visited.add(owner.hash)
        # The indexing callback can repeat the pattern's unresolved cursor
        # even when its enclosing specialization has a concrete CallExpr.
        for cur in owner.walk_preorder():
            if cur.kind.name not in ('MEMBER_REF_EXPR','DECL_REF_EXPR','TYPE_REF','TEMPLATE_REF'):
                continue
            pos = cur.location
            if not pos.file:
                continue
            orig = Path(str(pos.file))
            src = cc.files.get(orig,orig)
            ln = pos.line-int(orig in cc.files)
            if (src,ln) not in self.lines:
                continue
            ref = cur.referenced
            if not ref or ref.spelling not in self.words:
                continue
            w = ref.spelling
            key = ln-1,cc.utf16(cc.line_at(src,ln),pos.column,w),w
            if key in self.sites[src]:
                self.add(src,key,ref,owner,'instantiated-body')


def analyze(consumer,sites):
    t = time.monotonic()
    deps = list(inputs(consumer,load(consumer)))
    for provider in sites:
        if provider!=consumer:
            copy = Path(cc.providers[cc.modules[provider]]['copy'])
            if cc.source(copy)!='#pragma once\n'+cc.project(cc.source(provider),cc.providers)[0]:
                raise ValueError('stale interface '+str(provider))
    obs = Instances(sites)
    def visit(file,tu,code,args):
        alt = cc.default_view(tu,file,code,args)
        if alt is not None:
            tu = alt
        if any(d.severity>=3 and d.spelling=='expected expression' for d in tu.diagnostics):
            from voc_specializations import compatible
            try:
                tu,_ = compatible(tu,file,code,args)
            except ValueError:
                pass
        cc.instance_references(tu,file,None,{},providers_only={},observe=obs)
        for src,rows in sites.items():
            path = file if src==file else Path(cc.providers[cc.modules[src]]['copy'])
            for site in rows:
                l,c,w = site
                prefix = cc.physical(src)[l].encode('utf-16-le')[:c*2].decode('utf-16-le')
                pos = cc.ci.SourceLocation.from_position(tu,tu.get_file(str(path)),
                    l+1+int(src!=file),len(prefix.encode())+1)
                cur = cc.ci.Cursor.from_location(tu,pos)
                obs.add(src,site,cur.referenced,None,'cursor')
        return [str(d) for d in tu.diagnostics if d.severity>=3]
    errors = cc.collect(consumer,True,True,True,visitor=visit)
    records = []
    for (file,site),hits in obs.hits.items():
        for (path,l,c),evidence in hits.items():
            records.append([relative(file),*site,relative(path),l,c,*evidence])
    out = OUT/'overload-traces'/(relative(consumer)+'.json')
    out.parent.mkdir(parents=True,exist_ok=True)
    data = dict(consumer=relative(consumer),errors=errors,records=records,
                digest=hashlib.sha256(cc.source(consumer).encode()).hexdigest(),
                inputs=[[str(p),p.stat().st_mtime_ns,p.stat().st_size] for p in deps],
                conflicts=[[relative(p),*s,t] for (p,s),t in obs.ambiguous.items()])
    tmp = out.with_suffix('.tmp')
    tmp.write_text(json.dumps(data,ensure_ascii=False),encoding='utf-8')
    tmp.replace(out)
    return len(obs.hits),len(records),len(obs.ambiguous),round(time.monotonic()-t,1)


def traced(cases):
    hits = defaultdict(lambda:defaultdict(dict))
    deps = defaultdict(set)
    for path in sorted((OUT/'overload-traces').rglob('*.json')):
        data = json.loads(path.read_bytes())
        consumer = ROOT/data['consumer']
        dependencies = set(inputs(consumer,data))
        if data['conflicts']:
            raise ValueError((path,data['conflicts']))
        for name,l,c,w,header,a,b,method,sig,owner,usr in data['records']:
            file,site,target = ROOT/name,(l,c,w),(ROOT/header,a,b)
            # Some class-valued NTTPs have no libclang USR. Require the
            # concrete enclosing specialization and exact typed source ref.
            if target not in cases[file][site] or not (usr or (sig and owner)):
                raise ValueError((name,site,target,usr))
            deps[file].update(dependencies)
            evidence = dict(consumer=relative(consumer),method=method,signature=sig,owner=owner,
                            identity=usr,diagnostics=len(data['errors']))
            hits[file][site].setdefault(target,[]).append(evidence)
    return hits,deps


def merge(cases):
    hits,deps = traced(cases)
    single = multi = 0
    missing = []
    for file,sites in cases.items():
        deps[file].update(inputs(file,load(file)))
        deps[file].add(cc.CACHE/(relative(file)+'.json'))
        for site in sites:
            if not hits[file][site]:
                missing.append((relative(file),site))
    if missing:
        raise ValueError(('missing evidence',missing))
    for file,rows in hits.items():
        proof = []
        for site,targets in sorted(rows.items()):
            single += len(targets)==1
            multi += len(targets)>1
            for (p,a,b),examples in sorted(targets.items()):
                proof.append([*site,relative(p),a,b,examples])
        supplement(file,rows,deps[file],'overloads',proof=proof)
    print(single,'unique',multi,'multiple',len(hits),'files')


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument('--jobs',type=int,default=3)
    cli.add_argument('--select',default='.')
    cli.add_argument('--skip',default='^$')
    cli.add_argument('--list',action='store_true')
    cli.add_argument('--merge',action='store_true')
    args = cli.parse_args()
    cases,work = plan()
    print(len(cases),'sources',sum(map(len,cases.values())),'sites',len(work),'consumers')
    if args.merge:
        return merge(cases)
    todo = {f:s for f,s in work.items() if re.search(args.select,relative(f)) and not re.search(args.skip,relative(f))}
    if args.list:
        for f,s in sorted(todo.items()):
            print(relative(f),','.join(p.stem for p in s))
        return
    with ProcessPoolExecutor(args.jobs,initializer=cc.init) as pool:
        pending = {pool.submit(analyze,f,s):f for f,s in todo.items()}
        for future in as_completed(pending):
            print(relative(pending[future]),*future.result(),flush=True)


if __name__=='__main__':
    main()
