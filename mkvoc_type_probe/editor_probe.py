"""A targeted, in-memory editor simulation. No compiler, disk edits to source, or OBJ lookup."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re
import struct
from time import perf_counter_ns

from ifc_cpp import Invalid, Record, Unsupported
from ifc_overlay import OverlayEngine, Session, function_group

BASE = Path(__file__).resolve().parents[1]/'build/mkvoc_type_probe'
MOD = 'voc.gui.main_layout'
BUILDERS = 'mkui-builder'
NEW = 'latencyLive_7Q93'
RENAME = 'latencyLive_7Q94'
MARKER = 'label("totals"_id, "")'


def expect(good,msg):
    if not good:
        raise AssertionError(msg)


def start():
    g = OverlayEngine(BASE/'ifc')
    src = (BASE/'src/main_layout.ixx').read_bytes()
    f = g.units[MOD]
    expect(any(h[-1]==3 and struct.pack('<8I',*h[1:-1])==sha256(src).digest()
               for _,h in g.rows(MOD,'.msvc.trait.file-hash')),'source snapshot mismatch')
    source = src.decode('utf-8-sig')
    return Session(g,source,MOD,BUILDERS,'statusUI','layout','View','window'),source


def expression(ident):
    return 'window["status"_id]["'+ident+'"_id]'


def insert(source,factory,ident):
    expect(source.count(MARKER)==1,'insertion point')
    arg = '' if factory=='progressBar' else ', "Latency"'
    call = factory+'("'+ident+'"_id'+arg+')'
    return source.replace(MARKER,call+', '+MARKER)


def absence(source,ids):
    # Use a separate reader. The engine generating new constants has no preloaded literal pool.
    from ifc_cpp import Reader
    reader = Reader(BASE/'ifc')
    manifest = json.loads((BASE/'inputs.json').read_text(encoding='utf-8'))
    expect(len(reader.units)==85,'expected the complete IFC snapshot')
    products = decoded = 0
    report = {s:dict(text=[],wide=[],constant=[],source=s in source) for s in ids}
    for name,f in reader.units.items():
        expect(sha256(f.data).hexdigest()==manifest['files']['ifc/'+name+'.ifc']['sha256'],name)
        for s,result in report.items():
            if s.encode() in f.data:
                result['text'].append(name)
            if s.encode('utf-16-le') in f.data:
                result['wide'].append(name)
        for i,row in reader.rows(name,'expr.product-type-value'):
            products += 1
            if row[4]&63!=45:
                continue
            record = reader.expr(name,i<<6|42)
            expect(isinstance(record,Record),'array product not decoded')
            decoded += 1
            for s,result in report.items():
                if record.data==s.encode('utf-8')+b'\0':
                    result['constant'].append([name,i])
    return dict(ifcs=len(reader.units),products=products,array_products=decoded,matches=report)


def benchmark(fn,n=200):
    for i in range(5):
        fn(i)
    timings = []
    for i in range(n):
        start_ns = perf_counter_ns()
        fn(i)
        timings.append((perf_counter_ns()-start_ns)/1e6)
    timings.sort()
    return dict(n=n,p50_ms=round(timings[(n-1)//2],3),p95_ms=round(timings[(95*n-1)//100],3))


def verify():
    s,src = start()
    g = s.g
    report = dict(source_sha256=sha256((BASE/'src/main_layout.ixx').read_bytes()).hexdigest())
    report['search'] = absence(src,[NEW,RENAME,'totals'])
    matches = report['search']['matches']
    for identifier in (NEW,RENAME):
        expect(not any(matches[identifier].values()),matches[identifier])
    expect(matches['totals']['constant'] and matches['totals']['source'],'positive control for search')

    # Independently reproduce the types of compiled calls, including multibyte source columns.
    controls = Counter()
    for fn in ('toolbarUI','statusUI'):
        for part in function_group(s.original,fn).args:
            if part[0] in ('button','label','progressBar'):
                expect(g.free_call(BUILDERS,part)==s.typed(part[0]),('factory replay',part))
                controls[part[0]] += 1
    report['factory_checks'] = dict(controls)
    baseline = s.project(src)
    expect(baseline==s.view and s.replayed==s.baseline,'unchanged return graph')
    report['baseline_equal'] = ['statusUI()', 'layout()', 'main_ui::View']
    report['queries'] = []
    def check_query(tag,view,ident,expected):
        item = dict(case=tag,expression=expression(ident))
        try:
            result = s.query(view,item['expression'])
        except Invalid as ex:
            expect(expected is None and len(g.traces)==1 and 'static_assert' in str(ex),(tag,str(ex)))
            item.update(rejected=str(ex),step=2)
        else:
            expect(result==expected,(tag,result,expected))
            item.update(result=result,steps=list(g.traces))
        report['queries'].append(item)

    check_query('unchanged IFC + constructed fresh argument',baseline,NEW,None)
    label = insert(src,'label',NEW)
    button = insert(src,'button',NEW)
    renamed = insert(src,'label',RENAME)
    report['buffer_examples'] = [next(line.strip() for line in x.splitlines() if MARKER in line)
                                 for x in (src,label,button,renamed)]
    v1 = s.project(label)
    expect(v1!=baseline and all(s.replayed[n]!=s.baseline[n] for n in s.replayed),'missed propagation')
    expect(len(function_group(s.original,'statusUI').args)==5,'old count')
    new_label_type = 'Mk::wg2::Label<"'+NEW+'",void>&'
    new_button_type = 'Mk::wg2::Button<"'+NEW+'",std::function<void()>,void>&'
    check_query('insert label',v1,NEW,new_label_type)
    check_query('shifted existing sibling',v1,'totals','Mk::wg2::Label<"totals",void>&')
    v2 = s.project(button)
    expect(v2!=v1,'same id, changed factory')
    check_query('replace label with button',v2,NEW,new_button_type)
    v3 = s.project(renamed)
    check_query('rename, old id',v3,NEW,None)
    check_query('rename, new id',v3,RENAME,new_label_type.replace(NEW,RENAME))
    duplicate = s.project(insert(label,'button',NEW))
    check_query('duplicate id, checked by subscript',duplicate,NEW,None)
    undo = s.project(src)
    expect(undo==s.view and s.replayed==s.baseline,'undo changed the baseline')
    check_query('undo',undo,NEW,None)
    check_query('restored existing sibling',undo,'fps','Mk::wg2::Label<"fps",void>&')
    # A different edit must not silently reuse an unrelated old factory result.
    try:
        s.project(label.replace('label("brand"_id','label("editedBrand"_id'))
    except Unsupported as e:
        report['other_edit_rejected'] = str(e)
    else:
        raise AssertionError('out-of-scope edit')

    report['projected_tokens'] = [dict(module=ref[0],location=g.location(ref),tokens=w)
                                  for ref,w in g.projected.items()]
    report['literal_operator'] = ' '.join(g.words(g.literal_operator(BUILDERS,'_id')))
    report['deferred'] = sorted(g.deferred)
    text = expression(NEW)
    buffers = (label,button)
    expected = (new_label_type,new_button_type)
    def edit(i):
        res = s.query(s.project(buffers[i%2]),text)
        expect(res==expected[i%2],('stale completion',res))
    def lookup(i):
        res = s.query((v1,v2)[i%2],text)
        expect(res==expected[i%2],('stale lookup',res))
    report['times'] = dict(reparse_project_query=benchmark(edit),query=benchmark(lookup))
    dest = Path(__file__).with_name('editor_evidence.json')
    dest.write_text(json.dumps(report,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
    for item in report['queries']:
        print(item['case'],item.get('result',item.get('rejected')))
    print(report['factory_checks'],report['times'])


def main():
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--verify',action='store_true')
    group.add_argument('--insert',choices=('label','button','progressBar'))
    parser.add_argument('--id',default=NEW)
    args = parser.parse_args()
    if args.verify:
        return verify()
    if not re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]{0,79}',args.id):
        parser.error('use an ASCII identifier of at most 80 characters')
    s,source = start()
    exp = expression(args.id)
    view = s.project(insert(source,args.insert,args.id))
    try:
        result = s.query(view,exp)
    except (Invalid,Unsupported) as exc:
        parser.error(str(exc))
    print(json.dumps(dict(expression=exp,type=result,deferred=sorted(s.g.deferred)),ensure_ascii=False,indent=2))


if __name__=='__main__':
    main()
