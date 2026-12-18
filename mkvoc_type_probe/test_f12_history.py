"""Regression-store tests. All databases here are disposable and isolated."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from f12_history import Store, Reading, targets

A = ('a.hpp',4,6,'func')
B = ('b.hpp',2,8,'arg')
X = targets([('impl.hpp',4,10)])
Y = targets([('impl.hpp',9,6)])
XY = targets([('impl.hpp',9,6),('impl.hpp',4,10)])


def ok(key=A,value=X):
    return Reading(key,value,value,'pass','independent')


class HistoryTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Store(Path(tmp.name)/'state.sqlite3','test','sdk-one')
        self.addCleanup(self.db.close)
        self.add('r1',[ok()])
        self.db.merge('r1')

    def add(self,name,rows,**options):
        return self.db.record(name,rows,**options)

    def blocked(self,name,reason):
        self.assertIn(reason,[r['reason'] for r in self.db.issues(name)])
        with self.assertRaises(ValueError):
            self.db.merge(name)

    def test_lost_wrong_fixed(self):
        lost = Reading(A,'',X,'fail','f12')
        self.add('r2',[lost,ok(B)])
        self.blocked('r2','lost')
        self.assertEqual(self.db.counts()['protected'],1)
        self.add('r3',[Reading(A,Y,X,'fail','f12'),ok(B)])
        self.blocked('r3','wrong')
        self.add('r4',[ok(),ok(B)])
        self.assertEqual(self.db.merge('r4')['fixed'],2)
        self.assertEqual(self.db.counts()['protected'],2)
        self.assertTrue(all(r['fixed_by']=='r4' for r in self.db.issues('r2')))
        self.assertEqual([r['change'] for r in self.db.diff('r3','r4')],['restored'])

    def test_wrong_new_reference_does_not_overwrite(self):
        self.add('changed',[ok(A,XY)])
        self.blocked('changed','extra')
        sid = next(self.db.issues('changed'))['sample']
        with self.assertRaises(ValueError):
            self.db.review('changed',sid,Y,'mismatch')
        self.db.review('changed',sid,XY,'both verified')
        self.db.merge('changed')
        self.add('fewer',[ok(A,X)])
        self.blocked('fewer','subset')

    def test_previously_passed_pending_sample_is_also_guarded(self):
        self.add('first',[Reading(A,'',X,'fail','f12'),ok(B,Y)])
        self.assertEqual(self.db.counts()['pending_new'],1)
        self.add('second',[ok(),Reading(B,'',Y,'fail','f12')])
        self.blocked('second','lost')
        self.assertEqual(self.db.counts()['protected'],1)
        self.add('third',[ok(),ok(B,Y)])
        self.assertEqual(self.db.merge('third'),dict(promoted=1,fixed=2))
        self.assertEqual(self.db.counts()['pending_new'],0)

    def test_skips_errors_and_partial(self):
        self.add('skip',[ok(B)])
        self.blocked('skip','omitted')
        self.add('error',[Reading(A,'',X,'error','exception')])
        self.blocked('error','error')
        self.add('partial',[ok()],complete=False)
        with self.assertRaises(ValueError):
            self.db.merge('partial')
        with self.assertRaises(ValueError):
            self.db.merge('r1')

    def test_unverified_is_never_promoted(self):
        self.add('unknown',[ok(),Reading(B,Y,'','unknown','no-evidence')])
        self.db.merge('unknown')
        self.assertEqual(self.db.counts()['protected'],1)
        self.add('later',[ok(),ok(B,Y)])
        self.db.merge('later')
        self.assertEqual(self.db.counts()['protected'],2)

    def test_new_fixture_failure_and_omission(self):
        self.add('mismatch',[ok(),Reading(B,Y,X,'fail','fixture')],strict=True)
        self.blocked('mismatch','new_failure')
        self.add('hidden',[ok()],strict=True)
        self.blocked('hidden','omitted')
        self.add('fixed',[ok(),ok(B)],strict=True)
        self.assertEqual([r['change'] for r in self.db.diff('hidden','fixed')],['restored'])
        self.assertEqual(self.db.merge('fixed'),dict(promoted=1,fixed=2))

    def test_reference_conflict_and_stale_review(self):
        self.add('conflict',[Reading(A,X,XY,'review','new overload')])
        self.blocked('conflict','reference_conflict')
        self.add('later',[ok(A,XY)])
        sid = next(self.db.issues('later'))['sample']
        self.db.review('later',sid,XY,'two instances')
        self.add('latest',[ok()])
        with self.assertRaises(ValueError):
            self.db.merge('later')
        self.assertEqual(self.db.merge('latest')['promoted'],0)

    def test_idempotence_and_rollback(self):
        before = self.db.counts()
        self.add('r1',[ok()])
        self.assertEqual(before,self.db.counts())
        with self.assertRaises(ValueError):
            self.add('r1',[ok(B)])
        def interrupted():
            yield ok(B)
            raise RuntimeError('stop')
        with self.assertRaises(RuntimeError):
            self.add('aborted',interrupted())
        self.assertEqual(before,self.db.counts())
        with self.assertRaises(ValueError):
            self.add('duplicate',[ok(),ok()])
        self.assertEqual(before,self.db.counts())

    def test_witness_is_bound_to_both_observations(self):
        meta = dict(backend='a',fixtures='fixture-digest')
        other = Store(self.db.path,'review','sdk-one')
        self.addCleanup(other.close)
        self.add('setup',[ok(),ok(B)])
        self.db.merge('setup')
        raw = [Reading(A,XY,X,'review','instances'),Reading(B,Y,X,'fail','primary')]
        self.add('current',raw,info=meta)
        cases = list(self.db.issues('current'))
        approved = {r['sample']:(r['actual'],'confirmed members') for r in cases}
        other.record('current',[ok(A,XY),ok(B,Y)],strict=True,info=meta)
        def check(batch):
            return self.db.merge_with_evidence('current','review',batch)
        with self.assertRaises(ValueError):
            check(approved)
        other.merge('current')
        wrong = dict(approved)
        wrong[cases[-1]['sample']] = (X,'not the witness')
        with self.assertRaises(ValueError):
            check(wrong)
        self.assertFalse(any(r['review'] for r in self.db.issues('current')))
        self.assertEqual(check(approved)['promoted'],2)
        self.assertEqual([r['state'] for r in self.db.issues('current')],['review','fail'])
        self.add('repeat',raw)
        self.assertEqual(list(self.db.issues('repeat')),[])
        self.add('new-reference',[raw[0]._replace(expected=Y),raw[1]])
        self.blocked('new-reference','reference_conflict')
        self.add('new-actual',[raw[0]._replace(actual=Y),raw[1]])
        self.blocked('new-actual','subset')
        self.add('lost-evidence',[raw[0],raw[1]._replace(state='unknown')])
        self.blocked('lost-evidence','reference_conflict')
        self.add('strict',raw,strict=True)
        self.blocked('strict','reference_conflict')

    def test_environment_and_scope(self):
        with self.assertRaises(ValueError):
            Store(self.db.path,'test','sdk-two')
        with self.assertRaises(ValueError):
            self.add('empty',[])
        self.assertEqual(targets([('impl.hpp',9,6),('impl.hpp',4,10),('impl.hpp',4,10)]),XY)


if __name__=='__main__':
    unittest.main()
