"""Append-only F12 observations and per-site, explicitly promoted expectations."""
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import sqlite3
from typing import NamedTuple


class Reading(NamedTuple):
    # Paths are canonical Windows paths. Coordinates here and in reports are
    # one-based, with columns counted in UTF-16 code units.
    key: tuple
    actual: str
    expected: str
    state: str
    evidence: str


def targets(points):
    return ' | '.join(sorted({f'{p}:{l}:{c}' for p,l,c in points}))


def difference(old,new):
    if not new:
        return 'lost'
    if not old:
        return 'gained'
    a,b = set(old.split(' | ')),set(new.split(' | '))
    if a==b:
        return 'same'
    if b>a:
        return 'extra'
    if b<a:
        return 'subset'
    return 'overlap' if a & b else 'wrong'


SCHEMA = """
CREATE TABLE IF NOT EXISTS suites(name TEXT PRIMARY KEY, context TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS runs(
 id INTEGER PRIMARY KEY, suite TEXT NOT NULL REFERENCES suites, name TEXT NOT NULL,
 previous INTEGER REFERENCES runs, complete INTEGER NOT NULL,
 phase TEXT NOT NULL CHECK(phase IN ('archive','checked','merged')),
 digest TEXT NOT NULL, info TEXT NOT NULL, created TEXT DEFAULT CURRENT_TIMESTAMP,
 merged_at TEXT, UNIQUE(suite,name));
CREATE TABLE IF NOT EXISTS samples(
 id INTEGER PRIMARY KEY, suite TEXT NOT NULL REFERENCES suites,
 file TEXT NOT NULL, line INTEGER NOT NULL, col INTEGER NOT NULL, word TEXT NOT NULL,
 first_run INTEGER NOT NULL REFERENCES runs, UNIQUE(suite,file,line,col,word));
CREATE TABLE IF NOT EXISTS answers(id INTEGER PRIMARY KEY, value TEXT NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS evidence(id INTEGER PRIMARY KEY, label TEXT NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS results(
 run INTEGER NOT NULL REFERENCES runs, sample INTEGER NOT NULL REFERENCES samples,
 actual INTEGER NOT NULL REFERENCES answers, expected INTEGER NOT NULL REFERENCES answers,
 state TEXT NOT NULL CHECK(state IN ('pass','equivalent','unknown','fail','review','error')),
 source INTEGER NOT NULL REFERENCES evidence, PRIMARY KEY(run,sample)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS baseline(
 sample INTEGER PRIMARY KEY REFERENCES samples, origin INTEGER NOT NULL REFERENCES runs,
 answer INTEGER NOT NULL REFERENCES answers);
CREATE TABLE IF NOT EXISTS provisional(
 sample INTEGER PRIMARY KEY REFERENCES samples, origin INTEGER NOT NULL REFERENCES runs,
 answer INTEGER NOT NULL REFERENCES answers, merged_in INTEGER REFERENCES runs);
CREATE TABLE IF NOT EXISTS issues(
 run INTEGER NOT NULL REFERENCES runs, sample INTEGER NOT NULL REFERENCES samples,
 origin INTEGER REFERENCES runs, locked INTEGER REFERENCES answers, reason TEXT NOT NULL,
 fixed_by INTEGER REFERENCES runs, PRIMARY KEY(run,sample)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS pending ON issues(sample) WHERE fixed_by IS NULL;
CREATE TABLE IF NOT EXISTS reviews(
 run INTEGER NOT NULL, sample INTEGER NOT NULL, reason TEXT NOT NULL, reviewed_at TEXT DEFAULT CURRENT_TIMESTAMP,
 PRIMARY KEY(run,sample), FOREIGN KEY(run,sample) REFERENCES issues(run,sample));
CREATE TABLE IF NOT EXISTS review_witnesses(
 run INTEGER NOT NULL, sample INTEGER NOT NULL, proof_run INTEGER NOT NULL, proof_sample INTEGER NOT NULL,
 PRIMARY KEY(run,sample), FOREIGN KEY(run,sample) REFERENCES reviews(run,sample),
 FOREIGN KEY(proof_run,proof_sample) REFERENCES results(run,sample)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS promotions(
 run INTEGER NOT NULL REFERENCES runs, sample INTEGER NOT NULL REFERENCES samples,
 prior INTEGER REFERENCES runs, answer INTEGER NOT NULL REFERENCES answers,
 PRIMARY KEY(run,sample)) WITHOUT ROWID;
CREATE VIEW IF NOT EXISTS verified AS
 SELECT s.suite,s.id AS sample,s.file,s.line,s.col,s.word,r.name AS verified_in,
        a.value AS expected,e.label AS evidence
 FROM baseline b JOIN samples s ON b.sample=s.id JOIN runs r ON b.origin=r.id
 JOIN results t ON t.run=b.origin AND t.sample=b.sample JOIN evidence e ON e.id=t.source
 JOIN answers a ON b.answer=a.id;
CREATE VIEW IF NOT EXISTS problems AS
 SELECT r.suite,r.id AS run_id,r.name AS run,s.id AS sample,s.file,s.line,s.col,s.word,
        i.reason,v.name AS verified_in,a.value AS locked,p.name AS previous,pa.value AS previous_targets,
        ca.value AS actual,ea.value AS reference,t.state,e.label AS evidence,
        j.reason AS review,f.name AS fixed_by
 FROM issues i JOIN runs r ON i.run=r.id JOIN samples s ON i.sample=s.id
 LEFT JOIN runs v ON v.id=i.origin LEFT JOIN runs p ON p.id=r.previous
 LEFT JOIN answers a ON a.id=i.locked
 LEFT JOIN results t ON t.run=r.id AND t.sample=s.id LEFT JOIN evidence e ON e.id=t.source
 LEFT JOIN answers ca ON ca.id=t.actual LEFT JOIN answers ea ON ea.id=t.expected
 LEFT JOIN results pr ON pr.run=p.id AND pr.sample=s.id LEFT JOIN answers pa ON pa.id=pr.actual
 LEFT JOIN runs f ON f.id=i.fixed_by LEFT JOIN reviews j ON j.run=r.id AND j.sample=s.id;
"""


class Store:
    def __init__(self,path,suite,context):
        self.path = Path(path)
        self.suite = suite
        self.path.parent.mkdir(parents=True,exist_ok=True)
        self.sql = sqlite3.connect(self.path,timeout=30,isolation_level=None)
        self.sql.row_factory = sqlite3.Row
        self.sql.create_function('change_kind',2,difference)
        try:
            self.sql.execute('PRAGMA foreign_keys=ON')
            self.sql.execute('PRAGMA busy_timeout=30000')
            self.sql.execute('PRAGMA journal_mode=WAL')
            self.sql.execute('PRAGMA cache_size=-65536')
            self.sql.executescript(SCHEMA)
            with self.transaction():
                self.sql.execute('INSERT OR IGNORE INTO suites VALUES(?,?)',(suite,context))
                saved = self.sql.execute('SELECT context FROM suites WHERE name=?',(suite,)).fetchone()[0]
                if saved!=context:
                    raise ValueError('SDK/source context changed. Select a separate suite explicitly.')
        except BaseException:
            self.close()
            raise

    def close(self):
        self.sql.close()

    @contextmanager
    def transaction(self):
        self.sql.execute('BEGIN IMMEDIATE')
        try:
            yield
            self.sql.commit()
        except BaseException:
            self.sql.rollback()
            raise

    def run(self,name=None):
        item = self.sql.execute('SELECT * FROM runs WHERE suite=? AND (? IS NULL OR name=?) ORDER BY id DESC LIMIT 1',
                                (self.suite,name,name)).fetchone()
        if not item:
            raise ValueError('Unknown run: '+str(name))
        return item

    def _write(self,rid,rows):
        db = self.sql
        keys = {(r[1],r[2],r[3],r[4]):r[0] for r in db.execute(
            'SELECT id,file,line,col,word FROM samples WHERE suite=?',(self.suite,))}
        answer = {v:i for i,v in db.execute('SELECT id,value FROM answers')}
        source = {v:i for i,v in db.execute('SELECT id,label FROM evidence')}

        def intern(cache,table,v):
            if v not in cache:
                cache[v] = db.execute('INSERT INTO '+table+' VALUES(NULL,?)',(v,)).lastrowid
            return cache[v]

        digest = hashlib.sha256()
        seen = set()
        def items():
            for key,got,ref,state,basis in rows:
                if not key[0] or min(key[1:3])<1 or not key[3] or not basis:
                    raise ValueError('Invalid source or evidence')
                if state in ('pass','equivalent') and (not got or not ref or
                        (state=='pass' and got!=ref) or ':'.join(map(str,key[:3])) in got.split(' | ')):
                    raise ValueError('Invalid pass at '+str(key))
                if key not in keys:
                    keys[key] = db.execute('INSERT INTO samples VALUES(NULL,?,?,?,?,?,?)',
                                           (self.suite,*key,rid)).lastrowid
                sid = keys[key]
                if sid in seen:
                    raise ValueError('Duplicate query '+str(key))
                seen.add(sid)
                a = intern(answer,'answers',got)
                b = intern(answer,'answers',ref)
                label = intern(source,'evidence',basis)
                digest.update(f'{sid}/{a}/{b}/{state}/{label}\n'.encode())
                yield rid,sid,a,b,state,label
        db.executemany('INSERT INTO results VALUES(?,?,?,?,?,?)',items())
        if not seen:
            raise ValueError('Empty run')
        return digest.hexdigest()

    def record(self,name,rows,*,complete=True,archive=False,info=None,strict=False):
        """Validate and commit observations and issues together. Never overwrite a run."""
        with self.transaction():
            db = self.sql
            current = (info or {}).get('version')
            old = db.execute('SELECT * FROM runs WHERE suite=? AND name=?',(self.suite,name)).fetchone()
            if current:
                from run_version import validate
                validate(current)
                if current['suite']!=self.suite:
                    raise ValueError('Run metadata belongs to another suite')
            # An existing legacy batch may still be read or rechecked for
            # idempotence, but cannot reopen unversioned writes to a fixed suite.
            if complete and not old:
                locked = db.execute("""SELECT info FROM runs WHERE suite=? AND complete=1
                    AND json_type(info,'$.version')='object' ORDER BY id DESC LIMIT 1""",
                    (self.suite,)).fetchone()
                if locked:
                    if not current:
                        raise ValueError('This suite requires a program and data version')
                    from run_version import comparable
                    comparable(json.loads(locked['info'])['version'],current)
            prior = db.execute('SELECT id,phase FROM runs WHERE suite=? ORDER BY id DESC LIMIT 1',
                               (self.suite,)).fetchone()
            if archive and prior and prior['phase']!='archive' and not old:
                raise ValueError('Historical import closed after the first live check')
            if old:
                # Compare within the transaction. The canonical stored IDs
                # also make the check independent of input row order.
                previous = json.loads(old['info']).get('version')
                if previous or current:
                    if not previous or not current:
                        raise ValueError('Cannot replace a historical measurement')
                    from run_version import same_run
                    same_run(previous,current)
                self._duplicate(old,rows,complete)
                return old['id']
            rid = db.execute('INSERT INTO runs(suite,name,previous,complete,phase,digest,info) VALUES(?,?,?,?,?,?,?)',
                (self.suite,name,prior['id'] if prior else None,int(complete),
                 'archive' if archive else 'checked','',json.dumps(info or {},sort_keys=True))).lastrowid
            digest = self._write(rid,rows)
            db.execute('UPDATE runs SET digest=? WHERE id=?',(digest,rid))
            self._check(rid,complete,strict)
            if archive and complete:
                # Retrospective replay locks each site's first positive result.
                # It never replaces that value with a later observation.
                self._promote(rid)
            elif complete:
                # A failing round can contain new valid cases. Protect those
                # against the next attempt without advancing the merged baseline.
                db.execute("""INSERT OR IGNORE INTO provisional(sample,origin,answer)
                    SELECT t.sample,t.run,t.actual FROM results t
                    LEFT JOIN baseline b ON t.sample=b.sample WHERE t.run=? AND b.sample IS NULL
                    AND t.state IN ('pass','equivalent')""",(rid,))
            return rid

    def _duplicate(self,old,rows,complete):
        if old['complete']!=int(complete):
            raise ValueError('Cannot change run scope')
        recorded = {tuple(r[:4]):tuple(r[4:]) for r in self.readings(old['name'])}
        for row in rows:
            if recorded.pop(row.key,None)!=tuple(row[1:]):
                raise ValueError('Run name already used for different observations')
        if recorded:
            raise ValueError('Repeated import is incomplete')

    def readings(self,name):
        return self.sql.execute("""SELECT s.file,s.line,s.col,s.word,a.value,b.value,t.state,e.label
            FROM results t JOIN samples s ON s.id=t.sample JOIN answers a ON a.id=t.actual
            JOIN answers b ON b.id=t.expected JOIN evidence e ON e.id=t.source WHERE t.run=?""",
            (self.run(name)['id'],))

    def _check(self,rid,complete,strict):
        self.sql.execute("""INSERT INTO issues(run,sample,origin,locked,reason)
           SELECT ?,s.id,coalesce(b.origin,p.origin),coalesce(b.answer,p.answer),CASE
             WHEN t.sample IS NULL THEN 'omitted' WHEN t.state='error' THEN 'error'
             WHEN b.sample IS NULL AND p.sample IS NULL THEN 'new_failure'
             WHEN coalesce(b.answer,p.answer)<>t.actual THEN change_kind(a.value,n.value)
             ELSE 'reference_conflict' END
           FROM samples s LEFT JOIN baseline b ON b.sample=s.id
           LEFT JOIN provisional p ON p.sample=s.id AND p.merged_in IS NULL
           LEFT JOIN results t ON t.run=? AND t.sample=s.id
           LEFT JOIN answers a ON a.id=coalesce(b.answer,p.answer) LEFT JOIN answers n ON n.id=t.actual
           WHERE s.suite=? AND ((? AND t.sample IS NULL) OR t.state='error'
             OR (? AND t.state NOT IN ('pass','equivalent'))
             OR (p.sample IS NOT NULL AND (t.actual<>p.answer OR t.state NOT IN ('pass','equivalent')))
             OR (b.sample IS NOT NULL AND (t.actual<>b.answer
                 OR (t.state IN ('fail','review') AND NOT EXISTS (
                   SELECT 1 FROM review_witnesses w
                   JOIN results old ON old.run=w.run AND old.sample=w.sample
                   WHERE w.run=b.origin AND w.sample=b.sample
                     AND old.actual=t.actual AND old.expected=t.expected
                     AND old.state=t.state AND old.source=t.source))
                 OR (t.state='unknown' AND EXISTS (
                   SELECT 1 FROM review_witnesses w WHERE w.run=b.origin AND w.sample=b.sample)))) )""",
           (rid,rid,self.suite,int(complete),int(strict)))

    def _promote(self,rid):
        db = self.sql
        db.execute("""INSERT INTO promotions
             SELECT t.run,t.sample,b.origin,t.actual FROM results t
             LEFT JOIN baseline b ON b.sample=t.sample
             LEFT JOIN reviews j ON j.run=t.run AND j.sample=t.sample
             WHERE t.run=? AND ((b.sample IS NULL AND t.state IN ('pass','equivalent'))
                              OR j.sample IS NOT NULL)""",(rid,))
        db.execute("""INSERT INTO baseline SELECT sample,run,answer FROM promotions WHERE run=?
                   ON CONFLICT(sample) DO UPDATE SET origin=excluded.origin,answer=excluded.answer""",(rid,))
        db.execute("""UPDATE provisional SET merged_in=? WHERE merged_in IS NULL AND sample IN
                   (SELECT sample FROM promotions WHERE run=?)""",(rid,rid))
        fixed = db.execute("""UPDATE issues AS i SET fixed_by=? WHERE fixed_by IS NULL
                AND EXISTS (SELECT 1 FROM results t WHERE t.run=? AND t.sample=i.sample
                AND t.state<>'error' AND NOT EXISTS (SELECT 1 FROM issues x
                  LEFT JOIN reviews j ON x.run=j.run AND x.sample=j.sample
                  WHERE x.run=t.run AND x.sample=t.sample AND j.sample IS NULL))""",(rid,rid)).rowcount
        added = db.execute('SELECT count(*) FROM promotions WHERE run=?',(rid,)).fetchone()[0]
        return dict(promoted=added,fixed=fixed)

    def _latest(self,name):
        r = self.run(name)
        if r['id']!=self.run()['id'] or not r['complete'] or r['phase']!='checked':
            raise ValueError('Only the latest complete, unmerged check can be promoted')
        return r['id']

    def review(self,name,sample,expected,reason):
        """Explicit per-case revalidation. Never accept an error or missing destination."""
        with self.transaction():
            rid = self._latest(name)
            row = self.sql.execute('SELECT * FROM problems WHERE run_id=? AND sample=?',(rid,sample)).fetchone()
            if (not row or not reason.strip() or not expected or row['actual']!=expected
                    or row['state'] not in ('pass','equivalent') or row['reason'] in ('lost','omitted','error')):
                raise ValueError('Require a positive independent recheck, matching targets and a reason')
            self.sql.execute('INSERT INTO reviews(run,sample,reason) VALUES(?,?,?)',(rid,sample,reason))

    def merge_with_evidence(self,name,proof_suite,approvals):
        """Require a separate, promoted fixture run for every disputed site.

        The raw reference, score and observations remain untouched. The prior
        judgement applies only to an exact replay of the same disagreement.
        """
        with self.transaction():
            rid = self._latest(name)
            db = self.sql
            proof = db.execute("""SELECT p.id,p.info FROM runs p JOIN suites s ON p.suite=s.name
                JOIN suites mine ON mine.context=s.context
                WHERE mine.name=? AND p.suite=? AND p.suite<>mine.name AND p.name=?
                AND p.complete=1 AND p.phase='merged'
                AND p.id=(SELECT max(id) FROM runs WHERE suite=p.suite)""",
                (self.suite,proof_suite,name)).fetchone()
            measured = json.loads(self.run(name)['info'])
            backend = measured.get('backend')
            meta = json.loads(proof['info']) if proof else {}
            if not backend or backend!=meta.get('backend') or not meta.get('fixtures'):
                raise ValueError('Require a merged fixture suite on the same SDK and backend')
            from run_version import same_program
            same_program(measured.get('version'),meta.get('version'))
            problems = {r['sample']:r for r in self.issues(name)}
            if not problems or problems.keys()!=approvals.keys():
                raise ValueError('Review must cover exactly the outstanding cases')
            for sid,row in problems.items():
                expected,reason = approvals[sid]
                witness = db.execute("""SELECT t.sample FROM results t JOIN samples s ON s.id=t.sample
                    JOIN answers a ON a.id=t.actual JOIN baseline b ON b.sample=s.id
                    WHERE t.run=? AND s.suite=? AND s.file=? AND s.line=? AND s.col=? AND s.word=?
                    AND t.state='pass' AND t.actual=t.expected AND t.actual=b.answer AND a.value=?""",
                    (proof['id'],proof_suite,row['file'],row['line'],row['col'],row['word'],expected)).fetchone()
                if (not witness or not expected or not reason.strip() or row['actual']!=expected
                        or row['state'] not in ('pass','equivalent','review','fail')
                        or row['reason'] not in ('extra','subset','overlap','wrong','reference_conflict')):
                    raise ValueError('Unproven or missing destination for sample '+str(sid))
                db.execute('INSERT INTO reviews(run,sample,reason) VALUES(?,?,?)',(rid,sid,reason))
                db.execute('INSERT INTO review_witnesses VALUES(?,?,?,?)',(rid,sid,proof['id'],witness[0]))
            return self._merge(rid)

    def merge(self,name):
        with self.transaction():
            return self._merge(self._latest(name))

    def _merge(self,rid):
        if self.sql.execute("""SELECT 1 FROM issues i LEFT JOIN reviews j USING(run,sample)
            WHERE i.run=? AND j.sample IS NULL LIMIT 1""",(rid,)).fetchone():
            raise ValueError('Unresolved regressions. Baseline unchanged.')
        result = self._promote(rid)
        self.sql.execute("UPDATE runs SET phase='merged',merged_at=CURRENT_TIMESTAMP WHERE id=?",(rid,))
        return result

    def issues(self,name):
        return self.sql.execute('SELECT * FROM problems WHERE run_id=? ORDER BY sample',(self.run(name)['id'],))

    def counts(self):
        return {table:self.sql.execute(query,(self.suite,)).fetchone()[0] for table,query in [
            ('runs','SELECT count(*) FROM runs WHERE suite=?'),
            ('samples','SELECT count(*) FROM samples WHERE suite=?'),
            ('protected','SELECT count(*) FROM baseline b JOIN samples s ON b.sample=s.id WHERE s.suite=?'),
            ('pending_new','SELECT count(*) FROM provisional p JOIN samples s ON p.sample=s.id WHERE s.suite=? AND merged_in IS NULL'),
            ('open_cases','SELECT count(DISTINCT sample) FROM issues i JOIN runs r ON r.id=i.run WHERE r.suite=? AND fixed_by IS NULL'),
            ('open_events','SELECT count(*) FROM issues i JOIN runs r ON r.id=i.run WHERE r.suite=? AND fixed_by IS NULL')]}

    def diff(self,before,after):
        a,b = self.run(before),self.run(after)
        rows = self.sql.execute("""SELECT s.id sample,s.file,s.line,s.col,s.word,
               x.state old_state,y.state new_state,p.value old_targets,q.value new_targets,
               u.value old_reference,v.value new_reference,i.reason prior_issue
            FROM samples s LEFT JOIN results x ON x.sample=s.id AND x.run=?
            LEFT JOIN results y ON y.sample=s.id AND y.run=?
            LEFT JOIN answers p ON p.id=x.actual LEFT JOIN answers q ON q.id=y.actual
            LEFT JOIN answers u ON u.id=x.expected LEFT JOIN answers v ON v.id=y.expected
            LEFT JOIN issues i ON i.run=? AND i.sample=s.id
            WHERE s.suite=? AND (x.actual IS NOT y.actual OR x.state IS NOT y.state OR x.expected IS NOT y.expected)
            ORDER BY s.id""",(a['id'],b['id'],a['id'],self.suite))
        for r in rows:
            old,new = r['old_state'],r['new_state']
            ok = ('pass','equivalent')
            if not old:
                label = 'restored' if r['prior_issue']=='omitted' and new in ok else 'new'
            elif not new:
                label = 'omitted' if b['complete'] else 'not_sampled'
            elif new=='error':
                label = 'error'
            elif old not in ok and new in ok:
                label = 'restored' if old in ('fail','error','review') else 'verified'
            elif r['old_targets']!=r['new_targets']:
                label = difference(r['old_targets'],r['new_targets'])
            elif old in ok and new not in ok:
                label = 'lost_evidence'
            else:
                label = 'reference_changed'
            yield dict(r,change=label)
