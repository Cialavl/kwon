"""Produce a local, searchable coverage and discrepancy report."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re
from xml.etree import ElementTree

from corpus import OUT,FIXED,put,read,write,source
from analyze import clean,inventory,version


def report():
    corpus = read(FIXED/'manifest.json')
    rows,pages = corpus['samples'],corpus['pages']
    native = read(OUT/'compile-summary.json')
    states = native['results']
    link = read(OUT/'linked.json')
    compiled = set(link['objects'])
    linked = compiled-set(link['excluded'])
    programs = {k for k in linked if link['objects'][k]['entry']}
    analysis = read(OUT/'analysis.json')
    ast = analysis['results']
    controls = read(OUT/'controls.json')
    project = ElementTree.parse(FIXED/'KwonCppReference.vcxproj')
    project_keys = {Path(it.attrib['Include']).stem for it in project.iterfind('.//{*}ClCompile')}
    data = (OUT/link['image']).read_bytes()
    table = (OUT/'kwon-cppreference.map').read_bytes()
    entries = {m[1].decode() for m in re.finditer(rb'\bkwon_(ex_[a-f0-9]{16})_main\b',table)}
    if not (analysis['version']==version() and set(rows)==set(states)==set(ast)==project_keys-{'entry'}
            and compiled=={k for k in rows if states[k]=='compiled'}
            and len(linked)==link['linked'] and entries==programs
            and sha256(data).hexdigest()==link['sha256'] and sha256(table).hexdigest()==link['mapHash']):
        raise ValueError('Project, analysis or link inputs changed')
    for key,row in rows.items():
        if not (row['sha256']==ast[key]['sha256']==sha256(source(key).read_bytes()).hexdigest()):
            raise ValueError('Changed input: '+key)
    before = OUT/'analysis-before.json'
    baseline = read(before)['results'] if before.is_file() else {}
    comparable = baseline.keys()==ast.keys() and all(baseline[k]['sha256']==ast[k]['sha256'] for k in rows)
    good = {k for k in rows if clean(ast[k])}
    accepted = good & compiled
    def summary(ids):
        return dict(total=len(ids),clean=len(ids & good),
                    rangeClean=sum(not ast[k]['ranges']['issues'] for k in ids & good),
                    noIncludeIssue=sum(not ast[k]['diagnostics'].get('include') for k in ids & good),
                    previous=sum(clean(baseline[k]) for k in ids) if comparable else None)
    sets = dict(all=set(rows),compiled=compiled,linked=linked,programs=programs)
    groups = {name:summary(ids) for name,ids in sets.items()}
    controls_seen = {n for r in controls.values() if r['passed'] for n in r['ast']['kinds']}
    kinds = inventory()
    seen = {n for k in good for n in ast[k]['kinds']}
    confirmed = {n for k in accepted for n in ast[k]['kinds']}
    coverage = dict(available=len(kinds),source=len(seen & kinds),compiled=len(confirmed & kinds),
                    combined=len((controls_seen | seen) & kinds),
                    checked=len((controls_seen | confirmed) & kinds),
                    missing=sorted(kinds-seen-controls_seen),unchecked=sorted(kinds-confirmed-controls_seen))
    language = [p for p in pages if p.startswith('cpp/language/')]
    report = dict(archive=corpus['archive'],digest=corpus['sha256'],exeSha256=link['sha256'],
                  backend=analysis['version'],pages=len(pages),withCode=sum(bool(r['ids']) for r in pages.values()),
                  blocks=sum(len(r['sites']) for r in rows.values()),lines=sum(r['lines'] for r in rows.values()),
                  nodes=sum(r.get('nodes',0) for r in ast.values()),symbols=sum(r.get('symbols',0) for r in ast.values()),
                  languagePages=len(language),noLanguageBlock=sorted(p for p in language if not pages[p]['ids']),
                  exceptions=[k for k in ast if ast[k].get('error')],groups=groups,kinds=coverage,
                  controls=len(controls),passed=sum(v['passed'] for v in controls.values()),
                  unlinked=sorted(compiled-linked),diagnosed=sorted(compiled-good))
    if comparable:
        report['newDiagnostics'] = [k for k in rows if clean(baseline[k]) and k not in good]
    write(OUT/'coverage.json',report)
    def item(k):
        info = ast[k]
        sites = [dict(label=f"{page[4:-5]}  #{index}",url=pages[page]['url'])
                 for page,index in rows[k]['sites']]
        issue = info.get('error','')
        if info.get('first'):
            first = info['first'][0]
            issue = str(first['span'][0])+' · '+first['message']
        kind = ('program' if k in programs else 'linked' if k in linked else
                'unresolved' if k in compiled else 'rejected')
        code = ''
        if kind=='rejected':
            log = read(OUT/'msvc'/(k+'.json'))['log']
            hit = re.search(r'\b[CD]\d{4}\b',log)
            code = hit[0] if hit else '诊断'
        return dict(id=k,sites=sites,status=kind,error=issue,code=code,
                    missing=info.get('diagnostics',{}).get('include',0),
                    kinds=sorted(info.get('kinds',{})),lines=rows[k]['lines'])
    payload = dict(summary=report,items=[item(k) for k in rows],kinds=sorted(kinds),
                   controls=[dict(id=k,passed=v['passed'],expected=v['expected'],
                                  file='controls/'+k+('.ixx' if k in ('interface','private','partition') else '.cpp'))
                             for k,v in controls.items()])
    if (OUT/'grammar-coverage.json').is_file() and (OUT/'grammar-corpus.json').is_file():
        directed = read(OUT/'grammar-coverage.json')
        raw = read(OUT/'grammar-corpus.json')
        if raw['digest']!=directed['sha256'] or any(raw['hashes'].get(k)!=r['sha256'] for k,r in ast.items()):
            raise ValueError('Grammar samples or corpus changed')
        examples = {}
        for name,v in directed['manual'].items():
            examples[name] = dict(manual=v,branches=[])
        for key,v in directed['alternatives'].items():
            examples[key.split('/')[0]]['branches'].append(v)
        details = {}
        observed = set()
        for mode in ('preprocessing','translation','expanded'):
            if mode not in raw:
                continue
            group = raw[mode]
            observed.update(c for row in group['rows'].values() for c in row.get('choices',()))
            failures = {k:r for k,r in group['rows'].items() if r['status'] not in ('accepted','not_compiled','other_directives')}
            details[mode] = dict(counts=group['counts'],inputs=group['inputs'],failures=failures)
        payload['grammar'] = dict(totals=directed['totals'],examples=examples,observed=sorted(observed),**details)
    template = Path(__file__).with_name('report.html').read_text(encoding='utf8')
    serialized = json.dumps(payload,ensure_ascii=False,separators=(',',':')).replace('<',r'\u003c')
    put(OUT/'report.html',template.replace('/*PAYLOAD*/',serialized).encode('utf8'))
    print(groups)
    print(coverage)
    print('Unlinked',len(compiled-linked),'MSVC accepted with Kwon syntax diagnostics',len(compiled-good),
          'controls',report['passed'],'/',len(controls))


if __name__=='__main__':
    report()
