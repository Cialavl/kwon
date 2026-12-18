"""In-memory cross-module edit experiment using the existing, isolated mkvoc IFC snapshot."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from time import perf_counter_ns

from cross_module import ModuleEngine, ModuleSession, Unsupported
from ifc_cpp import Invalid

BASE = Path(__file__).resolve().parents[1]/'build/mkvoc_type_probe'
PROVIDER = 'voc.gui.shared_page_layout_templates.form_with_results'
TRAIN = 'voc.gui.pages.rvc.training.page_train'
GSV = 'voc.gui.pages.gsv.synthesis'
RECEIVERS = {TRAIN:'train',GSV:'gsv'}
ORIGINAL = 'column(body).children(scroll(viewport, std::move(content)), std::move(footer)...)'
VARIANTS = {'original':ORIGINAL,'row':ORIGINAL.replace('column(body)','row(body)'),
            'scroll':'scroll(viewport, std::move(content))','content':'content'}
EXPECTED = {'original':('BoxSpec','BasicVBoxStorage','Body'),
            'row':('BoxSpec','BasicHBoxStorage','Body'),
            'scroll':('ChildrenSpec','BasicSubWindowStorage','Scroll'),
            'content':('BoxSpec','BasicVBoxStorage','Col')}


def expect(ok,message):
    if not ok:
        raise AssertionError(message)


def setup():
    g = ModuleEngine(BASE/'ifc')
    inputs = json.loads((BASE/'inputs.json').read_text(encoding='utf-8'))
    for k,f in g.units.items():
        expect(sha256(f.data).hexdigest()==inputs['files']['ifc/'+k+'.ifc']['sha256'],k)
    sources = {}
    for k in (PROVIDER,*RECEIVERS):
        path = BASE/'cross_src'/g.units[k].source
        data = path.read_bytes()
        expect(g.source_matches(k,data),'source/IFC mismatch: '+k)
        sources[k] = data.decode('utf-8-sig')
    text = sources[PROVIDER]
    expect(text.count(ORIGINAL)==1,'function to edit')
    s = ModuleSession(g,'mkui-builder','Mk::ui',PROVIDER,text,'formWithResults',['formCard'],
                      {k:(sources[k],'layout','root') for k in RECEIVERS})
    expect(not s.failed,s.failed)
    return s,text


def shape(g,t):
    text = g.pretty(t)
    return dict(name=g.name(t.head,True),prefix=text[:155],chars=len(text),
                sha256=sha256(text.encode()).hexdigest())


def describe(s,site,variant):
    g = s.engine
    value = s.cache[site]
    consumer = s.consumers[site]
    prefix = RECEIVERS[site.module]+'Params'
    factory,storage,suffix = EXPECTED[variant]
    path = [prefix+'Card',prefix+suffix]
    typed = s.query(site,path)
    expect(g.name(value.result.head)==factory and g.name(typed.head)==storage,'type '+variant)
    expect(g.equivalent(typed,g.nested(value.result,'Storage')),'downstream field is stale')
    expect(all(record['lvalue'] for record in g.traces),'expected references')
    matches = [g.equivalent(current,old) for current,old in
               [(value.result,consumer.old_result),(value.layout,consumer.old_layout),(value.root,consumer.old_root)]]
    expect(matches==[variant=='original']*3,('stale inferred type',variant,matches))
    entry = dict(caller=site.module,location=f'{g.units[site.module].source}:{site.source_line}',
                 call_index=site.call,decl_reference_index=site.reference_row,
                 resolved_template_index=site.ref[1]>>5,footer_pack=len(g.site_env(site)['footer']),
                 result=shape(g,value.result),layout=shape(g,value.layout),root=shape(g,value.root),
                 equivalent_to_original=matches,field_path=path,subscript=shape(g,typed),lvalue=True)
    if suffix!='Body':
        try:
            s.query(site,[prefix+'Card',prefix+'Body'])
        except Invalid as exc:
            entry['rejected_old_path'] = str(exc)
        else:
            raise AssertionError('obsolete path still resolves')
    return entry


def benchmark(s,text,n=100):
    options = [(text.replace(ORIGINAL,VARIANTS[x]),EXPECTED[x][1]) for x in ('original','row')]
    def once(i):
        value,want = options[i%2]
        t0 = perf_counter_ns()
        expect(s.edit(value),s.failed)
        t1 = perf_counter_ns()
        for site in s.dependents:
            p = RECEIVERS[site.module]+'Params'
            ty = s.query(site,[p+'Card',p+'Body'])
            expect(s.engine.name(ty.head)==want,'stale result during timing')
        t2 = perf_counter_ns()
        return (t1-t0)/1e6,(t2-t0)/1e6
    for i in range(5):
        once(i)
    samples = [once(i) for i in range(n)]
    result = {}
    for col,name in enumerate(('edit_and_retype_two_roots','including_two_path_queries')):
        ordered = sorted(v[col] for v in samples)
        result[name] = dict(n=n,p50_ms=round(ordered[(n-1)//2],3),p95_ms=round(ordered[(95*n-1)//100],3))
    return result


def verify(s,text):
    g = s.engine
    baseline = dict(s.cache)
    expect(len(s.dependents)==2 and {t.module for t in s.dependents}==set(RECEIVERS),'callers')
    expect(len(s.other)==6,'control count')
    expect(all(g.equivalent(entry.result,g.stored_call(site)) for site,entry in baseline.items()),
           'compiled template call baseline mismatch')
    report = dict(provider=PROVIDER,location=g.location(s.definition),
                  signature=' '.join(s.buffer.head),ifcs=len(g.units),
                  control_calls=[dict(module=x.module,site=x.call,callee=g.name(x.ref)) for x in s.other],
                  revisions=[])
    for variant in ('original','row','scroll','content','original'):
        new_buffer = text.replace(ORIGINAL,VARIANTS[variant])
        if report['revisions']:
            expect(s.edit(new_buffer),s.failed)
        checks = [describe(s,site,variant) for site in s.dependents]
        if variant=='original':
            expect(all(s.cache[t]==baseline[t] for t in s.dependents),'restore mismatch')
        expect(all(s.cache[t] is baseline[t] for t in s.other),'unrelated entry replaced')
        report['revisions'].append(dict(revision=s.revision,variant=variant,body=' '.join(s.buffer.body),
                                        consumers=checks))
        print(variant,[(c['caller'].split('.')[-1],c['result']['name'],c['subscript']['name'],
                        c['field_path'][-1]) for c in checks])
    report['unresolved_edits'] = {}
    for kind,edit in [('incomplete',text.replace(ORIGINAL,'')),
                      ('signature',text.replace('Actions... footer','Actions... changedFooter'))]:
        expect(not s.edit(edit) and all(t not in s.cache for t in s.dependents),
               'stale result retained for '+kind)
        for site in s.dependents:
            try:
                s.query(site,[])
            except Unsupported:
                continue
            raise AssertionError('obsolete type exposed')
        report['unresolved_edits'][kind] = s.failed
        expect(s.edit(text) and s.cache==baseline,'recovery failed')
    report['deferred'] = sorted(g.deferred)
    report['timing'] = benchmark(s,text)
    expect(s.edit(text) and s.cache==baseline,'final restore mismatch')
    expect(all(s.evaluations[t]==1 and s.cache[t] is baseline[t] for t in s.other),
           'control invalidation mismatch')
    report['control_evaluations'] = [s.evaluations[t] for t in s.other]
    report['restored'] = True
    report['templates_visited'] = [dict(module=ref[0],name=g.name(ref),location=g.location(ref))
                                   for ref in g.projected]
    out = Path(__file__).with_name('cross_evidence.json')
    out.write_text(json.dumps(report,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
    print(report['unresolved_edits'],report['control_evaluations'],report['timing'])


def main():
    ap = argparse.ArgumentParser()
    choice = ap.add_mutually_exclusive_group(required=True)
    choice.add_argument('--verify',action='store_true')
    choice.add_argument('--variant',choices=tuple(VARIANTS))
    opts = ap.parse_args()
    session,source = setup()
    if opts.verify:
        verify(session,source)
    else:
        expect(session.edit(source.replace(ORIGINAL,VARIANTS[opts.variant])),session.failed)
        for site in session.dependents:
            print(json.dumps(describe(session,site,opts.variant),indent=2))


if __name__=='__main__':
    main()
