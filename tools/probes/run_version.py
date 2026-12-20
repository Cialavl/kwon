"""Measurement identity. No test answers or database lookups in the editor."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import NamedTemporaryFile
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[2]
FORMAT = 1
# The older paths are part of the installed extension's ABI. Never hash
# unrelated build outputs, reports, docs, or local IDE settings as source.
TREES = ('extension', 'mkui_type_probe', 'mkvoc_type_probe', 'src', 'tests', 'tools', 'cmake', 'docs/third_party/patches')
SUFFIXES = {'.py', '.js', '.cjs', '.mjs', '.ts', '.cpp', '.cc', '.c', '.cxx', '.ixx',
            '.cppm', '.h', '.hxx', '.hpp', '.inc', '.cmake', '.ps1', '.json',
            '.csv', '.txt', '.html', '.patch', '.diff', '.def', '.in', '.ipp', '.tpp'}
SKIP = {'.git', '.vs', 'out', 'build', 'node_modules', '__pycache__'}


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()


def digest(value):
    return hashlib.sha256(encoded(value)).hexdigest()


def file_id(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def source_paths(root):
    for name in ('CMakeLists.txt', 'CMakePresets.json', 'VERSION', 'docs/third_party/lock.json'):
        if (root / name).is_file():
            yield root / name
    for name in TREES:
        base = root / name
        if not base.exists():
            continue
        for folder, dirs, files in os.walk(base, onerror=raise_error):
            parent = Path(folder)
            if parent.is_symlink() or parent.is_junction():
                raise ValueError('Linked source folder: ' + str(parent))
            dirs[:] = [d for d in dirs if d not in SKIP]
            for d in dirs:
                if (parent/d).is_symlink() or (parent/d).is_junction():
                    raise ValueError('Linked source folder: ' + str(parent/d))
            for filename in files:
                path = parent / filename
                if path.suffix.lower() not in SUFFIXES:
                    continue
                if filename.endswith('evidence.json') or filename == 'ast_sample.json':
                    continue
                yield path


def raise_error(error):
    raise error


def snapshot(root=ROOT, save=False):
    """Hash bytes and relative names even before the first Git commit."""
    root = Path(root).resolve()
    parts = {}
    for path in source_paths(root):
        if path.is_symlink() or not path.resolve().is_relative_to(root):
            raise ValueError('Linked source file: ' + str(path))
        parts[path.relative_to(root).as_posix()] = path.read_bytes()
    manifest = {name: hashlib.sha256(data).hexdigest() for name, data in parts.items()}
    code = digest(manifest)
    package = json.loads(parts['extension/package.json'])
    if save:
        archive = root / 'build/versions/sources' / (code + '.zip')
        if not archive.resolve().is_relative_to(root):
            raise ValueError('Archive path outside workspace')
        archive.parent.mkdir(parents=True, exist_ok=True)
        if not archive.exists():
            # Atomically publish only a completed archive. Concurrent identical
            # snapshots may share a file; no mutable "latest" link.
            with NamedTemporaryFile(dir=archive.parent, delete=False) as temp:
                temp_path = Path(temp.name)
            try:
                with ZipFile(temp_path, 'w', compression=ZIP_DEFLATED) as z:
                    for name in sorted(parts):
                        z.writestr(name, parts[name])
                    z.writestr('MANIFEST.json', encoded(manifest))
                try:
                    os.link(temp_path, archive)
                except FileExistsError:
                    pass
            finally:
                temp_path.unlink(missing_ok=True)
        with ZipFile(archive) as z:
            if json.loads(z.read('MANIFEST.json')) != manifest or any(
                    hashlib.sha256(z.read(k)).hexdigest() != v for k, v in manifest.items()):
                raise ValueError('Source archive mismatch: ' + str(archive))
    return dict(source=code, extension=package['version'], files=len(parts))


def git_head(root):
    if not (root / '.git').exists() or not shutil.which('git'):
        return None
    result = subprocess.run(['git', '-C', str(root), 'rev-parse', '--verify', 'HEAD'],
                            capture_output=True, text=True)
    return result.stdout.strip() if result.returncode == 0 else None


def runtime(root):
    """Hash the executable inputs used by this checkout, not a similarly named VSIX."""
    cache = root / 'build/mkvoc_type_probe'
    node = shutil.which('node.exe') or shutil.which('node')
    paths = {
        'python': Path(sys.executable),
        'node': Path(node) if node else None,
        'wasm': cache / 'ast/node_modules/cxx-frontend/dist/wasm/cxx-js.wasm',
        'worker_js': cache / 'ast/node_modules/cxx-frontend/dist/cjs/index.cjs',
        'clang': cache / 'voc-f12/llvm23/Library/bin/libclang-13.dll',
    }
    for folder, pattern in [('ast/grammars','*/_binding*.pyd'),
                            ('voc-f12/llvm18','*.data/platlib/clang/cindex.py')]:
        for path in (cache / folder).glob(pattern):
            paths[path.relative_to(cache).as_posix()] = path
    return {key: file_id(f) if f and f.is_file() else None for key, f in paths.items()}


def measurement(suite, data, *, engine='kwon-python', backend=None, root=ROOT, save=True):
    code = snapshot(root, save=save)
    program = dict(**code, engine=engine, backend=backend, runtime=runtime(root))
    return dict(schema=FORMAT, suite=suite, data=data, data_id=digest([FORMAT, suite, data]),
                program=program, program_id=digest(program), git_head=git_head(root))


def validate(stamp):
    if (stamp['schema'] != FORMAT or stamp['program_id'] != digest(stamp['program'])
            or stamp['data_id'] != digest([FORMAT, stamp['suite'], stamp['data']])):
        raise ValueError('Invalid or inconsistent measurement metadata')


def for_suite(stamp, suite):
    """Name the actual regression suite when importing a full STL run."""
    validate(stamp)
    return dict(stamp, suite=suite, data_id=digest([FORMAT, suite, stamp['data']]))


def same_run(before, after):
    validate(before)
    validate(after)
    if before['data_id'] != after['data_id'] or before['program_id'] != after['program_id']:
        raise ValueError('Data, configuration or program changed. Use a fresh run name.')


def comparable(left, right):
    """Different programs are expected. Require the same inputs and test protocol."""
    validate(left)
    validate(right)
    if left['data_id'] != right['data_id']:
        raise ValueError('Different data, configuration, suite or scope. Do not compare as a regression.')


def same_program(left, right):
    """STL fixture and main suites have different data but must run the same program."""
    if left is None and right is None:
        return  # Preserve historical reports without assigning any new identity.
    if left is None or right is None:
        raise ValueError('Cannot combine historical and versioned evidence')
    validate(left)
    validate(right)
    if left['program_id'] != right['program_id']:
        raise ValueError('Evidence was measured by another program')


def cv_data(db):
    row = db.execute('SELECT snapshot,build FROM identity').fetchone()
    if not row or not all(row):
        raise ValueError('Missing OpenCV dataset identity')
    # The build copy may contain extra generated source files beyond the original lock.
    files = list(db.execute('SELECT id,path,sha,n FROM files ORDER BY id'))
    return dict(snapshot=row[0], build=row[1], files=len(files), inputs=digest(files),
                sites=sum(f[3] for f in files))


def register(db, label, stamp, *, resume=False):
    """Called inside an explicit transaction before the first result is written."""
    validate(stamp)
    if not db.in_transaction:
        raise ValueError('Version registration requires a transaction')
    db.execute("""CREATE TABLE IF NOT EXISTS kwon_versions(
        label TEXT PRIMARY KEY, version TEXT NOT NULL,
        state TEXT NOT NULL CHECK(state IN ('started','partial','complete')),
        created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
    old = db.execute('SELECT version FROM kwon_versions WHERE label=?', (label,)).fetchone()
    if old:
        same_run(json.loads(old[0]), stamp)
    elif resume:
        raise ValueError('Historical run has no program snapshot. Use a new label.')
    else:
        db.execute("INSERT INTO kwon_versions(label,version,state) VALUES(?,?,'started')",
                   (label, encoded(stamp).decode()))


def finish(db, label, stamp, *, full):
    with db:
        row = db.execute('SELECT version FROM kwon_versions WHERE label=?', (label,)).fetchone()
        if not row:
            raise ValueError('Unregistered run')
        same_run(json.loads(row[0]), stamp)
        db.execute("UPDATE kwon_versions SET state=? WHERE label=? AND state!='complete'",
                   ('complete' if full else 'partial', label))
