"""Targeted local symbol and revision checks, without a compiler or application run."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
from zipfile import ZipFile

from ast_demo import BASE
from cpp_ast import Parser
from cpp_symbols import position
from cross_probe import PROVIDER, RECEIVERS, ORIGINAL, VARIANTS
from semantic_server import Project, key


def expect(value,label):
    if not value:
        raise AssertionError(label)


def query(p,u,token,offset=0,op='definition'):
    where = position(u.tree,u.tree.text.rindex(token)+offset)
    return p.request(dict(op=op,path=u.path,version=p.versions[key(u.path)],**where))


def local_checks(parser):
    p = Project(parser,'')
    cases = [
        ('shadow','int x; int f(int x) { { int x=2; ++x; } return x; }','++x',2,[28]),
        ('scope_exit','int x; int f(int x) { { int x=2; ++x; } return x; }','return x',7,[17]),
        ('later_local','int x; int f(){return x;int x;}','return x',7,[4]),
        ('template','template<class T> T f(T value){return value;}','T value',0,[15]),
        ('alias','namespace N { int x; } namespace Q=N; int f(){return Q::x;}','Q::x',3,[18]),
        ('class_scope','struct A{void f(){x=0;} int x;};','x=0',0,[28]),
        ('typed_member','struct Foo { int n; void run(); }; int f(Foo a){return a.n;}','a.n',2,[17]),
        ('declaration','struct A{}; void f(){A(x); x;}','x;',0,[23]),
        ('call','void f(int x,auto visit){visit(x);++x;}','++x',2,[11]),
        ('overloads','int f(int); int f(double); int g(){return f(1);}','f(1)',0,[4]),
        ('prototype','int f(int z); int g(){return z;}','z;',0,[]),
        ('using','namespace N{int a;} using N::a; int f(){return a;}','return a',7,[16]),
        ('directive','namespace N{int a;} using namespace N; int f(){return a;}','return a',7,[16]),
        ('utf16','int f(){int 音量=42; auto emoji="😀";return 音量;}','return 音',7,[12]),
    ]
    results = {}
    for i,(label,source,token,offset,want) in enumerate(cases):
        u = p.change('scratch.cpp',source,i)
        got = [v['range']['start']['character'] for v in query(p,u,token,offset)]
        expect(got==want,(label,got))
        results[label] = got
    u = p.change('scratch.cpp','struct Foo { int n; void run(); }; int f(Foo a){return a.;}',20)
    items = sorted(x['label'] for x in query(p,u,'a.;',2,'complete'))
    expect(items==['n','run'],items)
    results['member_completion'] = items
    p.change('base.ixx','export module Base;\nexport int shown;\nint hidden;',21)
    p.change('middle.ixx','export module Middle;\nexport import Base;',22)
    u = p.change('scratch.cpp','import Middle;\nint f(){return shown+hidden;}',23)
    expect(len(query(p,u,'shown'))==1 and not query(p,u,'hidden'),'module visibility')
    p.change('middle.ixx','export module Middle;\nimport Base;',24)
    expect(not query(p,u,'shown'),'old re-export')
    results['reexport_and_withdraw'] = True
    try:
        p.request(dict(op='hover',path=u.path,version=22,line=0,character=0))
    except ValueError as exc:
        expect(str(exc)=='stale document',exc)
    else:
        raise AssertionError('accepted stale revision')
    results['stale_revision_blocked'] = True
    return results


def ordinary_factory_checks(parser):
    # A non-module translation unit must not depend on the mkvoc source index.
    p = Project(parser,'')
    src = '''import std;
import mkui;
namespace Demo {
using namespace Mk::ui;
auto leaf() { return label("name"_id,"text"); }
auto tree() { return column("top"_id).margin(0).children(label("new"_id,"value")); }
using Output = decltype(tree())::View;
}'''
    cases = [
        ('renamed',src.replace('tree()','otherFactory()'),168),
        ('different_return',src.replace('decltype(tree())','decltype(leaf())'),107),
        ('hidden',src.replace('using namespace Mk::ui;',''),None),
        ('removed_import',src.replace('import mkui;',''),None),
        ('bad_argument',src.replace('margin(0)','margin("x")'),None),
        ('qualified',src.replace('column("top"','Mk::ui::column("top"'),168),
        ('missing_factory',src.replace('decltype(tree())','decltype(missing())'),None),
        ('restored',src,168)]
    result = {}
    for rev,(name,source,wanted) in enumerate(cases):
        u = p.change('factory.cpp',source,rev)
        hits = query(p,u,'::View',2)
        lines = [x['line']+1 for x in hits]
        expect(lines==([wanted] if wanted else []),(name,lines))
        result[name] = lines
    for name,using,call,want in [
        ('namespace','using namespace Mk::ui;','label',128),
        ('selective','using Mk::ui::label;','label',128),
        ('using_other','using Mk::ui::button;','label',None),
        ('qualified_call','','Mk::ui::label',128),
        ('global_call','','::Mk::ui::label',128),
        ('explicit_template','using namespace Mk::ui;','label<void>',128),
        ('alias_call','namespace ui=Mk::ui;','ui::label',128),
        ('unqualified','','label',None),
        ('other_template','using namespace Mk::ui;','button',134),
    ]:
        text = 'import mkui;\nnamespace Demo { '+using+' auto f() { return '+call+'("k"_id,""); } }'
        u = p.change('factory.cpp',text,rev+1)
        rev += 1
        hits = query(p,u,call+'(',call.rfind('::')+3)
        lines = [x['line']+1 for x in hits]
        expect(lines==([want] if want else []),(name,hits))
        result[name] = lines
    shadow = 'import mkui;\nusing namespace Mk::ui;\nint f(auto label) { return label(); }'
    u = p.change('factory.cpp',shadow,rev+1)
    hits = query(p,u,'label()',1)
    expect(len(hits)==1 and hits[0]['path']==u.path and
           hits[0]['range']['start']==position(u.tree,shadow.index('label')),'shadowed import')
    result['shadowed_import'] = True
    return result


def snapshot_checks(parser):
    p = Project(parser)
    evidence = json.loads(Path(__file__).with_name('ast_evidence.json').read_text(encoding='utf-8'))
    for row in evidence['sources']:
        digest = sha256((BASE/row['path']).read_bytes()).hexdigest()
        expect(digest==row['sha256'],('snapshot changed',row['path']))
    units = list(p.index.units.values())
    rows = []
    for u in units:
        for n in u.ambiguous:
            kind = p.ambiguity(u,n)
            p.versions[key(u.path)] = 1
            loc = position(u.tree,n.start+n.text.split('(')[0].rfind('::')+2)
            hits = p.request(dict(op='definition',path=u.path,version=1,**loc))
            expect(hits,(u.path,n.text))
            rows.append(dict(file=Path(u.path).name,line=n.line,interpretation=kind,
                             callee=n.text.split('(')[0],definitions=hits))
    counts = Counter(r['interpretation'] for r in rows)
    baseline = Counter(r['interpretation'] for r in rows if r['file']!='main.cpp')
    expect(baseline=={'call':24,'ifc candidate':4},baseline)
    if any(r['file']=='main.cpp' for r in rows):
        expect(counts=={'call':25,'ifc candidate':4,'header candidate':4},counts)
    by_module = {u.module:u for u in units if u.module}
    template = by_module[PROVIDER]
    changes = {}
    for i,name in enumerate(('original','row','scroll','original')):
        p.change(template.path,template.tree.text.replace(ORIGINAL,VARIANTS[name]),i)
        for module in RECEIVERS:
            u = by_module[module]
            sym, = [s for s in u.declarations.values() if s.kind=='field' and s.name=='root']
            content = p.bind.g.pretty(p.bind.symbol_type(sym))
            digest = sha256(content.encode()).hexdigest()
            changes.setdefault(module,[]).append(digest)
    for module,values in changes.items():
        expect(len(set(values))==3 and values[0]==values[-1],module)
    return dict(files=len(units),hashes_unchanged=True,ambiguities=rows,counts=counts,
                cross_module_root_hashes=changes)


def main():
    with Parser() as parser:
        local = local_checks(parser)
        ordinary = ordinary_factory_checks(parser)
        snapshots = snapshot_checks(parser)
    report = dict(local=local,ordinary_factories=ordinary,snapshot=snapshots)
    folder = BASE/'vscode'
    version = json.loads((Path(__file__).parent/'vscode/package.json').read_text(encoding='utf-8'))['version']
    package = folder/f'kwon-cpp-ifc-{version}.vsix'
    if package.exists():
        with ZipFile(package) as archive:
            for file in ('extension.js','frontend.js','package.json'):
                expect(archive.read('extension/'+file)==
                       (Path(__file__).parent/'vscode'/file).read_bytes(),'package '+file)
        report['vsix_sha256'] = sha256(package.read_bytes()).hexdigest()
    (folder/'semantic_results.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),
                                                encoding='utf-8')
    print(len(local),'local checks,',len(ordinary),'factory edits,',snapshots['counts'],
          'two dependent modules restored')


if __name__=='__main__':
    main()
