"""Small on-disk fixtures for the STL compressed-result importer."""
from pathlib import Path
from tempfile import TemporaryDirectory
import hashlib
import json
import unittest

from f12_history import Store
from stl_history import Artifacts,backend_digest


def dump(path,obj):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(obj),encoding='utf8')


class ArtifactTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = root = Path(temp.name)
        source = root/'lib.hpp'
        source.write_text('int item;\nint a = item;\nint b = item;\n',encoding='utf8')
        name = '000-lib.hpp.json'
        self.file = str(source)
        dump(root/'manifest.json',dict(vc=str(root),files=[dict(name=name,path=self.file,
             size=source.stat().st_size,time=source.stat().st_mtime_ns)]))
        self.ref = root/'reviewed'/name
        dump(self.ref,dict(path=self.file,paths=[self.file],rows=[[1,8,'item','other',[[0,0,4]]]]))
        self.part = root/'round1-main'/name
        self.data = dict(path=self.file,paths=[self.file],checks={'other':{'match':1}},
                         reference_sha256=hashlib.sha256(self.ref.read_bytes()).hexdigest(),
                         differences=[],errors=[],scope='full')
        dump(self.part,self.data)
        dump(self.part.parent/'counts.json',dict(files=1,results=self.data['checks']))
        dump(root/'round1'/name,dict(path=self.file,rows=[[2,8,'item','DECL_REF_EXPR','no_location',[]]]))
        dump(root/'round1/summary.json',dict(queried={'no_location':1}))
        self.files = Artifacts(root)
        self.db = Store(root/'log.sqlite3','test',self.files.context)
        self.addCleanup(self.db.close)

    def test_record_and_detect_lost(self):
        self.files.ingest(self.db,'round1',archive=True)
        self.assertEqual(self.db.counts()['protected'],1)
        self.data.update(checks={'other':{'missing':1}},
                         differences=[[1,8,'item','other',[[0,0,4]],[],'missing']])
        dump(self.part,self.data)
        dump(self.part.parent/'counts.json',dict(files=1,results=self.data['checks']))
        self.db.record('lost',self.files.main(self.part.parent,False),complete=False)
        self.assertEqual([i['reason'] for i in self.db.issues('lost')],['lost'])

    def test_reference_hashed_and_incomplete_rejected(self):
        for changes in [dict(scope='previous'),dict(reference_sha256='stale'),dict(checks={})]:
            dump(self.part,{**self.data,**changes})
            with self.assertRaises(ValueError):
                self.db.record('bad',self.files.main(self.part.parent,False))
            self.assertEqual(self.db.counts()['runs'],0)

    def test_failure_preserves_finished_measurements(self):
        self.files.failed(self.db,'round1','failed audit')
        self.assertEqual(len(list(self.db.readings('round1'))),2)
        with self.assertRaises(ValueError):
            self.db.merge('round1')

    def test_freshness_and_independent_evidence(self):
        import csv
        root = self.root
        stamp = backend_digest()
        for file in [root/'round1-main/counts.json',root/'round1/summary.json']:
            dump(file,dict(json.loads(file.read_bytes()),backend=stamp,complete=True))
        with (root/'round1/review.csv').open('w',newline='') as stream:
            writer = csv.writer(stream)
            writer.writerow(['file','line','column','token','current','reference','assert','status'])
            writer.writerow([self.file,3,9,'item','','symbol',self.file+':1:5','missing'])
        for name in ['followup','expressions','rechecked']:
            (root/'round1'/(name+'.csv')).write_text('file,line,column,word\n',encoding='utf8')
        self.files.ingest(self.db,'round1')
        self.assertEqual(self.db.merge('round1')['promoted'],1)
        dump(root/'round1/summary.json',dict(backend='different',queried={'no_location':1}))
        with self.assertRaises(ValueError):
            self.files.ingest(self.db,'round1')


if __name__=='__main__':
    unittest.main()
