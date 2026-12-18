"""Audit the entire frozen supplemental cohort. This module is not used by the editor."""
import argparse
from collections import Counter
import csv
from functools import lru_cache
import json
from pathlib import Path
import re

from stl_reference import OUT,profile,source,save,word_at,rows,runtime,kind
from stl_review import single_call,signature
from stl_clangd import ROOT


def load(run):
    result = {}
    for f in (OUT/run).glob('[0-9]*.json'):
        d = json.loads(f.read_bytes())
        p = Path(d['path'])
        for l,c,w,k,status,h in d['rows']:
            key = p,l,c,w
            assert key not in result and status!='error'
            result[key] = k,{(Path(j),i,col) for j,i,col in h}
    assert len(result)==20645
    return result


def exact(pt,w):
    p,l,c = pt
    if not p.is_file() or not 0<=l<len(rows(p)):
        return False
    prefix = rows(p)[l].decode('utf8','replace').encode('utf-16-le')[:2*c].decode('utf-16-le')
    return word_at(p,l+1,len(prefix.encode())+1)==(w,c)


def lsp(patterns):
    records = {}
    for pattern in patterns:
        for file in ROOT.glob(pattern+'/links.jsonl'):
            errors = json.loads((file.parent/'diagnostics.json').read_bytes())
            for row in file.read_text(encoding='utf8').splitlines():
                p,l,c,w,k,h,*extra = json.loads(row)
                key = Path(p),l,c,w
                assert key not in records
                points = {(Path(j),i,col) for j,i,col in h}
                targets = {pt for pt in points if exact(pt,w)}
                usrs = {u for name,u in (extra[0] if extra else []) if name==w and u}
                records[key] = targets,usrs,not errors and points==targets
    return records


def alias_resolver():
    _,ci,_ = runtime()
    tu,errors = profile(source())
    if errors:
        raise ValueError(errors[:3])
    @lru_cache(maxsize=None)
    def canonical(pt,w):
        p,l,c = pt
        if not exact(pt,w):
            return
        line = rows(p)[l].decode('utf8','replace')
        if not re.search(r'\b(typedef|using|namespace)\b',line):
            return
        col = len(line.encode('utf-16-le')[:c*2].decode('utf-16-le').encode())+1
        loc = ci.SourceLocation.from_position(tu,tu.get_file(str(p)),l+1,col)
        cur = ci.Cursor.from_location(tu,loc)
        if kind(cur)=='OVERLOADED_DECL_REF':
            lib = ci.conf.lib
            if lib.clang_getNumOverloadedDecls(cur)!=1:
                return
            cur = lib.clang_getOverloadedDecl(cur,0)
        elif kind(cur)=='USING_DECLARATION':
            child = next((x for x in cur.get_children() if kind(x)=='OVERLOADED_DECL_REF'),None)
            if not child or ci.conf.lib.clang_getNumOverloadedDecls(child)!=1:
                return
            cur = ci.conf.lib.clang_getOverloadedDecl(child,0)
        if kind(cur) in ('TYPEDEF_DECL','TYPE_ALIAS_DECL','NAMESPACE') and cur.spelling==w:
            return cur.get_usr()
    return canonical


def fmt(points):
    return ' | '.join(f'{p}:{l+1}:{c+1}' for p,l,c in sorted(points))


def compare(site,got,expect,ids,evidence,alias):
    p,l,c,w = site
    if not expect:
        return 'unverified',''
    if got==expect:
        return 'equal',''
    if not got:
        return 'missing',''
    aliases = {alias(pt,w) for pt in got|expect}
    if len(aliases)==1 and None not in aliases and aliases<=ids:
        return 'same_declaration',next(iter(aliases))
    if evidence=='symbol' and len(expect)>1 and single_call(p,l,c,w) and all(
            signature(*pt,w) is not None for pt in expect) and len(got)==1 and (
            {pt for pt in expect if len(signature(*pt,w))==1}==got):
        return 'only_unary','one argument, only one candidate accepts it'
    return ('partial' if got & expect else 'different'),''


def split_results(dest):
    with (dest/'review.csv').open(encoding='utf-8-sig',newline='') as f:
        reader = csv.DictReader(f)
        rows = list(reader)
    groups = {'previous':lambda r:r['old'], 'missing':lambda r:not r['current'],
              'differences':lambda r:r['status'] in ('missing','partial','different'),
              'unverified':lambda r:not r['reference']}
    for label,include in groups.items():
        with (dest/(label+'.csv')).open('w',encoding='utf-8-sig',newline='') as f:
            writer = csv.DictWriter(f,fieldnames=reader.fieldnames)
            writer.writeheader()
            writer.writerows(r for r in rows if include(r))


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument('run')
    cli.add_argument('--base')
    cli.add_argument('--instances',default='instances.json')
    cli.add_argument('--suffix',default='')
    args = cli.parse_args()
    old = load('residual')
    actual = load(args.run)
    checked = lsp(['assert-*','single-*'])
    release = lsp(['full-*'])
    assert old.keys()==actual.keys()==checked.keys()
    cases = {(Path(p),l,c,w):{(Path(j),i,b) for j,i,b in h}
             for p,l,c,w,h in json.loads((ROOT/args.instances).read_bytes())}
    spell = {(Path(p),l,c,w):{(Path(j),i,b) for j,i,b in h}
             for p,l,c,w,h in json.loads((ROOT/'spelling.json').read_bytes())}
    alias = alias_resolver()
    totals = Counter()
    summary = {'empty':Counter(),'previous':Counter()}
    reasons = Counter()
    diffs = Counter()
    original = Counter()
    transitions = Counter()
    dest = OUT/args.run/args.suffix
    dest.mkdir(parents=True,exist_ok=True)
    with (dest/'review.csv').open('w',encoding='utf-8-sig',newline='') as stream:
        report = csv.writer(stream)
        report.writerow(['file','line','column','token','cursor','old','current','release','assert','holdout',
                         'reference','status','changed','ids','semantic','spelling','old_status'])
        for s,(kind0,prior) in sorted(old.items()):
            p,l,c,w = s
            got = actual[s][1]
            assert actual[s][0]==kind0
            assert all(exact(pt,w) and pt!=s[:3] for pt in got), (s,got)
            refs,ids,clean = checked[s]
            candidates = release.get(s,(set(),))[0]
            evidence = ''
            expect = set()
            if s in cases:
                evidence = 'instantiated'
                expect = cases[s]
            elif s in spell:
                evidence = 'spelling'
                expect = spell[s]
            elif clean and refs and ids:
                evidence = 'symbol'
                expect = refs
            if expect:
                status,semantic = compare(s,got,expect,ids,evidence,alias)
                if status not in ('equal','same_declaration','only_unary'):
                    diffs[w] += 1
                totals[evidence] += 1
            else:
                semantic = ''
                if got:
                    if refs==got and refs and clean:
                        status = 'unverified_same'
                    elif refs and clean:
                        status = 'unverified_difference'
                    else:
                        status = 'unverified_target'
                elif kind0 in ('target:MACRO_DEFINITION','MACRO_INSTANTIATION'):
                    status = 'macro_without_source'
                elif kind0 in ('UNEXPOSED_ATTR','ALIGNED_ATTR','CXX_OVERRIDE_ATTR','UNEXPOSED_STMT','DECL_STMT') and w in (
                        'align','override','fallthrough','maybe_unused','noalias','noreturn','noinline','allocator',
                        'novtable','empty_bases','selectany'):
                    status = 'attribute'
                elif kind0=='target:PARM_DECL':
                    status = 'macro_parameter'
                elif kind0.startswith('target:') and w.startswith(('__builtin_','__assume','__type_pack','__make_integer')):
                    status = 'intrinsic'
                elif ids and not refs and clean:
                    status = 'symbol_without_other_location'
                else:
                    status = 'unresolved'
                    reasons[kind0] += 1
            group = 'previous' if prior else 'empty'
            summary[group][status] += 1
            totals['with_target' if got else 'without_target'] += 1
            before = ''
            if prior:
                before = compare(s,prior,expect,ids,evidence,alias)[0]
                original[before] += 1
                transitions[before+' -> '+status] += 1
                totals['unchanged' if got==prior else 'changed' if got else 'removed'] += 1
            if not prior and got:
                totals['added'] += 1
            report.writerow([str(p),l+1,c+1,w,kind0,fmt(prior),fmt(got),fmt(candidates),fmt(refs),
                             fmt(cases.get(s,())),evidence,status,got!=prior,' | '.join(sorted(ids)),semantic,fmt(spell.get(s,())),before])
    split_results(dest)
    detail = summary['empty']+summary['previous']
    measured = totals['instantiated']+totals['symbol']+totals['spelling']
    equal = detail['equal']+detail['same_declaration']+detail['only_unary']
    stats = dict(totals=totals,old_status=summary,unresolved=reasons,differences=diffs,
                 original_targets=original,transitions=transitions,
                 supplemental=dict(confirmed=equal,exact=detail['equal'],measured=measured,total=len(old)))
    if args.base:
        baseline = json.loads((OUT/args.base/'counts.json').read_bytes())
        n = sum(sum(x.values())for x in baseline['results'].values())
        assert n==276578 and baseline['files']==272
        correct = sum(x.get('match',0)for x in baseline['results'].values())
        stats['overall'] = dict(confirmed=correct+equal,measured=n+measured,total=n+len(old),
            raw_exact=baseline['raw']['match']+detail['equal'],original=baseline)
    save(dest/'audit.json',stats)
    print(totals,summary,diffs.most_common(25))
    print(stats['supplemental'],stats.get('overall',{}))


if __name__=='__main__':
    main()
