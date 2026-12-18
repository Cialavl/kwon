"""Read-only cross-suite measurement inventory. Does not promote any baseline."""
import argparse
from contextlib import contextmanager
import json
from pathlib import Path
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'mkvoc_type_probe'))
import run_version as ver

STL = ROOT / 'build/mkvoc_type_probe/f12-history/verified.sqlite3'
OPENCV = ROOT / 'build/opencv-5.1.0/f12'


@contextmanager
def readonly(path):
    # immutable=1 prevents even a read from creating -shm or -wal sidecars.
    # Refuse a live writer rather than silently ignoring uncheckpointed data.
    def revision():
        for suffix in ('-wal', '-journal'):
            extra = Path(str(path) + suffix)
            if extra.exists() and extra.stat().st_size:
                raise ValueError('Database has pending writes. Read after the writer closes: ' + str(path))
        stat = path.stat()
        return stat.st_size, stat.st_mtime_ns
    before = revision()
    db = sqlite3.connect(path.resolve().as_uri() + '?mode=ro&immutable=1', uri=True)
    try:
        yield db
        if before != revision():
            raise ValueError('Database changed during read: ' + str(path))
    finally:
        db.close()


def tables(db):
    return {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def versions(db):
    if 'kwon_versions' not in tables(db):
        return {}
    records = {}
    for label, raw, state, created in db.execute('SELECT label,version,state,created FROM kwon_versions'):
        stamp = json.loads(raw)
        ver.validate(stamp)
        records[label] = stamp, state, created
    return records


def entry(suite, label, stamp, state, created, **fields):
    if stamp:
        ver.validate(stamp)
        if stamp['suite'] != suite:
            raise ValueError('Measurement assigned to a different suite: ' + label)
    provenance='measured' if stamp else ('mixed' if fields.get('portions') else 'legacy')
    return dict(suite=suite, label=label, version=stamp, state=state,
                created=created, provenance=provenance, **fields)


def read_stl(path):
    with readonly(path) as db:
        for suite, name, state, complete, created, info, context, result in db.execute("""
                SELECT r.suite,r.name,r.phase,r.complete,r.created,r.info,s.context,r.digest
                FROM runs r JOIN suites s ON r.suite=s.name
                WHERE r.suite LIKE 'msvc-stl-%' ORDER BY r.id"""):
            meta = json.loads(info)
            stamp = meta.get('version')
            yield entry(suite, name, stamp, 'complete' if complete else 'partial', created,
                        phase=state, result=result, sdk=json.loads(context).get('sdk'),
                        portions=meta.get('partial_versions'),error=meta.get('error'),
                        backend=meta.get('backend'), reference=meta.get('reference') or meta.get('fixtures'))


def read_f12(path):
    with readonly(path) as db:
        stamps = versions(db)
        context = db.execute('SELECT snapshot,build FROM identity').fetchone()
        for name, engine, backend, started in db.execute('SELECT * FROM passes ORDER BY started,label'):
            stamp, state, _ = stamps.get(name, (None, 'unknown', None))
            yield entry('opencv-f12', name, stamp, state, started, engine=engine,
                        backend=backend, snapshot=context[0], build=context[1])


def read_fast(path):
    with readonly(path) as db:
        names = tables(db)
        columns = {r[1] for r in db.execute('PRAGMA table_info(files)')}
        if 'files' not in names or not {'remaining','symbols','adaptations','notes','role'} <= columns:
            return
        stamps = versions(db)
        if stamps and set(stamps) != {path.stem}:
            raise ValueError('Unexpected batch name: ' + str(path))
        stamp, state, created = stamps.get(path.stem, (None, 'unknown', None))
        yield entry('opencv-fast', path.stem, stamp, state, created, file=path.name)


def inventory(suite=None, stl=STL, opencv=OPENCV):
    if stl.exists() and (not suite or suite.startswith('msvc-stl-')):
        for row in read_stl(stl):
            if not suite or row['suite'] == suite:
                yield row
    f12 = opencv / 'results.sqlite3'
    if f12.exists() and suite in (None, 'opencv-f12'):
        yield from read_f12(f12)
    if suite in (None, 'opencv-fast'):
        for path in sorted(opencv.glob('*.sqlite3')):
            if path != f12:
                yield from read_fast(path)


def select(rows, name):
    found = [row for row in rows if row['label'] == name]
    if len(found) != 1:
        raise ValueError('Expected one batch: ' + name)
    return found[0]


def compare(left, right):
    for row in (left, right):
        if not row['version']:
            raise ValueError('Historical measurement lacks a full version stamp: ' + row['label'])
        if row['state'] != 'complete':
            raise ValueError('Run is not a completed full scan: ' + row['label'])
        if row.get('engine') == 'llvm':
            raise ValueError('LLVM reference passes are not Kwon regression candidates')
    a, b = left['version'], right['version']
    ver.comparable(a, b)
    return dict(compatible_inputs=True, data=a['data_id'], before=a['program_id'],
                after=b['program_id'], same_program=a['program_id']==b['program_id'],
                scope='metadata only; use the suite for point-by-point comparison')


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cmd = cli.add_subparsers(dest='action', required=True)
    cmd.add_parser('current', help='Read the current source identity')
    cmd.add_parser('snapshot', help='Archive the exact working sources under build/versions')
    report = cmd.add_parser('list')
    report.add_argument('--suite')
    report.add_argument('--json', action='store_true')
    for command in ('show', 'compare'):
        p = cmd.add_parser(command)
        p.add_argument('suite')
        p.add_argument('label')
        if command == 'compare':
            p.add_argument('other')
    args = cli.parse_args()
    if args.action in ('current', 'snapshot'):
        result = ver.snapshot(save=args.action == 'snapshot')
        result['git_head'] = ver.git_head(ROOT)
    else:
        rows = list(inventory(args.suite))
        if args.action == 'list':
            if not args.json:
                print('suite\tlabel\tstate\tprogram\tdata\tlegacy backend')
                for row in rows:
                    v = row['version'] or {}
                    print(row['suite'], row['label'], row['state'] if v else row['provenance'],
                          v.get('program_id','-')[:12], v.get('data_id','-')[:12],
                          (row.get('backend') or '-')[:12] if not v else '-', sep='\t')
                return
            result = rows
        else:
            result = select(rows, args.label)
            if args.action == 'compare':
                result = compare(result, select(rows, args.other))
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, KeyError, sqlite3.Error) as exc:
        sys.exit(str(exc))
