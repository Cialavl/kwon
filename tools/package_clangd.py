"""Package the production Kwon extension with its own clangd."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'mkvoc_type_probe'))
import run_version as version

EXT = ROOT / 'mkvoc_type_probe/vscode'
OUT = ROOT / 'build/mkvoc_type_probe/vscode'
THIRD = ROOT / 'third_party'


def package(llvm):
    OUT.mkdir(parents=True, exist_ok=True)
    spec = json.loads((THIRD/'lock.json').read_bytes())['llvm-project']
    checkout = THIRD/'llvm-project'
    git = ['git', '-C', str(checkout)]
    if subprocess.check_output([*git, 'rev-parse', 'HEAD']).decode().strip() != spec['commit']:
        raise ValueError('Unexpected LLVM checkout')
    for patch in spec['patches']:
        source = THIRD/patch['path']
        if version.file_id(source) != patch['sha256']:
            raise ValueError('Unexpected LLVM patch')
        subprocess.run([*git, 'apply', '--reverse', '--check', str(source)], check=True)
    cache = (llvm/'CMakeCache.txt').read_text(encoding='utf-8').splitlines()
    library = Path(next(x.split('=', 1)[1] for x in cache if x.startswith('zstd_LIBRARY:'))).parents[1]
    zstd = library/'bin/zstd.dll'
    meta = json.loads(next((library.parent/'conda-meta').glob('zstd-*.json')).read_bytes())
    license_file = Path(meta['extracted_package_dir'])/'info/licenses/LICENSE'
    if not (llvm/'bin/zstd.dll').exists() or version.file_id(zstd) != version.file_id(llvm/'bin/zstd.dll'):
        shutil.copy2(zstd, llvm/'bin/zstd.dll')
    identity = version.snapshot(save=True)
    artifact = OUT/f"kwon-cpp-ifc-{identity['extension']}.vsix"
    with TemporaryDirectory(dir=ROOT/'build/native', prefix='vsix-') as temp:
        stage = Path(temp)
        shutil.copytree(EXT, stage, dirs_exist_ok=True)
        native = stage/'native'
        (native/'bin').mkdir(parents=True)
        for file in ('clangd.exe', 'zstd.dll'):
            shutil.copy2(llvm/'bin'/file, native/'bin'/file)
        shutil.copytree(llvm/'lib/clang/23/include', native/'lib/clang/23/include')
        for td in ('Builtins.td', 'BuiltinsBase.td'):
            source = llvm/'lib/clang/23/share/clang/Basic'/td
            target = native/source.relative_to(llvm)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
        for filename, digest in spec['licenses'].items():
            if version.file_id(checkout/filename) != digest:
                raise ValueError('License changed: '+filename)
            shutil.copy2(checkout/filename, native/(filename.split('/')[0]+'-LICENSE.txt'))
        shutil.copy2(license_file, native/'zstd-LICENSE.txt')
        (native/'build.json').write_text(json.dumps(dict(**identity, channel='release', llvm=spec['commit'],
            patches=spec['patches'], zstd=meta['version'], clangd=version.file_id(native/'bin/clangd.exe')),
            indent=2)+'\n', encoding='utf-8')
        subprocess.run(['node', str(OUT/'node_modules/@vscode/vsce/vsce'), 'package', '--no-dependencies',
                        '--no-rewrite-relative-links', '--allow-missing-repository', '--skip-license',
                        '--out', str(artifact)], cwd=stage, check=True)
        payload = {item.relative_to(stage).as_posix():version.file_id(item)
                   for item in native.rglob('*') if item.is_file()}
        with ZipFile(artifact) as archive:
            for item in stage.rglob('*'):
                name = item.relative_to(stage).as_posix()
                if name == 'README.md':
                    name = 'readme.md'  # vsce normalizes the marketplace readme.
                if item.is_file() and archive.read('extension/'+name) != item.read_bytes():
                    raise ValueError('Packaged file differs: '+str(item))
        digest = version.file_id(artifact)
        directory = ROOT/'build/versions/native'
        directory.mkdir(exist_ok=True)
        (directory/(digest+'.json')).write_text(json.dumps(
            dict(source=identity['source'], files=payload), indent=2), encoding='utf-8')
        print(artifact, digest, identity)


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('llvm', type=Path)
    args = cli.parse_args()
    package(args.llvm.resolve())
