"""Small isolated, syntax-only project for graph, cache and editor regressions."""
from collections import Counter
import json
from pathlib import Path
from threading import Barrier,Lock
from time import monotonic,sleep
from unittest.mock import patch

from cpp_ast import Parser
import cpp_clang_index
from cpp_clang_build import SNAPSHOT,build,stamp,storage
import cpp_dependencies as deps
from cpp_symbols import position
from semantic_server import Project


ROOT = SNAPSHOT/'parallel-index-test'
DB = ROOT/'compile_commands.json'
FILES = {
    'entry.cpp':'#include "left.hpp"\n#include "right.hpp"\nint main(){return shared_fn();}\n',
    'consumer.cpp':'#include "common.hpp"\nint other(){return shared_fn();}\n',
    'separate.cpp':'int independent(){return 0;}\nint call(){return independent();}\n',
    'left.hpp':'#pragma once\n#include "common.hpp"\n#include "right.hpp"\n',
    'right.hpp':'#pragma once\n#include "left.hpp"\n#include "common.hpp"\n',
    'common.hpp':'#pragma once\ninline int shared_fn(){return 7;}\n',
    'app.cpp':'import sample;\nint use(){return answer();}\n',
    'lib/sample.cppm':'export module sample;\nexport import :detail;\nimport helper;\nexport int go();\n',
    'lib/detail.ixx':'export module sample:detail;\nexport int answer(){return 42;}\n',
    'lib/helper.cppm':'export module helper;\nexport int hidden();\n',
    'implementation/service.cpp':'module sample;\nint go(){return answer();}\n',
    'cycle1.cppm':'export module loop.one;\nexport import loop.two;\n',
    'cycle2.cppm':'export module loop.two;\nexport import loop.one;\n',
    'with_header.cpp':'#include "defs.hpp"\nimport sample;\nint read_it(){return header_fn();}\n',
    'defs.hpp':'#pragma once\ninline int header_fn(){return 0;}\n',
}


def fixture():
    commands = []
    for name in FILES:
        f = ROOT/name
        if f.suffix in deps.CPP|deps.MODULES:
            commands.append(dict(directory=str(ROOT),file=name,arguments=['clang++','-std=c++23',name]))
    for name,source in {**FILES,DB.name:json.dumps(commands)}.items():
        path = ROOT/name
        path.parent.mkdir(parents=True,exist_ok=True)
        if not path.exists():
            path.write_text(source,encoding='utf8')
        assert path.read_text(encoding='utf8')==source,path


def check_scan():
    reads = Counter()
    original = deps.read_file
    barrier = Barrier(2,timeout=5)
    lock = Lock()
    def read(path):
        with lock:
            reads[path] += 1
        if path.name in ('left.hpp','right.hpp'):
            barrier.wait()
        return original(path)
    with patch.object(deps,'read_file',read):
        graph = deps.scan(DB,ROOT,4,'entry.cpp')
    assert max(reads.values())==1 and len(reads)==len(FILES),reads
    serial = deps.scan(DB,ROOT,1,'entry.cpp')
    for field in ('nodes','roots','levels','cycles','entries','contexts'):
        assert serial[field]==graph[field],field
    rows = graph['nodes']
    names = [Path(n['file']).name for n in rows]
    assert [names[i] for i in graph['entries']]==['entry.cpp']
    assert {frozenset(names[i] for i in group) for group in graph['cycles']}=={
        frozenset(['left.hpp','right.hpp']),frozenset(['cycle1.cppm','cycle2.cppm'])}
    rank = {i:(level,tuple(group)) for level,groups in enumerate(graph['levels'])
            for group in groups for i in group}
    assert len(rank)==len(rows)
    for i,row in enumerate(rows):
        for j,kind in row['edges']:
            assert rank[i]==rank[j] or rank[i][0]>rank[j][0]
    assert [names[i] for i,k in rows[names.index('sample.cppm')]['edges'] if k=='export']==['detail.ixx']
    assert deps.layers([[0],[],[0,1]])==[[[0],[1]],[[2]]]
    assert len(deps.layers([[]]+[[i] for i in range(6000)]))==6001
    facts = deps.directives('// import a;\n#if 0\nimport b;\n#endif\nR"x(import c;)x"\nimport std;\n')
    assert facts.imports==(('std',False),),facts
    print('OK concurrent branches, one read per file, stable SCC order, deep chain, partition edges')


def check_cache():
    build(DB,4,'entry.cpp')
    current = stamp(storage(DB)/'manifest.json')
    cached = build(DB,1,'entry.cpp')
    assert stamp(storage(DB)/'manifest.json')==current
    assert not cached['generated'] and not cached['graph']['filesRead'],cached['generated']
    for name,expected in [
        ('common.hpp',{'entry.cpp','consumer.cpp'}),
        ('lib/detail.ixx',{'detail.ixx','sample.cppm','app.cpp','service.cpp','with_header.cpp'})]:
        path = ROOT/name
        try:
            path.write_text('\n'+FILES[name],encoding='utf8')
            changed = build(DB,4,'entry.cpp')
            assert changed['graph']['filesRead']==1
            actual = {Path(f).name for f in changed['generated']}
            assert actual==expected,actual
        finally:
            path.write_text(FILES[name],encoding='utf8')
            build(DB,4,'entry.cpp')
    print('OK cache invalidation follows header, partition and implicit primary dependencies')


def check_profiles():
    # The same header includes <item.hpp> in two different search contexts.
    # A duplicated module interface must not be selected by task finish order.
    mock = {
        'a.cpp':'#include "common.hpp"\nimport ambiguous;\n',
        'b.cpp':'#include "common.hpp"\nimport absent;\n',
        'common.hpp':'#include <item.hpp>\n',
        'a/item.hpp':'', 'b/item.hpp':'',
        'one.cppm':'export module ambiguous;', 'two.cppm':'export module ambiguous;'
    }
    folder = ROOT/'contexts'
    for name,source in mock.items():
        path = folder/name
        path.parent.mkdir(parents=True,exist_ok=True)
        if not path.exists():
            path.write_text(source,encoding='utf8')
        assert path.read_text(encoding='utf8')==source
    commands = {folder/f: (['-I'+f[0]],folder,None) for f in mock if not f.endswith('hpp')}
    with patch.object(deps,'database',return_value=commands):
        graph = deps.scan(DB,folder,4)
    assert len(graph['duplicateModules']['ambiguous'])==2
    assert graph['filesRead']==len(mock)
    rows = graph['nodes']
    for i in graph['roots']:
        p = Path(rows[i]['file'])
        if p.suffix=='.cpp':
            assert rows[i]['externalImports']==(['ambiguous'] if p.stem=='a' else ['absent'])
            header = rows[rows[i]['edges'][0][0]]
            assert Path(rows[header['edges'][0][0]]['file'])==folder/p.stem/'item.hpp'
    print('OK distinct header search paths, ambiguous modules and missing imports')


def check_header_unit():
    path = ROOT/'with_header.cpp'
    text = 'import "defs.hpp";\nint read_it(){return header_fn();}\n'
    try:
        path.write_text(text,encoding='utf8')
        build(DB,4,'entry.cpp')
        with Parser() as parser:
            project = Project(parser,'')
            unit = project.change(str(path),text,1)
            hits = project.request(dict(op='definition',path=str(path),version=1,
                                        **position(unit.tree,text.index('header_fn')+1)))
            assert len(hits)==1 and Path(hits[0]['path'])==ROOT/'defs.hpp',hits
    finally:
        path.write_text(FILES[path.name],encoding='utf8')
        build(DB,4,'entry.cpp')
    print('OK direct header unit')


def check_navigation():
    with Parser() as parser:
        project = Project(parser,'')
        def change(name,version=1,text=None):
            return project.change(str(ROOT/name),text if text is not None else FILES[name],version)
        def query(unit,word,op='definition'):
            return project.request(dict(op=op,path=unit.path,version=1,
                                        **position(unit.tree,unit.tree.text.rindex(word)+1)))
        def expect(unit,word,target,line):
            hits = query(unit,word)
            assert len(hits)==1 and Path(hits[0]['path'])==ROOT/target and (
                hits[0]['range']['start']['line']==line-1),(unit.path,word,hits,list(project.index.units))

        app = change('app.cpp')
        expect(app,'sample','lib/sample.cppm',1)
        expect(app,'answer','lib/detail.ixx',2)
        assert not any(u.module=='helper' for u in project.index.visible(app))
        part = 'lib/detail.ixx'
        change(part,1,'\n'+FILES[part])
        expect(app,'answer',part,3)
        project.close(str(ROOT/part))
        expect(app,'answer',part,2)
        changed = change('separate.cpp',1,FILES['app.cpp'])
        expect(changed,'answer',part,2)
        project.close(str(ROOT/'separate.cpp'))
        expect(change('lib/sample.cppm'),'go','implementation/service.cpp',2)
        expect(change('implementation/service.cpp'),'go','lib/sample.cppm',4)
        expect(change('with_header.cpp'),'header_fn','defs.hpp',2)
        change('cycle1.cppm')
        assert len(project.index.reachable(['loop.one']))==2
        print('OK unopened imports, export boundary, overlays, cross-folder counterpart, header and module cycle')

        a,b = change('entry.cpp'),change('consumer.cpp')
        c = change('separate.cpp')
        expect(a,'shared_fn','common.hpp',2)
        expect(b,'shared_fn','common.hpp',2)
        state = project.compiler.projects[DB]
        unrelated = state.rows[ROOT/'separate.cpp']
        def wait():
            deadline = monotonic()+20
            while state.pending and monotonic()<deadline:
                sleep(0.05)
            assert not state.pending and not state.failed,state.failed
        calls = []
        original = cpp_clang_index.collect
        barrier = Barrier(2,timeout=5)
        def record(root,file,*args):
            calls.append(file.name)
            barrier.wait()
            return original(root,file,*args)
        with patch.object(cpp_clang_index,'collect',record):
            change('common.hpp',1,'\n'+FILES['common.hpp'])
            expect(c,'independent','separate.cpp',1)
            wait()
        assert sorted(calls)==['consumer.cpp','entry.cpp'],calls
        expect(a,'shared_fn','common.hpp',3)
        expect(b,'shared_fn','common.hpp',3)
        project.close(str(ROOT/'common.hpp'))
        wait()
        expect(a,'shared_fn','common.hpp',2)
        assert unrelated is state.rows[ROOT/'separate.cpp']
        new_text = '#include "defs.hpp"\nint other(){return header_fn();}\n'
        b = change('consumer.cpp',1,new_text)
        wait()
        expect(b,'header_fn','defs.hpp',2)
        change('defs.hpp',1,'\n'+FILES['defs.hpp'])
        wait()
        expect(b,'header_fn','defs.hpp',3)
        project.close(str(ROOT/'defs.hpp'))
        project.close(str(ROOT/'consumer.cpp'))
        wait()
        assert ROOT/'defs.hpp' not in state.source_units
        print('OK simultaneous refresh of exactly two consumers and uninterrupted unrelated F12')


if __name__=='__main__':
    fixture()
    check_scan()
    check_profiles()
    check_cache()
    check_header_unit()
    check_navigation()
