"""Focused project-local checks for the optional C++ compiler index."""
from pathlib import Path
import json
from time import monotonic,sleep

from cpp_ast import Parser
from cpp_clang_build import SNAPSHOT,build
from cpp_symbols import position
from semantic_server import Project


def exercise():
    folder = SNAPSHOT/'index-test'
    folder.mkdir(exist_ok=True)
    api,client = folder/'library.hpp',folder/'consumer.cpp'
    config = folder/'compile_commands.json'
    header = """#pragma once
namespace lib {
template<class T> constexpr auto transform(T x) { return static_cast<long>(x); }
template<class T> auto indirect(T x) { return transform(x); }
}"""
    code = """#include "library.hpp"
auto result = /* 语言🙂 */ lib::transform(1);
auto test() { return lib::indirect(1); }
"""
    for path,text in ((api,header),(client,code),(config,json.dumps([
            dict(file=str(client),directory=str(folder),arguments=['clang++','-std=c++23',str(client)])]))):
        if path.exists():
            assert path.read_text(encoding='utf8')==text
        else:
            path.write_text(text,encoding='utf8')
    build(config)
    with Parser() as parser:
        project = Project(parser,'')
        unit = project.change(str(client),code,1)
        def request(op,name='transform'):
            return project.request(dict(op=op,path=str(client),version=1,
                                       **position(unit.tree,code.index(name)+1)))
        def ready():
            deadline = monotonic()+20
            state = project.compiler.projects[config]
            while state.pending and monotonic()<deadline:
                sleep(0.05)
            assert not state.pending and not state.failed,(state.pending,state.failed)

        def expect(ty,line):
            assert request('type')==ty,request('type')
            assert request('type','indirect')==ty
            assert request('hover')['text'].endswith('// '+ty)
            hits = request('definition')
            assert len(hits)==1 and Path(hits[0]['path'])==api and hits[0]['range']['start']['line']==line-1,hits
        expect('long',3)
        project.change(str(api),'\n'+header.replace('long','bool'),1)
        project.change(str(api),'\n\n'+header.replace('long','double'),2)
        ready()
        expect('double',5)
        project.close(str(api))
        ready()
        expect('long',3)
        assert api.read_text(encoding='utf8')==header
    print('OK: UTF-16, unopened header, auto, rapid unsaved edits, F12, hover, closing the overlay')


if __name__=='__main__':
    exercise()
