"""Isolated checks for fixed source identity and functional-only report routing."""
import hashlib
import io
import json
from pathlib import Path
import sys
from contextlib import redirect_stdout
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from unittest.mock import patch, MagicMock

from benchmarks import fixed_corpus as fixed


class CorpusTest(TestCase):
    def setUp(self):
        base = fixed.ROOT/'build/mkvoc_type_probe'
        base.mkdir(parents=True, exist_ok=True)
        tmp = TemporaryDirectory(dir=base)
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.folder = self.base/'pinned'
        self.folder.mkdir()
        self.header = self.folder/'test.h'
        self.header.write_bytes(b'int a;')
        self.entry = dict(id='pinned',root='src',dir='pinned',kind='archive',
                          upstream='https://example.org/fixture',revision='one',files=1,
                          sha256=fixed.fingerprint(self.folder)[1])
        self.lock = self.base/'lock.json'
        self.enterContext(patch.object(fixed,'LIBS',self.base))
        self.enterContext(redirect_stdout(io.StringIO()))

    def load(self,*items):
        self.lock.write_text(json.dumps(dict(format=1,functional_only=['moving'],fixed=items)))
        return fixed.catalog(self.lock)

    def test_fixed(self):
        self.assertEqual(fixed.sources(self.load(self.entry)['pinned']),[self.header])
        self.header.write_bytes(b'int b;')
        with self.assertRaises(ValueError):
            fixed.sources(self.entry)
        self.header.write_bytes(b'int a;')
        self.header.rename(self.folder/'moved.h')
        with self.assertRaises(ValueError):
            fixed.sources(self.entry)
        (self.folder/'moved.h').unlink()
        with self.assertRaises(ValueError):
            fixed.sources(self.entry)

    def test_duplicate_and_live(self):
        for values in [dict(id='PINNED',dir='second',revision='two'),
                       dict(id='another',dir='PINNED',revision='two'),
                       dict(id='another',dir='second',upstream='https://example.org/fixture.git')]:
            with self.subTest(values=values),self.assertRaises(ValueError):
                self.load(self.entry,dict(self.entry,**values))
        for values in [dict(id='mkvoc'),dict(id='moving'),dict(dir='mkui_learn'),
                       dict(dir='../unrelated'),dict(root='build')]:
            with self.subTest(values=values),self.assertRaises(ValueError):
                self.load(dict(self.entry,**values))

    def test_extensionless_headers(self):
        header = self.folder/'stl/inc/vector'
        header.parent.mkdir(parents=True)
        header.write_bytes(b'// vector')
        self.assertIn(header,fixed.fingerprint(self.folder)[0])

    def test_functional_lesson(self):
        import learn_f12 as lesson
        f=self.base/'samples/lesson00/main.cpp'
        row=lesson.Reading((lesson.normal(str(f)),1,1,'run'),'example','example','pass','example')
        snap=(self.base,self.base,{},[f])
        with patch.multiple(lesson, BUILD=self.base, Project=MagicMock(),Parser=MagicMock(),
                snapshot=MagicMock(return_value=snap),declarations=MagicMock(return_value={}),
                backend_digest=MagicMock(return_value='demo'),
                inspect=MagicMock(return_value=[(row,'name','exact',0)])), \
                patch.object(sys,'argv',['learn_f12.py','first','--project',str(self.base)]):
            self.assertEqual(lesson.main(),0)
            with self.assertRaises(ValueError):
                lesson.main()
        out=self.base/'functional'/lesson.SUITE/'first'
        self.assertEqual(json.loads((out/'coverage.json').read_bytes())['purpose'],'functional')
        self.assertTrue((out/'queries.csv').is_file())
        self.assertFalse((self.base/'f12-history').exists())

    def test_functional_report(self):
        import voc_report as voc
        out=self.base/'report'
        out.mkdir()
        file=self.header
        sha=hashlib.sha256(file.read_bytes()).hexdigest()
        (out/'manifest-sha256.json').write_text(json.dumps({file.name:sha}))
        info=dict(file=file.name,sha=sha,diagnostics=0,lines=1,rows=[[1,5,'a','name','miss',[]]])
        with patch.multiple(voc,ROOT=self.folder,OUT=self.base,relative=lambda p:p.name,
                            sources=lambda:[file],data=lambda _: [info]):
            voc.render('report')
            data=json.loads((out/'audit.json').read_bytes())
            self.assertEqual((data['purpose'],data['raw']['miss']),('functional',1))
            file.write_bytes(b'int b;')
            with self.assertRaises(ValueError):
                voc.render('report')


if __name__=='__main__':
    main()
