"""Targeted in-memory type cross-checks using the optional MSVC /Zs command."""
import json
from hashlib import sha256

from cpp_ast import Parser
from msvc_frontend import BUILD, run
from semantic_server import Project
from semantic_verify import expect, query


CODE = """import std;
namespace library {
struct Item { int data; };
struct Empty {int other;};
auto pick(Item x) { return x; }
Item operator+(Item a, Item b) {return a;}
template<class T> concept HasData = requires(T t){t.data;};
template<class T> auto get(T arg) {
 if constexpr (HasData<T>) { return arg; }
 else { return Item{}; }
}
}
auto item=library::Item{};
auto a=pick(item);
auto b=item+item;
auto c=library::get(library::Empty{});
auto d=static_cast<library::Item>(item);
auto e=(2+3.0)*2;
auto f=[](int x){ return x+1; }(4);
auto g=1==2;
auto h=!true;
auto i=1u;
auto j='a';
template<int N> auto numericChoice(){
    if constexpr(N>3) return 1;
    else return library::Item{};
}
auto small=numericChoice<2>();
auto large=numericChoice<5>();
template<class T> auto chooseKind(T x) {
    if constexpr (std::is_integral_v<T>) return x;
    else return library::Empty{};
}
auto ordinary=chooseKind(15);
auto other=chooseKind(2.5);
auto val=1.0f;
auto mixed=true?1:2.0;
auto size=sizeof(int);
auto letter=u'c';
auto big=0x1'0000'0000ULL;
auto cmp=1<=>2;
struct Indexed { library::Item operator+(int)const{return {};} };
auto overloaded=Indexed{}+1;
namespace {struct Internal{int key;};}
namespace {Internal create(){return {};}}
auto sameUnit=create();
"""
EXPECTED = {
    'item':'library::Item','a':'library::Item','b':'library::Item','c':'library::Item',
    'd':'library::Item','e':'double','f':'int','g':'bool','h':'bool','i':'unsigned int',
    'j':'char','small':'library::Item','large':'int','ordinary':'int','other':'library::Empty',
    'val':'float','mixed':'double','size':'unsigned long long','letter':'char16_t',
    'big':'unsigned long long','cmp':'std::strong_ordering','overloaded':'library::Item',
    'sameUnit':'Internal'
}


def compare(project):
    u = project.change('types.cpp',CODE,1)
    expect(not u.tree.diagnostics,u.tree.diagnostics)
    got = {s.name:project.bind.display(project.bind.symbol_type(s)) for s in u.declarations.values()
           if s.name in EXPECTED and s.kind=='variable' and s.scope.kind=='global'}
    expect(got==EXPECTED,got)
    hit, = query(project,u,'pick(item)',1)
    expect(hit['range']['start']['line']==CODE[:CODE.index('pick(Item')].count('\n'),'ADL navigation')
    checks = ''.join(f'static_assert(std::same_as<decltype({name}), {ty}>);\n' for name,ty in got.items())
    actual = run(dict(path=u.path,text=CODE+checks))
    expect(actual['exitCode']==0,actual['log'][:600])
    project.close(u.path)
    return got


def probe(source,word):
    a = source.rindex(word)
    selection = [len(source[:i].encode('utf-16-le'))//2 for i in (a,a+len(word))]
    result = run(dict(path='test.cpp',text=source,selection=selection))
    expect('type' in result,result.get('log','')[:500])
    return result['type']


def lessons(p):
    copies = BUILD.parent/'mkui_type_probe'
    empty,labels = copies/'lesson00.cpp',copies/'main.cpp'
    hashes = {file:sha256(file.read_bytes()).hexdigest() for file in (empty,labels)}
    source = empty.read_text(encoding='utf-8-sig')
    report = {}
    for i,variant in enumerate((source,source.replace(', 1280, 800',''),source.replace(
            'EmptyScreen','Renamed'),source.replace('screen.show();',
            'auto ptr=screen.get(); auto win=screen.getWindow(); screen.show();'))):
        u = p.change(str(empty),variant,i)
        target, = query(p,u,'screen.show',7)
        expect(target['full']=='Mk::WindowHandle::show' and target['line']==199,target)
        name = 'Renamed' if i==2 else 'EmptyScreen'
        expect('WindowHandle<'+name+'>' in query(p,u,'screen.show',1,'hover')['text'],'return type')
        if i==3:
            expect('// EmptyScreen*' in query(p,u,'ptr=',1,'hover')['text'],'dependent return')
            expect('// Mk::window*' in query(p,u,'win=',1,'hover')['text'],'pointer return')
    for i,invalid in enumerate(('app.create<Unknown>("name")','app.create<EmptyScreen>()',
                                'app.create<EmptyScreen>("x","y")','app.create<EmptyScreen,int>("x")',
                                'app.create<EmptyScreen>(1,2,3)','app.create<EmptyScreen>("x",1,2,3)')):
        begin = source.index('app.create')
        u = p.change(str(empty),source[:begin]+invalid+source[source.index(';',begin):],4+i)
        expect(not query(p,u,'screen.show',7),invalid)
    report['empty'] = probe(source,'screen')
    expect('EmptyScreen' in report['empty'],'class result')
    expect(probe(source,'screen.show()')=='void','void call')
    panel = labels.read_text(encoding='utf-8-sig').replace('win.setContinuousRendering(true);','panel["hint"_id];')
    report['panel'] = probe(panel,'panel["hint"_id]')
    expect('Label<' in report['panel'] and '&' in report['panel'],report['panel'])
    for file,digest in hashes.items():
        expect(sha256(file.read_bytes()).hexdigest()==digest,'snapshot changed')
    return report


def negative():
    source = 'int main(){ /* 中文😀 */ int x = missing; }'
    result = run(dict(path='bad.cpp',text=source))
    member = result['items'][0]
    offset = len(source.split('missing')[0].encode('utf-16-le'))//2
    expect(member['code']=='C2065' and member['character']==offset,member)
    code = ('import std;\ntemplate<std::integral T> T f(T x){return x;}\n'
            'int main(){ return f("not integral"); }')
    invalid = run(dict(path='error.cpp',text=code))
    expect(any(d['code']=='C2672' for d in invalid['items']),invalid['items'])
    return [member['code'],'C2672']


if __name__=='__main__':
    with Parser() as parser:
        p = Project(parser,'')
        report = dict(compared=compare(p),lessons=lessons(p),negative=negative())
    (BUILD/'vscode'/'frontend_results.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    print(len(report['compared']),'AST and MSVC types matched',report['lessons'],report['negative'])
