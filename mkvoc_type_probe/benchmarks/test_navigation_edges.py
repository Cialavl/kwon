"""Focused F12 checks in temporary source trees. No build or project binaries."""
from pathlib import Path
import json
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from benchmarks.navigation_cases import BASE,Parser,Project,cache
from cpp_environment import extract
from cpp_dependencies import scan

class Navigation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        BASE.mkdir(exist_ok=True,parents=True)
        cls.parser=Parser()
        cls.addClassCleanup(cls.parser.__exit__,None,None,None)

    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory(dir=BASE)))
        self.enterContext(patch.object(cache,'INDEX',BASE/'edge-index.sqlite3'))
        self.p=self.root/'main.cpp'
        self.db=self.root/'compile_commands.json'
        self.version=0
        self.t=Project(self.parser,'')

    def put(self,name,text,encoding='utf8'):
        p=self.root/name
        p.parent.mkdir(exist_ok=True,parents=True)
        p.write_text(text,encoding=encoding)
        return p

    def flags(self,*args):
        self.db.write_text(json.dumps([dict(file=str(self.p),directory=str(self.root),
                                          arguments=['cl.exe','/std:c++23',*args])]),encoding='utf8')

    def open(self,text):
        self.version+=1
        self.p.write_text(text,encoding='utf8')
        self.text=text
        self.u=self.t.change(str(self.p),text,self.version)

    def query(self,word,op='definition',nth=0):
        off=-1
        for _ in range(nth+1):off=self.text.index(word,off+1)
        pos=self.u.tree.location(off)
        return self.t.request(dict(op=op,version=self.version,path=str(self.p),
                                   line=pos['line']-1,character=pos['utf16']))

    def expect(self,word,path,line=1,nth=0):
        hits=self.query(word,nth=nth)
        self.assertEqual([(Path(h['path']),h['range']['start']['line']+1) for h in hits],[(path,line)],word)

    def test_constructors(self):
        self.open('struct T {\n T(int);\n T(double);\n};\n'
                  'int main(){T obj(1); T real{2.0}; T fn(); int scalar(1); T copy=obj;}\n')
        self.expect('obj',self.p,2)
        self.expect('real',self.p,3)
        self.expect('obj',self.p,5,1)
        self.expect('scalar',self.p,5)
        self.expect('copy',self.p,5)
        self.assertEqual(self.u.declarations[self.text.index('fn')].kind,'function')
        self.assertEqual(len(self.query('obj','references')),2)

    def test_overload(self):
        self.open('template<class T> struct Box {\n explicit Box(T);\n'
                  ' template<class U> requires (sizeof(U)>sizeof(T)) Box(U);\n};\n'
                  'int main(){Box<int> one(1); Box<int> two(2.0);}')
        self.expect('one',self.p,2)
        self.expect('two',self.p,3)

    def test_outer_only(self):
        self.open('struct A { int n; };\nstruct B { B(A); };\nB::B(A) {}\n'
                  'int main(){ A agr{1}; B outer(A{1}); B& alias(outer); }')
        self.expect('agr',self.p,4)
        self.expect('outer',self.p,3)
        self.expect('alias',self.p,4)

    def test_include_order(self):
        second=self.put('old/item.h','int lookup(int);\n')
        self.flags('/Inew','/external:Iold')
        self.open('# include <item.h>\nint test(){return lookup(1);}\n')
        self.expect('item.h',second)
        self.expect('lookup',second)
        first=self.put('new/item.h','\nint lookup(int);\n')
        self.expect('lookup',first,2)
        self.expect('item.h',first)
        first.unlink()
        self.expect('lookup',second)
        self.t.change(str(second),'\n\nint lookup(int);\n',1)
        self.expect('lookup',second,3)
        self.t.close(str(second))
        self.expect('lookup',second)

    def test_missing_generated(self):
        self.flags('/Igen')
        self.open('#include <generated.hpp>\nint test(){return answer();}\n')
        self.assertFalse(self.query('answer'))
        file=self.put('gen/generated.hpp','int answer();\n')
        self.expect('answer',file)
        self.expect('generated.hpp',file)
        self.put('gen/generated.hpp','\n\nint answer();\n')
        self.expect('answer',file,3)

    def test_quoted_parent(self):
        self.p=self.root/'app/main.cpp'
        self.p.parent.mkdir()
        self.flags('/Iother')
        real=self.put('common/a.h','int function();')
        self.put('other/a.h','int function();')
        self.open('#include "../common/a.h"\nint test(){return function();}\n')
        self.expect('../common/a.h',real)
        self.expect('function',real)

    def test_forced_and_flags(self):
        self.flags('@first.rsp')
        header=self.put('with space/config.h','#if FLAG\nint forced();\n#endif\n')
        self.put('first.rsp','/I"with space" @nested.rsp','utf-16')
        self.put('nested.rsp','/DFLAG /UFLAG /DFLAG /FIconfig.h')
        self.open('int test(){return forced();}\n')
        self.expect('forced',header,2)
        self.put('nested.rsp','/DFLAG=0 /FIconfig.h')
        self.assertFalse(self.query('forced'))
        self.put('nested.rsp','/DFLAG=1 /FIconfig.h')
        self.expect('forced',header,2)

    def test_x_switch(self):
        self.flags('/X','/Ivendor')
        header=self.put('vendor/local.h','int local_value();')
        self.open('#include <windows.h>\n#include <local.h>\nint test(){return local_value();}')
        self.assertFalse(self.query('windows.h'))
        self.expect('local.h',header)
        self.expect('local_value',header)
        self.assertEqual(self.u.compile_profile.system,())

    def test_dependency_context(self):
        self.flags('/Iinc','/FIforced.h')
        self.put('inc/forced.h','// forced')
        self.open('#include <windows.h>\nint main(){}')
        graph=scan(self.db,self.root,2)
        row=graph['nodes'][graph['roots'][0]]
        self.assertEqual(Path(row['resolvedExternal']['windows.h'][0]).name.lower(),'windows.h')
        self.assertNotIn('windows.h',row['externalHeaders'])
        self.assertEqual([Path(graph['nodes'][i]['file']).name for i,k in row['edges']],['forced.h'])
        self.assertEqual(graph['contexts'][row['profile']]['forced'],('forced.h',))

    def test_macro_shadow(self):
        self.flags('/Iinc')
        real=self.put('inc/provider.h','int dispatch(int);\n#define DEMO_VALUE 42\n')
        self.open('#include <provider.h>\nint test(){ int dispatch=DEMO_VALUE; return dispatch; }')
        self.expect('DEMO_VALUE',real,2)
        self.expect('dispatch',self.p,2,1)

    def test_ambiguous_overload(self):
        self.open('struct X { X(long); X(unsigned); };\nint main(){X obj(1);}')
        self.expect('obj',self.p,2)

    def test_module_header(self):
        self.flags('/external:Iinc')
        real=self.put('inc/model.h','int make_model();')
        self.open('import <model.h>;\nint read(){ return make_model(); }\n')
        self.expect('model.h',real)
        self.expect('make_model',real)

    def test_unconfigured(self):
        self.open('#include <windows.h>\nvoid test(){ SetUnhandledExceptionFilter(nullptr); }')
        hits=self.query('SetUnhandledExceptionFilter')
        self.assertEqual([Path(h['path']).name.lower() for h in hits],['errhandlingapi.h'])

    def test_configure_environment(self):
        self.flags()
        path=self.put('sdk/v1/version.h','int version();')
        other=self.put('sdk/v2/version.h','int version();')
        def switch(folder):
            self.put('CMakeFiles/CMakeConfigureLog.yaml','    ENV{INCLUDE}:\n      - '+json.dumps(str(folder))+'\n')
        switch(path.parent)
        self.open('#include <version.h>\nint test(){return version();}')
        self.expect('version',path,nth=1)
        switch(other.parent)
        self.expect('version',other,nth=1)

if __name__=='__main__':unittest.main()
