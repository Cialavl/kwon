"""Fixed project-only navigation cases. No CMake, SDK or compiler driver execution."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import sys,unittest
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'mkvoc_type_probe'))
from cpp_source_navigation import Session,Workspace
from cpp_source_recovery import Recovery

class LocalNavigation(unittest.TestCase):
    def setUp(self):
        folder=ROOT/'build/mkvoc_type_probe/functional/source-index'
        folder.mkdir(parents=True,exist_ok=True)
        tmp=TemporaryDirectory(dir=folder)
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)/'project'
        self.root.mkdir()

    def put(self,name,source):
        path=self.root/name
        path.parent.mkdir(exist_ok=True,parents=True)
        path.write_text(source,encoding='utf-8')
        return path

    def open(self,source):
        p=self.put('main.cpp',source)
        ws=Workspace(self.root)
        self.addCleanup(ws.close)
        with patch('cpp_source_context.default_environment',side_effect=AssertionError('SDK lookup')):
            return ws.open(p,source)

    def test_closed_world(self):
        outside=self.put('../outside.hpp','int ambient;')
        self.put('vendor/inside.hpp','int vendored;')
        self.put('build/compile_commands.json','[{"file":"main.cpp","command":"cl /DGENERATED=1"}]')
        self.put('build/config.h','int generated;')
        d=self.open(f'#include "{outside.as_posix()}"\n#include "../outside.hpp"\n#include "vendor/inside.hpp"\n'
                    '#include "build/config.h"\n#include <vector>\n#ifdef GENERATED\nint ghost;\n#endif\n'
                    'int f(){return ambient + vendored + generated;}')
        self.assertFalse(d.inputs)
        for n in range(5):self.assertFalse(d.request('definition',n,11))
        for name in ('ambient','vendored','generated'):
            self.assertFalse(d.request('definition',8,d.rows[8].index(name)))
        self.assertIn(6,d.disabled)

    def test_ambiguous_header(self):
        a=self.put('a/include/item.h','int item;')
        b=self.put('b/include/item.h','int item;')
        d=self.open('#include <item.h>\nint f(){return item;}')
        self.assertSetEqual({a,b},{Path(h['path']) for h in d.request('definition',0,11)})
        self.assertFalse(d.request('definition',1,16))
        self.put('CMakeLists.txt','include_directories(b/include)\n')
        d=self.open(d.text)
        self.assertEqual([b],[Path(h['path']) for h in d.request('definition',1,16)])

    def test_unsaved_and_close(self):
        h=self.put('thing.hpp','struct Thing { int field; };')
        p=self.put('main.cpp','#include "thing.hpp"\nint f(Thing v){return v.field;}')
        s=Session()
        def q(op,files,closed=()):
            return s.request(dict(op=op,workspace={'root':str(self.root)},path=str(p),line=1,
                                  character=25,version=1,files=files,closed=closed))
        try:
            hit=q('definition',[dict(path=str(p),version=1,text=p.read_text())])
            self.assertEqual(Path(hit[0]['path']),h)
            self.assertEqual('int',q('type',[]))
            unsaved=dict(path=str(h),version=2,text='\nstruct Thing { double field; };')
            self.assertEqual(1,q('definition',[unsaved])[0]['range']['start']['line'])
            self.assertEqual('double',q('type',[]))
            self.assertEqual('int',q('type',[],[str(h)]))
        finally:
            if s.workspace:s.workspace.close()

    def test_recovery_signature(self):
        h=self.put('api.h','#ifndef API_H\n#define API_H\nint f(int value);\n'
                   'struct Parent { int n; };\nstruct Child : Parent { void g(); };\n#endif')
        d=self.open('#include "api.h"\n#include "api.h"\nint f(int x) {return x;}\n'
                    'void Child::g(){ n=f(2); }\n')
        r=Recovery(d,d.text,{})
        self.assertEqual((h,3,20),r.resolve((3,d.rows[3].index('n='),'n'))[0])
        self.assertEqual((d.path,2,4),r.resolve((3,d.rows[3].index('f('),'f'))[0])

    def test_const_and_template(self):
        h=self.put('api.h','struct Mat {\n template<class T> T at(int i);\n'
                   ' template<class T> T at(int i) const;\n template<class T> T at(float i);\n};')
        d=self.open('#include "api.h"\nint f(const Mat& a, Mat& b) {return a.at<int>(1)+b.at<int>(2);}')
        r=Recovery(d,d.text,{})
        for obj,line in [('a.',2),('b.',1)]:
            target=r.resolve((1,d.rows[1].index(obj)+2,'at'))[0]
            self.assertEqual((h,line),target[:2])

    def test_unscoped_enum_and_qualified_factory(self):
        h=self.put('lib.hpp','enum Flags { Gray };\nstruct Image {};\n'
                   'Image read(int, int);\nvoid read(int, Image&);\n'
                   'struct Hub { static Hub* get(); int field; };\nstruct Other { static Image* get(); };')
        d=self.open('#include "lib.hpp"\nvoid f(){auto img=read(1, Gray); Hub::get()->field=3;}')
        r=Recovery(d,d.text,{})
        for name,line in [('read',2),('field',4)]:
            hit=r.resolve((1,d.rows[1].index(name),name))
            self.assertEqual((h,line),hit[0][:2])

    def test_template_scope_and_declarators(self):
        d=self.open('template<class Key> void f(Key);\nvoid g(){Foo a(1,2), b(2,3); b.use();}\nKey after;')
        r=Recovery(d,d.text,{})
        self.assertEqual((d.path,0,15),r.resolve((0,d.rows[0].rindex('Key'),'Key'))[0])
        self.assertIsNone(r.resolve((2,0,'Key')))
        self.assertEqual((d.path,1,d.rows[1].index('b(')),r.resolve((1,d.rows[1].index('b.'),'b'))[0])

    def test_generated_class(self):
        h=self.put('fixture.hpp','struct Base { int datum; };\n'
                   '#define CASE(T) class Derived: public T { public: void body(); }; void Derived::body()\n'
                   '#define WRAP(T) CASE(T)')
        d=self.open('#include "fixture.hpp"\nWRAP(Base) { datum=3; }\nvoid other(){ datum=3; }')
        r=Recovery(d,d.text,{})
        self.assertEqual((h,0,18),r.resolve((1,d.rows[1].index('datum'),'datum'))[0])
        self.assertIsNone(r.resolve((2,d.rows[2].index('datum'),'datum')))

    def test_default_argument_and_definition(self):
        self.put('lib.hpp','struct A { template<typename X> X* data(int i=0); };\n')
        d=self.open('#include "lib.hpp"\ntemplate<typename X> X* A::data(int pos) { return nullptr; }\n'
                    'void foo(A &a){a.data<unsigned>();}')
        r=Recovery(d,d.text,{})
        hit=r.resolve((2,d.rows[2].index('data'),'data'))
        self.assertEqual((d.path,1,d.rows[1].index('data')),hit[0])

    def test_argument_is_not_declaration(self):
        d=self.open('void g(){\n V f,c;\n double scale=1;\n Foo out(f(0),scale*f(1),c(0),c(1));\n}')
        r=Recovery(d,d.text,{})
        for call in ('c(0)','c(1)'):
            hit=r.resolve((3,d.rows[3].index(call),'c'))
            self.assertEqual((d.path,1,5),hit[0])

    def test_extended_parameter_scope(self):
        d=self.open('struct X { int v; X(int a,int b):v(b){ f(b); } };\n'
                    'auto accept=[](V a,V b) -> bool {return b.ready();};\n'
                    'struct Y { int run(A a,B b) OVERRIDE {return b.value;} };')
        r=Recovery(d,d.text,{})
        for row,name,needle in [(0,'int b','b);'),(1,'V b','b.ready'),(2,'B b','b.value')]:
            dest=r.resolve((row,d.rows[row].index(needle),'b'))
            self.assertEqual((d.path,row,d.rows[row].index(name)+len(name)-1),dest[0])

    def test_unknown_macro_factor(self):
        d=self.open('void f(){\n double expected=1;\n CHECK(actual, tolerance, UNKNOWN * expected);\n}')
        r=Recovery(d,d.text,{})
        self.assertEqual((d.path,1,8),r.resolve((2,d.rows[2].index('expected'),'expected'))[0])

    def test_nested_loop_arguments(self):
        d=self.open('struct C { double step; void f(); };\nvoid C::f(){\n'
                    ' for (int i=0;i<2;++i)\n  for(int j=0;j<2;++j)\n'
                    '   push(Point(j*step, i*step));\n}')
        r=Recovery(d,d.text,{})
        for pos in [d.rows[4].index('step'),d.rows[4].rindex('step')]:
            self.assertEqual((d.path,0,18),r.resolve((4,pos,'step'))[0])
        self.assertEqual((d.path,2,10),r.resolve((4,d.rows[4].index('i*'),'i'))[0])

    def test_no_inactive_leak(self):
        d=self.open('#if 0\nint hidden();\n#endif\nint f(){return hidden();}\n')
        self.assertFalse(d.request('definition',3,17))

if __name__=='__main__':unittest.main()
