"""mkvoc input fixtures and independent assertions for the IFC-only interpreter."""
from pathlib import Path
import argparse
from time import perf_counter_ns
import json
from ifc_cpp import T, Invalid, Unsupported, single
from ifc_eval import Engine, Value

IFCS = Path(__file__).resolve().parents[1]/'build/mkvoc_type_probe/ifc'
WINDOW = 'voc.gui.main_window'
PAGE = 'voc.gui.pages.system.settings.page'
LAYOUT = 'voc.gui.main_layout'
COMPONENTS = 'voc.gui.components'
PATH = 'setTabs tabGeneral tabGeneralWrap generalScroll tabGeneralCol pathsCard pathsCol'
MONITOR = 'body content monitor'
LONG = PATH+' rowRoot content source value'


def expect(ok,why):
    if not ok:
        raise AssertionError(why)


def setup():
    g = Engine(IFCS)
    g.gather([WINDOW,PAGE,LAYOUT,COMPONENTS])
    roots = {'window':g.field(WINDOW,'MainWindow','window'),
             'root':g.field(PAGE,'SettingsPage','root')}
    for mod,name in [(PAGE,'SettingsPage'),(LAYOUT,'ShortcutSheet')]:
        f = g.units[mod]
        row = single((i for i,r in g.rows(mod,'decl.scope') if f.name(r[0])==name),name)
        roots[name] = T((mod,row<<5|6))
    return g,roots


def render(g,v):
    canonical = T(v.ty.head,tuple(g.norm(x) for x in v.ty.args))
    s = g.pretty(canonical)
    if len(s)>400:
        s = g.name(v.ty.head,True)+'<...>'
    return s+('&' if v.lvalue else '')


def query(g,t,path):
    g.traces.clear()
    g.events.clear()
    for ident in path.split():
        arg = g.literal_arg('mkui-builder','_id',ident)
        v = g.subscript(t,arg)
        g.traces[-1]['input'] = ident
        t = v.ty
    return v


def bench(g,t,path,n=60):
    for i in range(3):
        query(g,t,path)
    samples = []
    for i in range(n):
        start = perf_counter_ns()
        query(g,t,path)
        samples.append((perf_counter_ns()-start)/1e6)
    samples.sort()
    return dict(n=n,p50_ms=round(samples[(n-1)//2],3),p95_ms=round(samples[(95*n-1)//100],3))


def controls(g,col):
    # Only modify token tuples returned by this interpreter, never the IFC or source files.
    results = []
    for location in ('layout.cppm:511','layout.cppm:255'):
        ref = single((f for f in g.used if g.location(f)==location),location)
        w = g.words(ref)
        if location.endswith(':511'):
            expect(' '.join(w)=='{ return detail :: widgetRef ( at < Key > ( ) ) ; }',w)
            new = w[:2]+w[6:-3]+w[-2:]
            expected = 'Mk::wg2::detail::ComponentStorage<"rowRoot",voc::ui::PathRow>&'
        else:
            expect(' '.join(w[-6:])=='return idx . first ; }',w[-6:])
            new = w[:-5]+('0',)+w[-2:]
            expected = 'voc::ui::SectionTitle&'
        g.overrides[ref] = new
        try:
            actual = render(g,query(g,col,'rowRoot'))
            expect(actual==expected,(location,actual))
            results.append(dict(location=location,return_tokens=' '.join(new[new.index('return'):] if
                                location.endswith(':511') else new[-4:]),result=actual))
        finally:
            g.overrides.clear()
        expect(render(g,query(g,col,'rowRoot'))=='voc::ui::PathRow&','restoring original body')
    return results


def verify(g,roots):
    report = dict(ifcs=len(g.units),constants=len(g.constants),positive=[],negative=[])
    label = 'Mk::wg2::Label<"heading",void>&'
    value = 'Mk::wg2::EllipsisLabel<"value",void,std::tuple<>>&'
    for name,path,result in [
        ('window',MONITOR+' summary facts heading',label),
        ('window',MONITOR+' recent events head heading',label),
        ('root',PATH+' rowRoot','voc::ui::PathRow&'),
        ('root',PATH+' pathsHead','voc::ui::SectionTitle&'),
        ('root',LONG,value),('SettingsPage',LONG,value),
        ('ShortcutSheet','heading',label)]:
        v = query(g,roots[name],path)
        got = render(g,v)
        expect(got==result and all(s['lvalue'] for s in g.traces),(name,path,got))
        report['positive'].append(dict(receiver=name,path=path,result=got,steps=list(g.traces)))
    for name,path,level in [
        ('root',PATH+' heading',8), ('root',PATH.rsplit(' ',1)[0]+' rowRoot',7),
        ('window',MONITOR+' summary events',5), ('root',PATH+' rowRoot content pathsHead',10)]:
        try:
            query(g,roots[name],path)
        except Invalid as ex:
            expect(len(g.traces)+1==level,(name,path,level))
            report['negative'].append(dict(receiver=name,path=path,at=level,error=str(ex)))
        else:
            raise AssertionError('unexpected successful lookup '+path)
    col = query(g,roots['root'],PATH).ty
    report['interventions'] = controls(g,col)

    # Standard-library controls use the actual size_t type from std.ifc.
    f = g.units['std']
    size = single((r[5] for i,r in g.rows('std','decl.alias') if f.string(r[0])=='size_t'),'size_t')
    arg = Value(g.ty('std',size))
    report['standard'] = []
    for mod,cls,field in [(WINDOW,'MainWindow','indices_'),(WINDOW,'MainWindow','title_'),
                          ('voc.inference.service.rvc','RvcModelSpeakerInfo','speakers')]:
        t = g.field(mod,cls,field)
        entry = dict(field=cls+'::'+field,receiver=g.pretty(t),argument=g.pretty(arg.ty))
        try:
            v = g.subscript(t,arg)
            entry.update(result=render(g,v),declaration=g.events[-1][1])
        except Unsupported as exc:
            entry.update(unsupported=str(exc))
            _,_,refs = g.functions(t,'operator[]')
            entry['parameter_patterns'] = [g.pretty(g.ty(ref[0],g.row(param)[3]))
                for ref in refs for param in g.chart(ref[0],g.row(ref)[5])]
        report['standard'].append(entry)
    expect([item.get('result') for item in report['standard']]==
           ['int&','char&','voc::RvcSpeakerEntry&'],report['standard'])
    try:
        query(g,col,'never_in_this_snapshot_1547')
    except Unsupported as ex:
        report['unknown_literal'] = str(ex)
        expect('structural constant not present' in str(ex),str(ex))
    else:
        raise AssertionError('expected an unsupported new structural literal')
    report['bodies'] = []
    for ref,tokens in g.used.items():
        if ref[1]&31!=10 or g.row(ref)[5]&31 not in (15,16):
            continue
        row = g.row(ref)
        report['bodies'].append(dict(module=ref[0],name=g.name(ref),location=g.location(ref),
            template_row=ref[1]>>5,body_sentence_1_based=row[7],
            declaration=' '.join(g.words(ref,6)),body=' '.join(tokens)))
    report['benchmark'] = dict(full_11=bench(g,roots['root'],LONG),
                               last_component=bench(g,col,'rowRoot'))
    dest = Path(__file__).with_name('operator_evidence.json')
    dest.write_text(json.dumps(report,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
    print('IFC',report['ifcs'],'function bodies',len(report['bodies']),
          'positive',len(report['positive']),'static_assert',len(report['negative']))
    print(report['interventions'])
    print(report['standard'])
    print(report['benchmark'])


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_mutually_exclusive_group(required=True)
    sub.add_argument('--verify',action='store_true')
    sub.add_argument('--query',nargs='+',metavar='PATH',help='receiver followed by literal IDs')
    opts = parser.parse_args()
    g,roots = setup()
    if opts.verify:
        verify(g,roots)
    else:
        obj,*ids = opts.query
        if obj not in roots or not ids:
            parser.error('expected one of '+', '.join(roots)+' followed by ids')
        try:
            result = render(g,query(g,roots[obj],' '.join(ids)))
            print(json.dumps(dict(type=result,steps=g.traces),indent=2,ensure_ascii=False))
        except (Invalid,Unsupported) as ex:
            print(json.dumps(dict(status='static_assert' if isinstance(ex,Invalid) else 'unsupported',
                                  reason=str(ex),step=len(g.traces)+1),indent=2))
            raise SystemExit(1)


if __name__=='__main__':
    main()
