"""Copy only the dependencies of the three selected translation units. No build commands."""
import json
import os
import re
import shutil
from pathlib import Path
from hashlib import sha256

CODE = Path(os.environ.get('VOC_CODE_ROOT', str(Path.home() / 'Desktop' / 'mkvoc' / 'code')))
BUILD = CODE.parent / 'build/voc-ninja'
DEST = Path(__file__).resolve().parents[1] / 'build/mkvoc_type_probe'
OBJECTS = {
    'main': 'app/CMakeFiles/voc.dir/gui/windows/main_window.cpp.obj',
    'settings': 'app/CMakeFiles/voc.dir/gui/pages/system/settings/pages_settings.cpp.obj',
    'conversion': 'backend/workflows/conversion/CMakeFiles/voc_conversion.dir/file/rvc_conversion.cpp.obj',
}
TEXTS = [
    'app/gui/windows/main_layout.ixx', 'app/gui/windows/main_window.ixx',
    'app/gui/windows/main_window.cpp', 'app/gui/pages/system/settings/page.ixx',
    'app/gui/pages/system/settings/pages_settings.cpp', 'app/gui/components/components_api.ixx',
    'backend/workflows/workflows_api.ixx', 'backend/workflows/conversion/file/rvc_conversion.cpp',
    'backend/inference/service/inference/rvc/rvc_api.ixx', 'backend/tasks/tasks.ixx',
]


def capture():
    DEST.mkdir(parents=True, exist_ok=False)
    (DEST / 'ifc').mkdir()
    (DEST / 'src').mkdir()
    links = {}
    files = {}
    def copy(p, dst):
        shutil.copyfile(p, DEST / dst)
        digest = sha256((DEST / dst).read_bytes()).hexdigest()
        if sha256(p.read_bytes()).hexdigest() != digest:
            raise ValueError('Changed while reading: ' + str(p))
        files[dst] = {'original': str(p), 'sha256': digest, 'bytes': p.stat().st_size}
    for name, rel in OBJECTS.items():
        copy(BUILD / rel, name + '.obj')
        copy(BUILD / (rel + '.modmap'), name + '.modmap')
        data = (DEST / (name + '.modmap')).read_text()
        for mod, path in re.findall(r'-reference "([^=]+)=([^"]+)"', data):
            artifact = (BUILD / path).resolve()
            if not artifact.is_relative_to(BUILD) or not re.fullmatch(r'[\w.:_-]+', mod):
                raise ValueError(mod)
            disk = 'ifc/' + mod.replace(':', '-') + '.ifc'
            if disk not in files:
                copy(artifact, disk)
            elif files[disk]['original'] != str(artifact):
                if sha256(artifact.read_bytes()).hexdigest() != files[disk]['sha256']:
                    raise ValueError('Same module with different versions: ' + mod)
            links.setdefault(name, {})[mod] = disk
    for src in TEXTS:
        copy(CODE / src, 'llvm/' + Path(src).name)
    # Physical lines, excluding build trees, tests, resource and tool directories.
    scope = {}
    for d in ('app', 'backend'):
        paths = [p for p in (CODE / d).rglob('*') if p.suffix in ('.cpp', '.ixx', '.cppm', '.h', '.hpp', '.inl', '.cxx')]
        scope[d] = {'files':len(paths), 'physical_lines':sum(len(p.read_bytes().splitlines()) for p in paths),
                    'ixx':sum(p.suffix == '.ixx' for p in paths)}
    info = dict(files=files, references=links, scope=scope)
    (DEST / 'inputs.json').write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding='utf-8')
    print(scope, {k:len(v) for k,v in links.items()}, 'union', len(set().union(*links.values())),
          'total bytes', sum(f['bytes'] for f in files.values()))


if __name__ == '__main__':
    capture()
