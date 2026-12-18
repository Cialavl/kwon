"""Source coordinates for header functions seen by a manual MSVC preprocessing pass."""
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from cpp_environment import SNAPSHOT,environment,sources


MARKER = re.compile(r'^#line (\d+) "(.+)"')
FUNCTION = re.compile(r'\b__(?:stdcall|cdecl|fastcall|vectorcall)\s+([a-zA-Z_]\w*)\s*\(')


def cache_file(path,source):
    path = Path(path).absolute()
    # Use the physical source identity, preprocessor inputs and translation
    # unit contents. Never reuse a map across edits or compiler flag changes.
    data = [str(sources().get(path,path)).casefold(),repr(environment(path)),source.replace('\r\n','\n')]
    digest = sha256('\0'.join(data).encode('utf-8')).hexdigest()
    return SNAPSHOT/'headers'/(digest+'.json')


def store(path,source,output,temp):
    names = set(re.findall(r'\b([A-Za-z_]\w*)\s*\(',source))
    hits = {}
    file,number = None,0
    previous = ''
    for line in output.replace('\r','').split('\n'):
        marker = MARKER.match(line)
        if marker:
            number = int(marker[1])
            file = Path(marker[2].replace('\\\\','\\'))
            previous = ''
            continue
        if file and file!=temp and '(' in line:
            found = FUNCTION.search(previous+' '+line)
            if found and found[1] in names and found[1] in line:
                hits.setdefault(file,set()).add((found[1],number))
        previous = line.strip() if '(' not in line else ''
        number += 1
    result = {}
    for file,rows in hits.items():
        if not file.is_absolute() or file.drive.startswith('\\\\'):
            continue
        try:
            stamp = file.stat().st_mtime_ns
            lines = file.read_text(encoding='utf-8-sig',errors='replace').splitlines()
        except OSError:
            continue
        for name,line in sorted(rows):
            if not 1<=line<=len(lines):
                continue
            target = re.search(r'\b'+name+r'\b',lines[line-1])
            if target:
                col = len(lines[line-1][:target.start()].encode('utf-16-le'))//2
                result.setdefault(name,[]).append([str(file),stamp,line-1,col])
    dest = cache_file(path,source)
    dest.parent.mkdir(parents=True,exist_ok=True)
    with NamedTemporaryFile(dir=dest.parent,mode='w',encoding='utf-8',delete=False) as out:
        json.dump(result,out)
    Path(out.name).replace(dest)
    return len(result)


@lru_cache(maxsize=32)
def read(file,stamp):
    return json.loads(file.read_text(encoding='utf-8'))


def declarations(unit,name):
    if '#include' not in unit.tree.text:
        return []
    if not hasattr(unit,'header_map'):
        unit.header_map = cache_file(unit.path,unit.tree.text)
    result = []
    try:
        path = unit.header_map
        for file,stamp,row,col in read(path,path.stat().st_mtime_ns).get(name,()):
            if Path(file).stat().st_mtime_ns==stamp:
                result.append(dict(path=file,range=dict(start=dict(line=row,character=col),
                    end=dict(line=row,character=col+len(name)))))
    except (OSError,ValueError):
        return []
    return result
