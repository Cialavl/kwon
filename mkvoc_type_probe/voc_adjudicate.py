"""Compare physical coordinates first, then prove specific C++ equivalences.

Never write to the Clang reference data, drop a frozen site or count an
overlapping overload set as a verified single declaration.
"""
import argparse
from collections import Counter,defaultdict
import csv
from functools import lru_cache
import gzip
import hashlib
import json
from pathlib import Path
import re

from cpp_ast import Parser
from cpp_functions import same_signature,signature
from cpp_navigation import global_cpp,module_owner
from cpp_saved_links import standard_targets
from cpp_symbols import Unit,at_utf16
from semantic_server import Project
import voc_clang as cc
from voc_definitions import cursor
from voc_f12 import ROOT,OUT,relative,sources,target


def csv_rows(folder,name):
    with (folder/name).open(encoding='utf-8-sig') as stream:
        yield from list(csv.reader(stream))[1:]


def point(t):
    return ROOT/t[0],int(t[1]),int(t[2])


def left(site):
    file,line,col = site
    return cc.line_at(file,line).encode('utf-16-le')[:2*(col-1)].decode('utf-16-le')


def short(t):
    return [relative(t[0]),*t[1:]]


def key(row):
    return ROOT/row[0],int(row[1]),int(row[2]),row[3]


def physical(hit,word):
    f,l,c = hit
    found = re.match(r'\w+',cc.line_at(f,l)[len(left(hit)):])
    return bool(found and found[0]==word)


@lru_cache(maxsize=32)
def unit(path):
    return Unit(parser.parse(cc.source(path),path),path)


def symbol(t):
    f,line,col = t
    if f.suffix.lower() not in ('.cpp','.ixx','.cppm','.hpp','.h') or f.stat().st_size>500000:
        return None
    u = unit(f)
    return u.declarations.get(at_utf16(u.tree,line-1,col-1))


def scope(s):
    return '::'.join((*s.scope.path,s.name))


def namespace(t,word):
    """Read an entire qualified namespace opening, including the given component."""
    row = cc.line_at(*t[:2])
    m = re.search(r'\bnamespace\s+([\w:]+)\s*\{',row)
    pos = len(left(t))
    if m and m.start(1)<=pos<m.end(1) and row[pos:].startswith(word):
        return row[m.start(1):pos+len(word)]


def header_witness():
    """Reparse installed headers without Kwon, its type map, or a PCH."""
    args = json.loads((cc.UNITS/'options.json').read_bytes())
    extra = 'boost/container/detail/std_fwd.hpp'
    args += ['-I'+str(p) for p in cc.include_roots() if (p/extra).is_file()]
    code = (OUT/'torch.hpp').read_text(encoding='utf-8')+'\n#include <'+cc.BUILTINS['script']+'>\n#include <'+extra+'>\n'
    file = str(OUT/'sdk-identity.cpp')
    tu = cc.idx.parse(file,args=args,unsaved_files=[(file,code)],options=513)
    errors = [str(d) for d in tu.diagnostics if d.severity>=3]
    if errors:
        raise ValueError(errors[:4])
    return tu


@lru_cache(maxsize=256)
def external(t):
    return cursor(headers,t[0],t[1]-1,t[2]-1)


def sdk_witness(declaration,definition):
    y = external(definition)
    if not y or not y.is_definition() or not y.get_usr():
        return
    if declaration[0].is_relative_to(ROOT):
        s = symbol(declaration)
        if s and s.kind=='forward' and global_cpp(s) and scope(s)==usr_name(y.get_usr()):
            return y.get_usr()
    else:
        x = external(declaration)
        if x and x.get_definition() and x.get_usr()==y.get_usr():
            return x.get_usr()


def usr_name(usr):
    return '::'.join(re.findall(r'@N@(\w+)',usr)+[usr.rsplit('@',1)[-1]])


def comparable(a,b):
    if not a or not b or scope(a)!=scope(b):
        return False
    # A global-module declaration and one declared under C++ language
    # linkage in a named module can denote the same entity.
    return (module_owner(a.unit.module)==module_owner(b.unit.module) or
            all(not s.unit.module or global_cpp(s) for s in (a,b)))


def explain(site,actual,ref,inputs):
    file,line,col,word = site
    if not physical(site[:3],word) or not physical(actual,word):
        return 'open','physical spelling mismatch'
    if actual==ref:
        dest = external(actual)
        if (dest and dest.is_definition() and dest.spelling==word and
                re.search(r'\busing\s+(?:\w+::)+'+re.escape(word)+r'\s*;',
                          '\n'.join(cc.physical(file)[:line-1])) and
                re.match(re.escape(word)+r'\s+\w+::\w+\(',cc.line_at(file,line).strip())):
            return 'lexical-return',dest.get_usr()
        return 'open','changed coordinate without source witness'
    if not actual[0].is_relative_to(ROOT) and not actual[0].is_relative_to(OUT.parent/'sysroots') and (
            not actual[0].suffix or actual[0].suffix=='.h'):
        usr = sdk_witness(ref,actual)
        if not usr:
            return 'open','no definition in fresh header parse'
        full = usr_name(usr)
        if full.startswith('std::'):
            before = left(site[:3])
            qualifiers = re.search(r'((?:\w+::)+)$',before)
            if qualifiers:
                qualified = qualifiers[1]+word
                if qualified!=full:
                    first,_,tail = qualified.partition('::')
                    aliases = set(re.findall(r'\bnamespace\s+'+re.escape(first)+
                                             r'\s*=\s*([\w:]+)\s*;',cc.source(file)))
                    if len(aliases)!=1 or aliases.pop()+'::'+tail!=full:
                        return 'open','unconfirmed namespace alias'
            if actual in std_targets(full):
                return 'msvc-ifc+usr',full
        return 'class-usr',usr
    if actual[0].is_relative_to(OUT.parent/'sysroots'):
        path = OUT/'posix'/(relative(file)+'.json')
        if path.exists():
            doc = json.loads(path.read_bytes())
            if (doc['target']=='x86_64-linux-gnu' and
                any([line-1,col-1,word]==r[:3] and (Path(doc['inputs'][r[3]][0]),r[4]+1,r[5]+1)==actual
                    for r in doc['rows']) and
                re.search(r'#\s*define\s+'+word+r'\b',cc.line_at(*actual[:2]))):
                return 'platform',doc['target']
    if actual[0] not in inputs or ref[0] not in inputs:
        return 'open','declaration outside input graph'
    first,second = namespace(actual,word),namespace(ref,word)
    if first and second and first==second and not actual[0].is_relative_to(ROOT):
        return 'namespace',first
    if first and second and first==second and file==actual[0] and not ref[0].is_relative_to(ROOT):
        return 'namespace',first
    a = symbol(actual)
    if a and a.kind=='namespace' and not physical(ref,word):
        # The physical macro invocation is not itself a spelling of the
        # namespace. Check the source namespace and actual qualifier.
        line_text = cc.line_at(*ref[:2])
        macro = external(ref)
        if (macro and macro.kind.name=='MACRO_INSTANTIATION' and macro.get_definition()
                and scope(a)==word and re.search(r'\b\w+\(\s*'+word+r'\s*[,)]',line_text) and
                cc.line_at(file,line)[len(left(site[:3])):].startswith(word+'::')):
            return 'namespace-vs-macro',scope(a)
    b = symbol(ref)
    if a and b and a.kind==b.kind=='namespace' and scope(a)==scope(b) and '@anonymous' not in a.scope.path:
        return 'namespace',scope(a)
    if not comparable(a,b):
        return 'open','owner or module mismatch'
    if a.kind=='class' and b.kind=='forward':
        return 'class-body',scope(a)
    if a.kind==b.kind=='function' and (a.node.kind=='FunctionDefinition')!=(b.node.kind=='FunctionDefinition'):
        sig = signature(a)
        if sig and same_signature(a,sig,b) and same_signature(b,signature(b),a):
            return 'declaration-body',scope(a)+' '+str(sig.params)
    return 'open','no verified relation'


@lru_cache(maxsize=128)
def std_targets(full):
    result = set()
    for hit in standard_targets(project.bind,full):
        f,l,c,valid = target(hit,full.split('::')[-1])
        if valid:
            result.add(point((f,l,c)))
    return result


def audit(folder,baseline):
    frozen = {key(r):r for r in csv_rows(baseline,'different-targets.csv')}
    now = {key(r):r for r in csv_rows(folder,'different-targets.csv')}
    counts,old = Counter(),Counter()
    cases = defaultdict(list)
    for site in sorted(set(frozen)|set(now)):
        cases[site[0]].append(site)
    rows = []
    for file,sites in cases.items():
        doc = json.loads((cc.CACHE/(relative(file)+'.json')).read_bytes())
        inputs = {Path(p) for p,_,_ in doc['inputs']}
        with gzip.open(folder/(relative(file)+'.json.gz'),'rt',encoding='utf-8') as f:
            run = json.load(f)
        if run['sha']!=hashlib.sha256(file.read_bytes()).hexdigest():
            raise ValueError('stale source '+str(file))
        results = {(file,l,c,w):(status,hits) for l,c,w,_,status,hits in run['rows']}
        for site in sites:
            row = frozen.get(site,now.get(site))
            ref = point(json.loads(row[8])[0])
            status,hits = results[site]
            actual = point(hits[0]) if len(hits)==1 else None
            if status=='single' and actual and hits[0][-1] and len(json.loads(row[8]))==1:
                state,reason = explain(site,actual,ref,inputs)
            else:
                state,reason = 'open',status
            if site in frozen:
                old[state]+=1
            if site in now:
                counts[state]+=1
            rows.append([relative(file),*site[1:],int(site in frozen),state,reason,
                         *(short(actual) if actual else ['','','']),*short(ref),row[9]])
    with (folder/'adjudication.csv').open('w',encoding='utf-8-sig',newline='') as f:
        writer = csv.writer(f)
        writer.writerow(['文件','行','列','名称','原分歧','依据','身份','本次目标','行','列','Clang 目标','行','列','原文'])
        writer.writerows(rows)
    summary = json.loads((folder/'audit.json').read_bytes())
    raw = Counter()
    for group in summary['targets'].values():
        raw.update(group)
    assert sum(counts.values())==raw['different'] and sum(old.values())==len(frozen)
    assert len(list(sources()))==summary['files']
    assert sum(1 for _ in csv_rows(folder,'overlap.csv'))==raw['overlap']
    total = sum(raw.values())
    proven = raw['exact']+raw['different']-counts['open']
    result = dict(raw=raw,reasons=counts,previous=old,comparable=total,
                  matched=proven,unverified=total-proven,agreement=proven/total)
    (folder/'adjudication.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(result)
    print('unverified',Counter(r[3] for r in rows if r[5]=='open').most_common(20))


if __name__=='__main__':
    cli = argparse.ArgumentParser()
    cli.add_argument('run')
    cli.add_argument('--baseline',default='round11')
    args = cli.parse_args()
    cc.init()
    headers = header_witness()
    with Parser() as parser:
        project = Project(parser,'original')
        audit(OUT/args.run,OUT/args.baseline)
