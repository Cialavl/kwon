"""Compare real F12 ranges with file-backed expansions in the local C++23 PCH."""
from functools import lru_cache
import json
from pathlib import Path

from cpp_ast import Parser
from cpp_clang_api import runtime
from cpp_environment import SNAPSHOT
from cpp_std_headers import OPTIONS,context
from msvc_frontend import TOOLS
from semantic_server import Project


@lru_cache(maxsize=32)
def rows(path):
    return path.read_text(encoding='utf-8-sig',errors='replace').split('\n')


def point(loc):
    path = Path(str(loc.file))
    prefix = rows(path)[loc.line-1].encode()[:loc.column-1].decode()
    return dict(line=loc.line-1,character=len(prefix.encode('utf-16-le'))//2)


def check(project,path):
    _,tu,revision = context(path)
    if not tu or not revision:
        raise RuntimeError('Expected a detailed standard library PCH for '+str(path))
    _,ci,_ = runtime()
    lines = rows(path)
    project.change(str(path),'\n'.join(lines),1)
    file = tu.get_file(str(path))
    a = ci.SourceLocation.from_position(tu,file,1,1)
    b = ci.SourceLocation.from_position(tu,file,len(lines),len(lines[-1].encode())+1)
    count = 0
    missing = []
    names = set()
    for token in tu.get_tokens(extent=ci.SourceRange.from_locations(a,b)):
        if token.kind.name!='IDENTIFIER':
            continue
        loc = token.location
        if not loc.file or Path(str(loc.file))!=path:
            continue
        cur = ci.Cursor.from_location(tu,loc)
        word = token.spelling
        if not cur or cur.kind.name!='MACRO_INSTANTIATION' or cur.spelling!=word:
            continue
        ref = cur.referenced
        if not ref or not ref.location.file:
            continue
        count += 1
        names.add(word)
        at = point(loc)
        result = project.request(dict(op='definition',path=str(path),version=1,
                                      line=at['line'],character=at['character']+1))
        target = Path(str(ref.location.file))
        start = point(ref.location)
        length = len(word.encode('utf-16-le'))//2
        end = dict(line=start['line'],character=start['character']+length)
        row = rows(target)[start['line']].encode('utf-16-le')
        if not (result and len(result)==1 and Path(result[0]['path'])==target
                and result[0]['range']==dict(start=start,end=end)
                and row[start['character']*2:end['character']*2].decode('utf-16-le')==word):
            missing.append(dict(word=word,position=at,expected=str(target),start=start,actual=result))
    if not count:
        raise RuntimeError('No macro expansions found in '+str(path))
    return dict(file=str(path),uses=count,names=len(names),differences=missing)


def main():
    args = json.loads(OPTIONS.read_bytes())
    vc = next(Path(a[2:]) for a in args if a.startswith('-I') and Path(a[2:]).is_relative_to(TOOLS))
    with Parser() as parser:
        project = Project(parser,'')
        report = [check(project,vc/name) for name in ('print','type_traits','yvals_core.h')]
    dest = SNAPSHOT/'voc-editor/stdlib-macros.json'
    dest.parent.mkdir(parents=True,exist_ok=True)
    dest.write_text(json.dumps(report,indent=2),encoding='utf8')
    for row in report:
        print(Path(row['file']).name,row['uses'],'uses,',len(row['differences']),'differences')
    return int(any(row['differences'] for row in report))


if __name__=='__main__':
    raise SystemExit(main())
