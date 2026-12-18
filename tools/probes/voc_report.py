"""Describe the current functional run only, without historical source positions."""
from collections import Counter
from contextlib import ExitStack
from pathlib import Path
import argparse
import csv
import hashlib
import json
import re

from voc_f12 import OUT,ROOT,data,relative,sources

ATTR = re.compile(r'\[\[[^\]]*\b(?:maybe_unused|nodiscard|noreturn|likely|unlikely|fallthrough|deprecated|'
                  r'no_unique_address|carries_dependency|assume)\b')
NOT_REF = ('directive','decl','function','body')


def category(word,src,site,symbols,inactive,declared):
    line,col = site[:2]
    if site in symbols:
        return 'declaration-'+symbols[site]
    if site in declared:
        return 'compiler-declaration'
    if (word in ('maybe_unused','nodiscard','noreturn','likely','unlikely','fallthrough','deprecated',
                 'no_unique_address','carries_dependency','assume') and ATTR.search(src)):
        return 'attribute'
    if word in ('__declspec','__uuidof','__stdcall','__cdecl','__fastcall','__forceinline','__restrict',
                '__vectorcall','__int64','__int32','__inline','__debugbreak','__assume','__try','__except'):
        return 'ms-extension'
    if word in ('dllexport','dllimport','noinline','align','novtable') and '__declspec' in src:
        return 'ms-extension'
    if any(a<line<b for a,b in inactive):
        return 'inactive'
    return 'reference'


def render(name):
    out = OUT/name
    manifest=json.loads((out/'manifest-sha256.json').read_bytes())
    if manifest!={relative(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in sources()}:
        raise ValueError('Current sources differ from this functional run')
    totals = Counter()
    missing = Counter()
    groups = {}
    comparison = {}
    file_counts = []
    counterpart = Counter()
    tools = Counter()
    seen = set()
    with ExitStack() as context:
        def output(file,cols):
            stream = context.enter_context((out/file).open('w',encoding='utf-8-sig',newline=''))
            writer = csv.writer(stream)
            writer.writerow(cols)
            return writer
        columns = ['文件','行','列 UTF-16','标识符','类别','语法位置','结果','实际目标','Clang 辅助目标','源码']
        failed = output('unresolved.csv',columns)
        candidates = output('candidates.csv',columns)
        mismatch = output('different-targets.csv',columns)
        overlap = output('overlap.csv',columns)
        funcs = output('functions.csv',columns)
        syntax = output('non-references.csv',columns)
        details = output('files.csv',['文件','行数','引用位置','无目标','跳回自身','坐标不匹配',
                                      '候选不唯一','宏展开','单一目标','Clang 诊断数','AST 诊断数'])
        for info in data(out):
            f = info['file']
            seen.add(f)
            raw = (ROOT/f).read_bytes()
            src = raw.decode('utf-8-sig').split('\n')
            if info['sha']!=manifest[f] or info['sha']!=hashlib.sha256(raw).hexdigest():
                raise ValueError('Source changed '+f)
            # The optional editor cache is contextual evidence, never a historical oracle.
            binding=OUT/'bindings'/(f+'.json')
            doc=dict(inputs=[],rows=[],errors=0)
            if binding.is_file():
                from benchmarks.refresh_voc import good
                if good(ROOT/f,binding):
                    doc=json.loads(binding.read_bytes())
                else:
                    tools['stale']+=1
            else:
                tools['missing']+=1
            paths = [relative(x[0]) for x in doc['inputs']]
            targets = {}
            if doc['inputs']:
                tools['diagnostics' if doc['errors'] else 'clean']+=1
            tools['instantiated']+=int(bool(doc.get('instantiated')))
            tools['instances']+=len(doc.get('instance_sites',()))
            for a,b,w,i,l,c,*extra in doc['rows']:
                targets.setdefault((a+1,b+1,w),set()).add((paths[i],l+1,c+1))
            symbols = {tuple(row[:3]):row[3] for row in info.get('declarations',[])}
            declared = {(a+1,b+1,w) for a,b,w in doc.get('declarations',[])}
            stats = Counter()
            failed_here = 0
            for l,c,w,k,status,t in info['rows']:
                if k in ('decl','directive'):
                    continue
                site = l,c,w
                actual = {tuple(hit[:3]) for hit in t}
                ref = targets.get(site,set())
                row = src[l-1]
                tag = category(w,row,site,symbols,doc.get('inactive',()),declared)
                def record(writer):
                    writer.writerow([f,l,c,w,tag,k,status,json.dumps(sorted(actual),ensure_ascii=False),
                                     json.dumps(sorted(ref),ensure_ascii=False),'  '+row.strip()[:350]])
                if k in ('function','body'):
                    counterpart[status]+=1
                    record(funcs)
                    continue
                totals[status]+=1
                stats[status]+=1
                groups.setdefault(tag,Counter())[status]+=1
                if ref:
                    key = 'diagnostics' if doc['errors'] else 'clean'
                    state = ('exact' if len(actual)==len(ref)==1 and actual==ref else 'none' if not actual else
                             'overlap' if actual & ref else 'different')
                    comparison.setdefault(key,Counter())[state]+=1
                    if state=='different':
                        record(mismatch)
                    elif state=='overlap':
                        record(overlap)
                if status=='multi':
                    record(candidates)
                elif status not in ('single','expansion'):
                    if tag not in ('reference','inactive'):
                        record(syntax)
                    else:
                        failed_here+=1
                        missing[w]+=1
                        record(failed)
            details.writerow([f,info['lines'],sum(stats.values()),stats['miss'],stats['self'],
                              stats['check'],stats['multi'],stats['expansion'],stats['single'],doc['errors'],
                              info['diagnostics']])
            file_counts.append((failed_here,f))
    if seen!={relative(p) for p in sources()}:
        raise ValueError('Missing translation units')
    summary = dict(files=len(seen),raw=totals,groups=groups,targets=comparison,purpose='functional',
                   counterparts=counterpart,clang=tools,missing=missing.most_common(),
                   file_misses=sorted(file_counts,reverse=True))
    (out/'audit.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
    print(totals,comparison,tools)
    print('open',sum(missing.values()),missing.most_common(14))
    print([(Path(f).name,n) for n,f in summary['file_misses'][:10]])
    print(groups)


if __name__=='__main__':
    cli = argparse.ArgumentParser()
    cli.add_argument('run')
    render(cli.parse_args().run)
