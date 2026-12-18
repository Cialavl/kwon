"""Small file-only source discovery checks. No CMake or C++ build process."""
import json,sys,unittest
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'mkvoc_type_probe'))
from cpp_ast import Parser
from cpp_dependencies import scan
from semantic_server import Project
import cpp_workspace_cache as cache

class SourceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder=ROOT/'build/mkvoc_type_probe/functional/source-index'
        folder.mkdir(parents=True,exist_ok=True)
        cache.INDEX=folder/'index.sqlite3'
        cls.parser=Parser()

    @classmethod
    def tearDownClass(cls):cls.parser.close()

    def setUp(self):
        tmp=TemporaryDirectory(dir=cache.INDEX.parent)
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.project=Project(self.parser,'')
        self.version=0

    def put(self,name,text):
        p=self.root/name
        p.parent.mkdir(parents=True,exist_ok=True)
        p.write_text(text,encoding='utf8')
        return p

    def open(self,text):
        self.p=self.put('llvm/main.cpp',text)
        self.text=text
        self.version+=1
        self.unit=self.project.change(str(self.p),text,self.version)

    def query(self,word,**options):
        loc=self.text.rindex(word)
        return self.project.request(dict(path=str(self.p),version=self.version,op='definition',
                line=self.text.count('\n',0,loc),character=loc-self.text.rfind('\n',0,loc)-1,**options)) or []

    def hits(self,word,**options):
        return [Path(h['path']) for h in self.query(word,**options)]

    def test_scope_and_suffix(self):
        real=self.put('kits/v2/headers/api/render.hpp','int draw();')
        self.put('outside/render.hpp','int wrong();')
        self.put('out/api/render.hpp','int ignored();')
        self.open('#include <api/render.hpp>\nint action(){return draw();}')
        self.assertEqual(self.hits('render.hpp',workspace={'root':str(self.root)}),[real])
        self.assertEqual(self.hits('draw'),[real])

    def test_duplicates_and_target(self):
        a=self.put('a/include/lib/tool.h','int first();')
        b=self.put('b/include/lib/tool.h','int second();')
        self.put('CMakeLists.txt','project(app)')
        self.open('#include <lib/tool.h>\nint call(){return second();}')
        self.assertEqual(set(self.hits('tool.h')),{a,b})
        graph=scan(None,self.root,2)
        self.assertEqual(set(map(Path,graph['nodes'][graph['roots'][0]]['headerCandidates']['lib/tool.h'])),{a,b})
        self.put('CMakeLists.txt','''set(KIT "${CMAKE_CURRENT_SOURCE_DIR}/b/include")
add_executable(toolbar llvm/main.cpp)
target_include_directories(toolbar PRIVATE "${KIT}")
target_compile_definitions(toolbar PRIVATE ENABLED=1)
target_compile_features(toolbar PRIVATE cxx_std_20)
add_executable(alt llvm/alt.cpp)
target_include_directories(alt PRIVATE a/include)
if(UNKNOWN)
  add_compile_definitions(WRONG)
endif()''')
        self.assertEqual(self.hits('tool.h'),[b])
        self.assertEqual(self.hits('second'),[b])
        self.assertIn('/DENABLED=1',self.unit.compile_profile.flags)
        self.assertNotIn('/DWRONG',self.unit.compile_profile.flags)
        self.assertEqual(self.unit.compile_profile.language,'202002L')

    def test_header_created_and_database(self):
        self.put('CMakeLists.txt','project(refresh)')
        self.open('#include <app/foo.h>\nint f(){return fetch();}')
        self.assertFalse(self.hits('foo.h'))
        p=self.put('x/include/app/foo.h','int fetch();')
        self.assertEqual(self.hits('foo.h',invalidate=True),[p])
        self.assertEqual(self.hits('fetch'),[p])
        b=self.put('y/app/foo.h','int fetch();')
        db=self.put('build/compile_commands.json',json.dumps([dict(directory=str(self.root),
                  file=str(self.p),arguments=['cl.exe','/Iy',str(self.p)])]))
        self.assertEqual(self.hits('foo.h'),[b])
        self.assertTrue(self.unit.compile_profile.build)
        other=self.put('llvm/other.cpp','#include <app/foo.h>\n')
        graph=scan(None,self.root,2)
        rows=graph['nodes']
        picked={Path(rows[i]['file']):[Path(rows[j]['file']) for j,_ in rows[i]['edges']] for i in graph['roots']}
        self.assertEqual(picked,{self.p:[b],other:[p]})
        db.unlink()
        self.assertEqual(self.hits('foo.h'),[p])
        self.assertFalse(self.unit.compile_profile.build)

    def test_flag_is_only_a_candidate(self):
        self.put('CMakeLists.txt','add_executable(app llvm/main.cpp)')
        self.put('include/api.h','#pragma once\n#ifdef HAS_RENDER\n#include "paint.h"\n#endif\n')
        dest=self.put('include/paint.h','int paint();')
        self.open('#include <api.h>\nint call(){return paint();}')
        hits=self.query('paint')
        self.assertEqual([h.get('kwonCondition') for h in hits],['HAS_RENDER=1'])
        self.assertEqual(Path(hits[0]['path']),dest)
        self.assertNotIn('/DHAS_RENDER=1',self.unit.compile_profile.flags)
        self.put('CMakeLists.txt','add_executable(app llvm/main.cpp)\ntarget_compile_definitions(app PRIVATE HAS_RENDER=1)')
        self.assertEqual([h.get('kwonCondition') for h in self.query('paint')],[None])
        self.put('build/compile_commands.json',json.dumps([dict(directory=str(self.root),
                   file=str(self.p),arguments=['cl.exe','/Iinclude','/UHAS_RENDER',str(self.p)])]))
        self.assertFalse(self.hits('paint'))

    def test_direct_guard_without_active_headers(self):
        self.put('CMakeLists.txt','project(test)')
        self.put('include/drawing.hpp','int draw_line();')
        self.open('#if defined(WITH_DRAW)\n#include <drawing.hpp>\n#endif\nint f(){return draw_line();}')
        self.assertEqual([h.get('kwonCondition') for h in self.query('draw_line')],['WITH_DRAW=1'])
        self.open('#if 0\n#include <drawing.hpp>\n#endif\nint f(){return draw_line();}')
        self.assertEqual(self.hits('draw_line'),[])

    def test_guarded_use_does_not_define_a_macro(self):
        self.put('CMakeLists.txt','project(example)')
        target=self.put('include/api.h','struct Widget { void render(); };\n')
        body='#include <api.h>\n#ifdef ENABLE_RENDER\nvoid f(Widget& w){ w.render(); }\n#endif\n'
        self.open(body)
        hits=self.query('render')
        self.assertEqual([(Path(h['path']),h.get('kwonCondition')) for h in hits],[(target,'ENABLE_RENDER=1')])
        self.assertNotIn('/DENABLE_RENDER=1',self.unit.compile_profile.flags)
        self.open('#undef ENABLE_RENDER\n'+body)
        self.assertFalse(any(h.get('kwonCondition') for h in self.query('render')))
        self.open('#if 0\n'+body+'#endif\n')
        self.assertFalse(any(h.get('kwonCondition') for h in self.query('render')))

    def test_binding_prefers_definition_of_same_record(self):
        self.put('CMakeLists.txt','project(example)')
        self.put('include/fwd.hpp','struct Object;\nnamespace other {struct Object {};}\n')
        target=self.put('include/object.hpp','#include <fwd.hpp>\nstruct Object { void next(); };\n')
        self.open('#include <object.hpp>\nvoid f(Object* arg){ arg->next(); }')
        for name in ('Object','next'):
            self.assertEqual(self.hits(name),[target])
            self.assertEqual(self.query(name)[0]['range']['start']['line'],1)
        self.assertEqual(self.query('arg')[0]['range']['start'],{'line':1,'character':15})

    def test_macro_only_header_and_disjunction(self):
        self.put('CMakeLists.txt','project(test)')
        self.open('#define MAKE_PAIR(T) T p;\nMAKE_PAIR(int)\n')
        self.assertEqual(self.query('MAKE_PAIR')[0]['range']['start'],{'line':0,'character':8})
        self.put('include/p.hpp','struct Port { void send(); };')
        self.open('#include <p.hpp>\n#if defined(USE_A) || defined(USE_B)\nvoid f(Port& p){p.send();}\n#endif')
        self.assertEqual([h.get('kwonCondition') for h in self.query('send')],['USE_A=1 || USE_B=1'])
        self.open('#include <p.hpp>\n#if defined(USE_A) && defined(USE_B)\nvoid f(Port& p){p.send();}\n#endif')
        self.assertFalse(any(h.get('kwonCondition') for h in self.query('send')))

    def test_failed_branch_is_scoped_to_document_version(self):
        from cpp_inactive import branch_unit
        from cpp_ast import ParseError
        from unittest.mock import patch
        import contextlib,io
        self.put('CMakeLists.txt','project(test)')
        body='#ifdef OPT\nint first=1, second=2;\n#endif\n'
        self.open(body)
        with patch.object(self.parser,'parse',side_effect=ParseError('invalid branch')) as mocked:
            log=io.StringIO()
            with contextlib.redirect_stderr(log):
                self.assertIsNone(branch_unit(self.project,self.unit,body.index('OPT')))
                self.assertIsNone(branch_unit(self.project,self.unit,body.index('first')))
                self.assertIsNone(branch_unit(self.project,self.unit,body.index('second')))
            self.assertEqual(mocked.call_count,1)
            self.assertEqual(log.getvalue().count('invalid branch'),1)
        self.open(body+'// updated\n')
        self.assertIsNotNone(branch_unit(self.project,self.unit,body.index('first')))

    def test_refresh_config_header(self):
        self.put('CMakeLists.txt','project(example)')
        cfg=self.put('include/config.h','#define FEATURE 1\n')
        left=self.put('include/left.hpp','int use_feature();')
        right=self.put('include/right.hpp','int use_feature();')
        self.open('#include <config.h>\n#if FEATURE\n#include <left.hpp>\n#else\n#include <right.hpp>\n#endif\nint g(){return use_feature();}')
        self.assertEqual(self.hits('use_feature'),[left])
        cfg.write_text('#define FEATURE 0 // off\n',encoding='utf8')
        self.assertEqual(self.hits('use_feature'),[right])

    def test_quote_precedence_and_edits(self):
        self.put('CMakeLists.txt','project(config)\ninclude_directories(include)')
        self.put('include/data.h','struct Remote {};')
        local=self.put('llvm/data.h','struct Local {};')
        self.open('#include "data.h"\nLocal obj;')
        self.assertEqual(self.hits('data.h'),[local])
        extra=self.put('custom/new/path.h','int step();')
        text='#include <new/path.h>\nint f(){return step();}'
        self.text=text
        self.version+=1
        self.project.change(str(self.p),text,self.version)
        self.assertEqual(self.hits('path.h',invalidate=True),[extra])

if __name__=='__main__':unittest.main(verbosity=2)
