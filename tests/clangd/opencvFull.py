"""Prepare and run one isolated, resumable OpenCV benchmark over Kwon's real clangd client."""
import argparse
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'mkvoc_type_probe/benchmarks'))
import opencv_built as bench
import run_version as versions

DEV = ROOT / 'build/dev'
HOME = DEV / 'native/p3/opencv'
BIN = DEV / 'native/clangd/bin/clangd-dev.exe'


def directory(label):
    if not re.fullmatch('dev-[a-z0-9_-]+', label):
        raise ValueError('Expected a dev batch label')
    folder = HOME / label
    folder.mkdir(parents=True, exist_ok=True)
    if not folder.resolve().is_relative_to(DEV.resolve()):
        raise ValueError('Output outside dev directory')
    return folder


def readonly():
    path = bench.HOME / 'results.sqlite3'
    return path.as_uri() + '?mode=ro'


def inputs(db):
    # Deliberately omit all previous answers, metadata and oracle tables.
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='identity'").fetchone():
        db.execute('ATTACH DATABASE ? AS frozen', (readonly(),))
        db.executescript("""
            BEGIN IMMEDIATE;
            CREATE TABLE identity AS SELECT snapshot,build FROM frozen.identity;
            CREATE TABLE files(id INTEGER PRIMARY KEY,path TEXT UNIQUE,sha TEXT,lines INTEGER,n INTEGER);
            INSERT INTO files SELECT id,path,sha,lines,n FROM frozen.files;
            CREATE TABLE sites(id INTEGER PRIMARY KEY,file INTEGER REFERENCES files(id),off INTEGER,
                               line INTEGER,col INTEGER,word TEXT,role TEXT,UNIQUE(file,off));
            INSERT INTO sites SELECT id,file,off,line,col,word,role FROM frozen.sites;
            CREATE TABLE runs(label TEXT,file INTEGER REFERENCES files(id),n INTEGER,seconds REAL,
                              meta TEXT,PRIMARY KEY(label,file)) WITHOUT ROWID;
            CREATE TABLE results(label TEXT,site INTEGER REFERENCES sites(id),state TEXT,targets TEXT,
                                 meta TEXT,PRIMARY KEY(label,site)) WITHOUT ROWID;
            COMMIT;
        """)
        db.execute('DETACH DATABASE frozen')


def stamp(db):
    native = BIN.parent.parent
    files = {f.relative_to(native).as_posix(): bench.sha(f) for f in native.rglob('*') if f.is_file()}
    return bench.version(db, 'kwon', save=False, backend={'service': 'clangd-dev', 'native': versions.digest(files),
                                                         'executable': files['bin/clangd-dev.exe']})


def run(label):
    folder = directory(label)
    for name in ('TEMP', 'TMP', 'TMPDIR'):
        os.environ[name] = str(DEV / 'tmp')
    (DEV / 'tmp').mkdir(exist_ok=True)
    db = sqlite3.connect(folder / 'results.sqlite3', uri=True)
    db.execute('PRAGMA journal_mode=WAL')
    db.execute('PRAGMA foreign_keys=ON')
    inputs(db)
    data = versions.cv_data(db)
    if data['snapshot'] != bench.SNAP or db.execute('SELECT count(*) FROM sites').fetchone()[0] != data['sites']:
        raise ValueError('OpenCV input mismatch')
    print('Checking source, build, coordinates and runtime', data, flush=True)
    before = stamp(db)
    with db:
        db.execute('BEGIN IMMEDIATE')
        versions.register(db, label, before)
        if db.execute('SELECT state FROM kwon_versions WHERE label=?', (label,)).fetchone()[0] == 'complete':
            raise ValueError('Use another label for a completed measurement')
    versions.finish(db, label, before, full=False)
    (folder / 'version.json').write_text(json.dumps(before, indent=2), encoding='utf8')
    print('Data', before['data_id'], 'program', before['program_id'], flush=True)
    db.close()
    subprocess.run(['node', 'tests/clangd/opencvFull.js', label], cwd=ROOT, check=True)
    db = sqlite3.connect(folder / 'results.sqlite3')
    bench.coverage(db, label)
    if db.execute('PRAGMA quick_check').fetchone() != ('ok',) or db.execute('PRAGMA foreign_key_check').fetchone():
        raise ValueError('Integrity check failed')
    if db.execute("""SELECT 1 FROM files f LEFT JOIN runs r ON r.file=f.id AND r.label=?
                     WHERE r.n IS NULL OR r.n!=f.n OR r.n!=(SELECT count(*) FROM sites WHERE file=f.id) LIMIT 1""",
                  (label,)).fetchone():
        raise ValueError('Missing file or inconsistent site count')
    versions.finish(db, label, stamp(db), full=True)
    db.close()
    print('Verified', label, flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('label')
    run(parser.parse_args().label)
