"""Exercise the live editor API on copies. No build commands or course binaries."""
from pathlib import Path
import sys,json,shutil,tempfile,os
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from cpp_ast import Parser
from semantic_server import Project
from cpp_environment import SNAPSHOT,VOC
from learn_f12 import PROJECT

checks=[]
def doc(p,s=None,v=1):
    return dict(path=str(p),text=p.read_text(encoding='utf-8-sig') if s is None else s,version=v)
def query(t,p,word,op='definition',**kw):
    s=t.index.units[str(p).casefold()].tree.text
    off=s.index(word)+max(0,len(word)-2)
    return t.request(dict(op=op,path=str(p),version=t.versions[str(p).casefold()],
                          line=s.count('\n',0,off),character=off-s.rfind('\n',0,off)-1,**kw))
def check(t,p,word,dest=None,l=1,**kw):
    hits=query(t,p,word,**kw) or []
    got=[(Path(h['path']),h['range']['start']['line']+1) for h in hits]
    expected=[] if dest is None else [(dest,l)]
    if got!=expected:raise AssertionError((p,word,got,expected))
    checks.append([p.name,word,dest.name if dest else None,l])

def lessons(parser,root):
    files={}
    for n in (46,47,63):
        folder=next((PROJECT/'samples').glob('lesson%d_*'%n))
        dst=root/folder.name
        shutil.copytree(folder,dst)
        files[n]=dst/'src'
    t=Project(parser,'')
    for d in files.values():t.change(**doc(d/'main.cpp'))
    src=files[63]
    p=llvm/'main.cpp'
    for i in range(2):
        for name,f in [('desk.history','windows/history.cppm'),('desk.studio','windows/studio.cppm'),
                       ('desk.messages','domain/messages.cppm')]:
            check(t,p,name,llvm/f)
        check(t,p,'History',llvm/'windows/history.cppm',7)
        check(t,p,'Studio',llvm/'windows/studio.cppm',7)
        for n,l in ((46,20),(47,33)):
            d=files[n]
            check(t,d/'main.cpp','WorkbenchWindow',d/'workbench.cppm',l)
        if not i:
            for f in ('windows/history.cppm','ui/history.cppm','domain/messages.cppm','windows/studio.cppm'):
                t.change(**doc(llvm/f))
    ui=llvm/'ui/root.cppm'
    t.change(**doc(ui))
    check(t,ui,':history',llvm/'ui/history.cppm')
    print('lesson isolation',len(checks),flush=True)

def state(parser,root):
    src=root/'src'
    src.mkdir(parents=True)
    p=llvm/'main.cpp'
    p.write_text('import ui.window;\nWindow w;\n',encoding='utf8')
    (root/'CMakeLists.txt').write_text('add_executable(app llvm/main.cpp llvm/a/b/view.cppm)')
    f=llvm/'a/b/view.cppm'
    t=Project(parser,'')
    t.change(**doc(p))
    check(t,p,'ui.window')
    f.parent.mkdir(parents=True)
    s='export module ui.window;\nexport struct Window {};\n'
    f.write_text(s)
    check(t,p,'ui.window',f)
    check(t,p,'Window',f,2)
    t.change(**doc(f,'\n'+s))
    check(t,p,'Window',f,3)
    t.change(**doc(f,s.replace('ui.window','ui.edit'),2))
    check(t,p,'ui.window')
    t.close(str(f))
    check(t,p,'ui.window',f)
    saved=f.with_name('renamed.cppm')
    f.rename(saved)
    check(t,p,'ui.window',saved)
    saved.write_text(s.replace('ui.window','ui.editor'))
    check(t,p,'ui.window')
    saved.write_text(s)
    check(t,p,'Window',saved,2)
    t=Project(parser,'')
    t.change(**doc(p))
    check(t,p,'Window',saved,2)
    saved.unlink()
    check(t,p,'ui.window')
    print('live edits',len(checks),flush=True)

def put(p,text):
    p.parent.mkdir(parents=True,exist_ok=True)
    p.write_text(text,encoding='utf8')
    return p

def builds(parser,root):
    from cpp_workspace_cache import store
    # Two targets intentionally use the same source and module name.
    p=put(root/'llvm/main.cpp','import lib;\nData d;\n')
    put(root/'CMakeLists.txt','project(check)')
    x=put(root/'one/component.cppm','export module lib;\nexport struct Data {};\n')
    y=put(root/'two/component.cppm','export module lib;\n\nexport struct Data {};\n')
    z=put(root/'two/stale.cppm','export module lib;\nexport struct Bogus {};\n')
    replies={}
    maps=[]
    for cfg in ('Debug','Release'):
        b=root/'out/build'/cfg
        reply=b/'.cmake/api/v1/reply'
        put(b/'CMakeCache.txt','CMAKE_HOME_DIRECTORY:INTERNAL='+str(root)+'\nCMAKE_BUILD_TYPE:STRING='+cfg)
        targets=[]
        db=[]
        for name,provider in [('left',x),('right',y)]:
            folder=b/'CMakeFiles'/(name+'.dir')
            mf=put(folder/'main.obj.modmap','-reference "lib='+str(folder/'lib.ifc')+'"')
            maps.append(mf)
            put(folder/'main.obj.ddi',json.dumps(dict(rules=[dict(requires=[{'logical-name':'lib'}])])))
            targets.append(dict(id=name,name=name,jsonFile=name+'.json'))
            put(reply/(name+'.json'),json.dumps(dict(paths=dict(source='.'),sources=[dict(path=str(f)) for f in (p,provider)])))
            for f in [p,provider]:
                db.append(dict(directory=str(b),file=str(f),arguments=['cl.exe','/D'+cfg,'@'+str(mf)],output=str(folder/(f.name+'.obj'))))
        put(b/'compile_commands.json',json.dumps(db))
        put(reply/'model.json',json.dumps(dict(paths=dict(source=str(root),build=str(b)),
                 configurations=[dict(name=cfg,targets=targets)])))
        replies[cfg]=put(reply/'index-01.json',json.dumps(dict(objects=[dict(kind='codemodel',version=dict(major=2),jsonFile='model.json')])))
    t=Project(parser,'')
    t.change(**doc(p))
    check(t,p,'lib')
    def select(cfg,target,expected,l):
        t.local_modules.select(('',cfg,target))
        check(t,p,'Data',expected,l)
        catalog=next(iter(t.local_modules.directories.values()))
        assert catalog.target.key[2:]==(cfg,target)
        assert catalog.target.dependencies[p]==('lib',)
        assert '/D'+cfg in t.index.units[str(p).casefold()].compile_profile.flags
    select('Debug','left',x,2)
    select('Debug','right',y,3)
    select('Release','right',y,3)
    mf=maps[-1]
    raw=mf.read_text()
    for s in ('',raw):
        put(mf,s)
        check(t,p,'lib',y)
    put(mf.parent/'lib.ifc','partially written')
    check(t,p,'Data',y,3)
    data=replies['Release'].read_text()
    put(replies['Release'],'{')
    check(t,p,'lib',y,invalidate=True)
    put(replies['Release'],data)
    check(t,p,'lib',y,invalidate=True)
    check(t,p,'Data',y,3)
    print('target selection, configuration, build in flight',len(checks),flush=True)

def headers(parser,root):
    from cpp_workspace_cache import store
    p=put(root/'a.cpp','#include <lib/item.h>\n#include "item.h"\nimport std;\nint f() { ext::Data x; return x.value(); }\n')
    local=put(root/'item.h','#pragma once\n')
    h=put(root/'sdk/lib/item.h','#include "data.h"\n')
    data=put(h.with_name('data.h'),'namespace ext { struct Data { int value(); }; }\n')
    put(root/'compile_commands.json',json.dumps([dict(file=str(p),directory=str(root),
          arguments=['cl.exe','/std:c++23','/external:I'+str(root/'sdk')])]))
    t=Project(parser,'')
    t.change(**doc(p))
    check(t,p,'lib/item.h',h)
    check(t,p,'"item.h"',local)
    check(t,p,'Data',data)
    assert store().execute('select count(*) from bindings where path=?',(str(p),)).fetchone()[0]==1
    check(t,p,'value',data)
    t.change(**doc(data,'\n'+data.read_text()))
    check(t,p,'value',data,2)
    t.close(str(data))
    check(t,p,'value',data)
    print('header names, mixed imports and overlay',len(checks),flush=True)

def real(parser,root):
    from cpp_workspace_cache import store
    d=next((PROJECT/'samples').glob('lesson63_*'))/'src'
    p=d/'main.cpp'
    t=Project(parser,'')
    t.change(**doc(p))
    check(t,p,'desk.history',d/'windows/history.cppm')
    check(t,p,'History',d/'windows/history.cppm',7)
    c=next(iter(t.local_modules.directories.values()))
    assert c.target.authoritative and len(c.files)==18 and len(c.names)>=15
    assert c.links[c.target.artifacts[p]['desk.history']]==d/'windows/history.cppm'
    assert c.target.providers['desk.ui:history']==d/'ui/history.cppm'
    assert not c.target.incomplete
    assert store().execute('select version from generations where context=?',(repr(c.target.key),)).fetchone()
    path=d/'windows/studio.cppm'
    t.change(**doc(path))
    check(t,path,'status',d/'windows/jobs.cpp',10)
    t.change(**doc(d/'windows/jobs.cpp'))
    check(t,d/'windows/jobs.cpp','status',path,31)
    print('real CMake, IFC and declaration pairs',len(checks),flush=True)

def cyclic(parser,root):
    # Invalid cycles during editing must not hang the provider or hide a leaf.
    p=put(root/'llvm/main.cpp','import a;\n')
    a=put(root/'llvm/core/a.cppm','export module a;\nimport b;\nimport common;\n')
    b=put(root/'llvm/core/b.cppm','export module b;\nimport a;\nimport common;\n')
    leaf=put(root/'llvm/shared/common.ixx','export module common;\n')
    t=Project(parser,'')
    t.change(**doc(p))
    check(t,p,'import a;',a)
    t.change(**doc(a))
    check(t,a,'import b;',b)
    check(t,a,'import common;',leaf)
    t.change(**doc(b))
    check(t,b,'import a;',a)
    check(t,b,'import common;',leaf)
    assert len(next(iter(t.local_modules.directories.values())).order)==4
    print('cycles and shared dependencies',len(checks),flush=True)

def generic_lambda(parser,root):
    from types import SimpleNamespace
    from cpp_dependent_links import dependent_candidates
    from cpp_symbols import Unit
    p=put(root/'source.cpp','auto less = [](const auto& x, auto const& y){ return x.start < y.start; };')
    src=p.read_text()
    u=Unit(parser.parse(src,p),p)
    project=SimpleNamespace(saved=SimpleNamespace(table=lambda *args:{(0,5,'less'):[]}))
    params=list(u.tree.root.walk('ParameterDeclaration'))
    assert len(params)==2 and all(len(n.by_role('typeSpecifierList'))>1 for n in params)
    for i in (src.index('start'),src.rindex('start')):
        assert dependent_candidates(project,u,i,'start')==[]
        checks.append([p.name,'uninstantiated member',None,1])

def moved_module(parser,root):
    from unittest.mock import patch
    p=put(root/'consumer.cpp','import geometry;\nVector v;\n')
    x=put(root/'old/geometry.ixx','export module geometry;\nexport struct Vector {};\n')
    y=root/'new/api.ixx'
    def inventory():
        return (p, *sorted(root.rglob('*.ixx')))
    with patch('semantic_server.project_sources',inventory),patch('semantic_server.project_targets',dict):
        t=Project(parser,'original')
        assert not t.base
        t.change(**doc(p))
        check(t,p,'geometry',x)
        check(t,p,'Vector',x,2)
        y.parent.mkdir()
        x.rename(y)
        t.inventory_check=0
        check(t,p,'geometry',y)
        check(t,p,'Vector',y,2)
        put(y,'export module math;\nexport struct Other {};\n')
        check(t,p,'geometry',invalidate=True)
        put(y,'export module geometry;\n\nexport struct Vector {};\n')
        check(t,p,'Vector',y,3,invalidate=True)

def transition(parser,root):
    from cpp_workspace_cache import store
    src=next((PROJECT/'samples').glob('lesson63_*'))/'src'
    real_project=Project(parser,'')
    real_project.change(**doc(llvm/'main.cpp'))
    target=next(iter(real_project.local_modules.directories.values())).target
    ifc=target.artifacts[llvm/'main.cpp']['desk.history']
    put(root/'CMakeLists.txt','project(example)')
    main=put(root/'llvm/test.cpp','import desk.history;\n')
    ext=root/'build/consumer.ifc'
    t=Project(parser,'')
    t.change(**doc(main))
    check(t,main,'desk.history')
    folder=root/'build'
    put(folder/'compile_commands.json',json.dumps([dict(file=str(main),directory=str(folder),
        arguments=['cl.exe','/reference','desk.history='+str(ext)])]))
    t.local_modules.next_discovery=0
    check(t,main,'desk.history')
    shutil.copy2(ifc,ext)
    check(t,main,'desk.history',llvm/'windows/history.cppm')
    catalog=next(iter(t.local_modules.directories.values()))
    key=repr(catalog.target.key)
    def generation():
        return store().execute('select version from generations where context=?',(key,)).fetchone()[0]
    version=generation()
    ext.write_bytes(b'partial IFC')
    check(t,main,'desk.history')
    assert generation()==version
    tmp=folder/'next.ifc'
    shutil.copy2(ifc,tmp)
    os.replace(tmp,ext)
    check(t,main,'desk.history',llvm/'windows/history.cppm')
    assert generation()>version
    ext.unlink()
    check(t,main,'desk.history')
    print('build discovery and atomic IFC replacement',len(checks),flush=True)

def specifiers(parser,root):
    p=root/'attributes.cpp'
    code=('#define MODE 1\n#if MODE == 1\nextern "C" __declspec(dllexport) int live(){ return 0; }\n'
          '#elif MODE == 2\nextern "C" __declspec(dllexport) int inactive();\n#endif\n')
    unit=parser.parse(code,p)
    assert not unit.diagnostics,unit.diagnostics
    assert len(list(unit.root.walk('DeclspecSpecifier')))==1
    assert unit.adaptations['inactive_msvc_specifier']==1
    checks.append([p.name,'enabled and inactive __declspec',None,3])
    broken=parser.parse('#if 1\n__declspec(dllexport)\n#endif\n',p)
    assert any(d['message']=='unattached MSVC specifier' for d in broken.diagnostics),broken.diagnostics
    checks.append([p.name,'malformed active __declspec',None,2])

def relative_header(parser,root):
    # Exercise a corrected editor buffer without touching the user's checkout.
    import re
    p=VOC/'code/backend/models/torch/rvc/common/test/test_rank_sync.cpp'
    dest=VOC/'code/backend/inference/backends/torch/training/parallel.h'
    if not p.is_file() or not dest.is_file():raise AssertionError((p,dest))
    disk=p.read_text(encoding='utf-8-sig')
    m=re.search(r'#include "([^"]+/parallel\.h)"',disk)
    assert m,disk[:240]
    corrected=Path(os.path.relpath(dest,p.parent)).as_posix()
    t=Project(parser,'original')
    if m[1]!=corrected:
        assert not (p.parent/m[1]).is_file()
        t.change(**doc(p))
        check(t,p,m[1])
    src=disk[:m.start(1)]+corrected+disk[m.end(1):]
    u=t.change(**doc(p,src,2))
    check(t,p,corrected,dest)
    assert not u.tree.diagnostics,u.tree.diagnostics

def torch(parser,root):
    from cpp_environment import environment
    p=VOC/'code/backend/inference/backends/torch/script.cpp'
    t=Project(parser,'original')
    t.change(**doc(p))
    def find(label):
        return next((d/label).resolve() for d in environment(p).includes if (d/label).is_file())
    check(t,p,'<torch/script.h>',find('torch/script.h'))
    check(t,p,'"script.h"',p.with_suffix('.h'))
    check(t,p,'Module',find('torch/csrc/jit/api/module.h'),88)
    check(t,p,'eval',find('torch/csrc/jit/api/module.h'),188)
    for marker,expected in [('load(*native_path',95),('load(input',79)]:
        text=p.read_text(encoding='utf-8-sig')
        i=text.index(marker)
        hits=t.request(dict(op='definition',path=str(p),version=1,
            line=text.count('\n',0,i),character=i-text.rfind('\n',0,i)))
        actual=[(Path(h['path']),h['range']['start']['line']+1) for h in hits]
        assert actual==[(find('torch/csrc/jit/serialization/import.h'),expected)],actual
        checks.append([p.name,marker,'import.h',expected])
    print('real third-party headers and overloads',len(checks),flush=True)

def main():
    folder=SNAPSHOT/'workspace-verify'
    folder.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder) as dst, Parser() as parser:
        for func in (lessons,state,builds,headers,real,cyclic,generic_lambda,specifiers,torch,relative_header,moved_module,transition):
            func(parser,Path(dst)/func.__name__)
    (folder/'report.json').write_text(json.dumps(checks,indent=2),encoding='utf8')
    print(len(checks),'passed')
if __name__=='__main__':main()
