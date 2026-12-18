"""Merge instantiated references from importing translation units by source site."""
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor,as_completed
from pathlib import Path
import argparse
import json
import re

import voc_clang as cc
from cpp_ast import Parser
from cpp_symbols import Unit,ancestry
from voc_f12 import ROOT,OUT,sources,relative


def bindings(file):
    return cc.CACHE/(relative(file)+'.json')


def plan(interfaces):
    names = defaultdict(set)
    calls = defaultdict(set)
    with Parser() as parser:
        for file in interfaces:
            text = cc.source(file)
            unit = Unit(parser.parse(text,file),file)
            doc = json.loads(bindings(file).read_bytes())
            known = {tuple(row[:3]) for row in doc['rows']}
            for argument,method in cc.range_predicates(file).items():
                if method not in known:
                    names[argument[2]].add(file)
            for decl in unit.declarations.values():
                if decl.kind!='function' or decl.node.kind!='FunctionDefinition':
                    continue
                if not (any(n.kind=='TemplateDeclaration' for n in ancestry(decl.node)) or
                        'auto' in decl.signature()):
                    continue
                for n in decl.node.walk('NameId'):
                    if n.start in unit.declarations or not n.name:
                        continue
                    loc = unit.tree.location(n.start)
                    if (loc['line']-1,loc['utf16'],n.name) not in known:
                        names[n.name].add(file)
                        calls[file].add(decl.name)
    todo = []
    for consumer in sources():
        if consumer.suffix not in ('.cpp','.ixx'):
            continue
        doc = json.loads(bindings(consumer).read_bytes())
        dependencies = {Path(row[0]) for row in doc['inputs'][1:]}
        for file in dependencies.intersection(calls):
            if any(re.search(r'\b'+re.escape(name)+r'\s*[(<]',cc.source(consumer)) for name in calls[file]):
                todo.append(consumer)
                break
    return dict(names),todo


def merge(results):
    for origin,rows in results.items():
        out = bindings(origin)
        doc = json.loads(out.read_bytes())
        known = {tuple(row[:3]) for row in doc['rows']}
        paths = {Path(row[0]):i for i,row in enumerate(doc['inputs'])}
        count = 0
        for site,group in sorted(rows.items()):
            if site in known:
                continue
            for target,consumers in sorted(group.items()):
                p,line,col,*macro = target
                for path in [p,*sorted(consumers)]:
                    if path not in paths:
                        paths[path] = len(paths)
                        st = path.stat()
                        doc['inputs'].append([str(path),st.st_mtime_ns,st.st_size])
                doc['rows'].append([*site,paths[p],line,col,*macro])
                doc.setdefault('instance_sites',[]).append(site)
                count += 1
        print(origin.name,count,flush=True)
        if count:
            temp = out.with_suffix('.tmp')
            temp.write_text(json.dumps(doc,ensure_ascii=False,separators=(',',':')),encoding='utf-8')
            temp.replace(out)


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument('--list',type=Path)
    cli.add_argument('--jobs',type=int,default=4)
    args = cli.parse_args()
    interfaces = [ROOT/p for p in args.list.read_text(encoding='utf-8').splitlines()] if args.list else [
        p for p in sources() if p.suffix=='.ixx']
    names,work = plan(interfaces)
    print('importers',len(work),'dependent names',len(names),flush=True)
    pending = defaultdict(lambda:defaultdict(lambda:defaultdict(set)))
    with ProcessPoolExecutor(args.jobs,initializer=cc.init) as pool:
        jobs = {pool.submit(cc.collect,f,True,True,True,names):f for f in work}
        for job in as_completed(jobs):
            for provider,sites in job.result().items():
                for site,targets in sites.items():
                    for target in targets:
                        pending[provider][site][target].add(jobs[job])
    merge(pending)


if __name__=='__main__':
    main()
