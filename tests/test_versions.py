"""Version boundaries only. No compiler, live OpenCV/STL analysis or installed extension."""
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, main
from unittest.mock import patch
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'tools'), str(ROOT/'mkvoc_type_probe'), str(ROOT/'mkvoc_type_probe/benchmarks')]
import versions
import run_version as ver
from f12_history import Store, Reading
import opencv_built
from opencv_built_score import paired_versions
import opencv_fast
import stl_history


class Versions(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        package = self.root/'mkvoc_type_probe/vscode/package.json'
        package.parent.mkdir(parents=True)
        package.write_text('{"version":"0.9.3"}', encoding='utf8')
        self.source = self.root/'src/main.cpp'
        self.source.parent.mkdir()
        self.source.write_bytes(b'int first;')
        self.db = sqlite3.connect(self.root/'state.sqlite3')
        self.addCleanup(self.db.close)
        self.suite = 'msvc-stl-local'
        for name in ('OUT','BUILD'):
            override=patch.object(opencv_built,name,self.root)
            override.start()
            self.addCleanup(override.stop)

    def stamp(self, *, data='old', suite=None, backend='py'):
        return ver.measurement(suite or self.suite, {'sdk':data}, backend=backend, root=self.root)

    def test_archive_and_data(self):
        one = self.stamp()
        (self.root/'build/junk.cpp').write_bytes(b'int junk;')
        ver.same_run(one, self.stamp())
        two = self.stamp(data='new')
        self.assertEqual(one['program_id'],two['program_id'])
        with self.assertRaises(ValueError):
            ver.comparable(one,two)
        self.source.write_bytes(b'int other;')
        other = self.stamp()
        ver.comparable(one,other)
        self.assertNotEqual(one['program_id'],other['program_id'])
        code = one['program']['source']
        with ZipFile(self.root/'build/versions/sources'/(code+'.zip')) as z:
            self.assertEqual(z.read('src/main.cpp'),b'int first;')
            self.assertEqual(ver.digest(json.loads(z.read('MANIFEST.json'))),code)
        self.assertEqual(len(list((self.root/'build/versions/sources').glob('*.zip'))),2)

    def register(self, stamp, resume=False):
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            ver.register(self.db,'probe',stamp,resume=resume)

    def test_retry_and_rollback(self):
        first = self.stamp()
        with self.assertRaises(ValueError):
            self.register(first, resume=True)
        self.assertNotIn('kwon_versions',versions.tables(self.db))
        self.register(first)
        self.register(first, resume=True)
        self.assertEqual(len(versions.versions(self.db)),1)
        with self.assertRaises(ValueError):
            self.register(self.stamp(backend='new'))
        with self.assertRaises(ValueError):
            ver.finish(self.db,'probe',self.stamp(data='new'),full=True)
        self.assertEqual(versions.versions(self.db)['probe'][1],'started')
        ver.finish(self.db,'probe',first,full=False)
        self.assertEqual(versions.versions(self.db)['probe'][1],'partial')
        ver.finish(self.db,'probe',first,full=True)
        self.assertEqual(versions.versions(self.db)['probe'][1],'complete')

    def test_stl_measurement_is_bound_to_run(self):
        path=self.root/'history.sqlite3'
        store=Store(path,self.suite,'{"sdk":"old"}')
        self.addCleanup(store.close)
        key=('x.hpp',1,3,'foo')
        rows=[Reading(key,'a.hpp:3:2','a.hpp:3:2','pass','independent')]
        store.record('old',rows,info={'backend':'historical'})
        store.merge('old')
        info={'version': self.stamp()}
        rid=store.record('r1',rows,info=info)
        self.assertEqual(store.record('r1',rows,info=info),rid)
        with self.assertRaises(ValueError):
            store.record('r1',rows,info={'version':self.stamp(backend='other')})
        with self.assertRaises(ValueError):
            store.record('r2',rows,info={'version':self.stamp(suite='another')})
        with self.assertRaises(ValueError):
            store.record('different-input',rows,info={'version':self.stamp(data='other')})
        store.merge('r1')
        with self.assertRaises(ValueError):
            store.record('new-unversioned',rows)
        with self.assertRaises(ValueError):
            store.record('old',rows,info=info)
        store.close()
        result=list(versions.read_stl(path))
        self.assertEqual(result[1]['version'], info['version'])
        self.assertIsNone(result[0]['version'])
        with self.assertRaises(ValueError):
            versions.compare(*result)

    def test_failure_keeps_partial_version(self):
        path=self.root/'history.sqlite3'
        store=Store(path,self.suite,'{"sdk":"old"}')
        self.addCleanup(store.close)
        artifacts=object.__new__(stl_history.Artifacts)
        artifacts.root=self.root
        stamp=self.stamp()
        for name in ('interrupted','conflicting'):
            primary=self.root/(name+'-main')
            primary.mkdir()
            (primary/'counts.json').write_text(json.dumps(dict(version=stamp)))
        other=self.root/'conflicting'
        other.mkdir()
        (other/'summary.json').write_text(json.dumps(dict(version=self.stamp(backend='changed'))))
        rows=[Reading(('x.hpp',1,3,'foo'),'a.hpp:3:2','a.hpp:3:2','pass','independent')]
        with patch.object(artifacts,'main',return_value=rows),patch.object(stl_history,'supplemental',return_value={}):
            artifacts.failed(store,'interrupted','audit')
            artifacts.failed(store,'conflicting','environment')
        with self.assertRaises(ValueError):
            store.merge('conflicting')
        store.close()
        partial,mixed=list(versions.read_stl(path))
        self.assertEqual(partial['state'],'partial')
        self.assertEqual(partial['version'],stamp)
        self.assertIsNone(mixed['version'])
        self.assertEqual(mixed['provenance'],'mixed')
        self.assertEqual(len(mixed['portions']),2)

    def test_same_data_new_program_and_legacy_isolation(self):
        one = self.stamp(suite='opencv-fast')
        two = self.stamp(suite='opencv-fast',backend='replacement')
        for name,version in [('v1',one),('v2',two)]:
            db=sqlite3.connect(self.root/(name+'.sqlite3'))
            try:
                with db:
                    db.execute('BEGIN IMMEDIATE')
                    ver.register(db,name,version)
                    db.execute('CREATE TABLE files(id,remaining,symbols,adaptations,notes,role)')
                ver.finish(db,name,version,full=True)
            finally:
                db.close()
        legacy=sqlite3.connect(self.root/'wrong-ast.sqlite3')
        legacy.execute('CREATE TABLE files(id,remaining,children,opened)')
        legacy.close()
        rows=list(versions.inventory('opencv-fast',opencv=self.root))
        self.assertEqual(len(rows),2)
        result=versions.compare(versions.select(rows,'v1'),versions.select(rows,'v2'))
        self.assertTrue(result['compatible_inputs'])
        self.assertFalse(result['same_program'])

    def test_old_metadata_and_incomplete_results(self):
        stamp=self.stamp(suite='opencv-fast')
        new=versions.entry('opencv-fast','new',stamp,'complete',None)
        for name,state in [('partial','partial'),('interrupted','started')]:
            row=versions.entry('opencv-fast',name,stamp,state,None)
            with self.assertRaises(ValueError):
                versions.compare(new,row)
        stamp['data']['sdk']='altered'
        with self.assertRaises(ValueError):
            ver.validate(stamp)

    def test_evidence_needs_same_program(self):
        main=self.stamp()
        fixture=self.stamp(suite='msvc-stl-hand')
        ver.same_program(main,fixture)
        with self.assertRaises(ValueError):
            ver.same_program(main,None)
        self.source.write_bytes(b'int change;')
        with self.assertRaises(ValueError):
            ver.same_program(main,self.stamp(suite='msvc-stl-hand'))

    def test_paired_reference_and_legacy(self):
        def add(label,engine,scope='all',data='same'):
            stamp=ver.measurement('opencv-f12',dict(scope=scope,points=data),engine=engine,root=self.root)
            with self.db:
                self.db.execute('BEGIN IMMEDIATE')
                ver.register(self.db,label,stamp)
            ver.finish(self.db,label,stamp,full=scope=='all')
            return stamp
        first=add('a','kwon')
        ref=add('ref','llvm')
        add('partial','llvm','subset')
        add('other','llvm',data='another')
        self.assertEqual(paired_versions(self.db,'a','ref'),dict(kwon=first,oracle=ref))
        self.assertIsNone(paired_versions(self.db,'old-a','old-b'))
        for incorrect in ['partial','other','old-ref','a']:
            with self.assertRaises(ValueError):
                paired_versions(self.db,'a',incorrect)
        with self.assertRaises(ValueError):
            paired_versions(self.db,'ref','a')

    def cv_fixture(self):
        self.db.executescript("""
          CREATE TABLE identity(snapshot,build);
          INSERT INTO identity VALUES('snap','cfg');
          CREATE TABLE files(id,path,sha,n);
          INSERT INTO files VALUES(1,'unit.cpp','sha',1);
          CREATE TABLE sites(id,file,off,line,col,word,role);
          INSERT INTO sites VALUES(1,1,2,1,3,'foo','decl');
        """)

    def test_fast_full_vs_subset(self):
        self.cv_fixture()
        self.db.executescript("""
          CREATE TABLE runs(label,file,meta);
          INSERT INTO runs VALUES('kwon093final',1,'{"binding_diagnostics":3}');
          INSERT INTO runs VALUES('llvm092',1,'{"group":"direct"}');
        """)
        args=SimpleNamespace(retry=None,all=True)
        with patch.object(opencv_built,'seal',return_value='cfg'):
            full=opencv_fast.selected(self.db,args)[1]
            args.all=False
            partial=opencv_fast.selected(self.db,args)[1]
            self.assertNotEqual(full,partial)
            self.assertEqual(full['selected'],1)
            self.db.execute("DELETE FROM runs WHERE label='llvm092'")
            with self.assertRaises(ValueError):
                opencv_fast.selected(self.db,args)

    def test_cv_scope_and_site_change(self):
        self.cv_fixture()
        original = ver.measurement
        def stamp(**options):
            with patch.object(opencv_built,'seal',return_value='cfg'), \
                 patch.object(opencv_built,'fingerprint',return_value='v1'), \
                 patch.object(ver,'measurement',side_effect=lambda *a,**kw: original(*a,root=self.root,**kw)):
                return opencv_built.version(self.db,'kwon',save=False,**options)
        full=stamp()
        with self.assertRaises(ValueError):
            ver.comparable(full,stamp(filters=['unit.cpp']))
        with self.assertRaises(ValueError):
            stamp(filters=['missing.cpp'])
        (self.root/'build.log').write_bytes(b'changed header context')
        with self.assertRaises(ValueError):
            ver.comparable(full,stamp())
        old=stamp()
        self.db.execute("UPDATE sites SET word='bar'")
        with self.assertRaises(ValueError):
            ver.comparable(old,stamp())

    def test_sdk_or_reference_change(self):
        sdk=self.root/'sdk'
        (sdk/'reviewed').mkdir(parents=True)
        header=sdk/'test.h'
        header.write_bytes(b'int a;')
        ref=sdk/'reviewed/one.json'
        ref.write_bytes(b'{}')
        (sdk/'manifest.json').write_text(json.dumps(dict(vc='test',files=[
            dict(name=ref.name,path=str(header),size=header.stat().st_size,time=header.stat().st_mtime_ns)])))
        original=ver.measurement
        with patch.object(stl_history,'backend_digest',return_value='v1'), \
             patch.object(ver,'measurement',side_effect=lambda *a,**kw: original(*a,root=self.root,**kw)):
            first=stl_history.stl_stamp(sdk)
            ref.write_bytes(b'[]')
            with self.assertRaises(ValueError):
                ver.same_run(first,stl_history.stl_stamp(sdk))
            header.write_bytes(b'long b;')
            with self.assertRaises(ValueError):
                stl_history.stl_stamp(sdk)


if __name__ == '__main__':
    main()
