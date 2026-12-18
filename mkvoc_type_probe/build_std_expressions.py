"""Record SDK references whose containing expression obscures a token binding."""
from pathlib import Path
import json
from types import SimpleNamespace

from build_std_headers import HEADER,MANIFEST,PCH
from cpp_clang_api import runtime
from cpp_header_tokens import annotations

INDEX = PCH.with_name('expressions.json')


def prepare():
    from cpp_std_headers import candidates,destination
    revision = PCH.stat().st_mtime_ns
    stamp = Path(__file__).stat().st_mtime_ns
    if INDEX.is_file():
        old = json.loads(INDEX.read_bytes())
        if old['pch']==revision and old['generator']==stamp:
            print('Reusing',INDEX)
            return
    info = json.loads(MANIFEST.read_bytes())
    _,ci,index = runtime()
    tu = index.parse(str(HEADER),args=info['args'],options=1)
    errors = [str(d) for d in tu.diagnostics if d.severity>=ci.Diagnostic.Error]
    if errors:
        raise ValueError(errors[:3])
    files = {}
    records = []
    disk = SimpleNamespace(versions={})
    for p in info['inputs']:
        path = Path(p)
        rows = path.read_text(encoding='utf-8-sig',errors='replace').split('\n')
        file = tu.get_file(p)
        cursors,positions = annotations(tu,path,len(rows),len(rows[-1].encode())+1)
        for (line,column),i in positions.items():
            cur = cursors[i]
            cur._tu = tu
            try:
                if cur.kind.is_declaration() or cur.kind.is_preprocessing():
                    continue
                if cur.referenced and cur.referenced.spelling:
                    continue
                loc = ci.SourceLocation.from_position(tu,file,line,column)
                found = ci.Cursor.from_location(tu,loc)
                if not found or found.location!=loc or found.kind.is_declaration():
                    continue
                word = found.referenced.spelling if found.referenced else ''
                if not word.isidentifier() or not rows[line-1].encode()[column-1:].startswith(word.encode()):
                    continue
                dests = []
                for hit in candidates(found,word):
                    dest = destination(disk,hit,word,revision,(path,line,column))
                    if dest:
                        pos = dest['range']['start']
                        f = files.setdefault(dest['path'],len(files))
                        dests.append((f,pos['line'],pos['character']))
                if dests:
                    records.append([files.setdefault(p,len(files)),line,column,word,sorted(set(dests))])
            except ValueError:
                # The older Python bindings may not know a newer cursor kind.
                continue
    tmp = INDEX.with_suffix('.tmp.json')
    tmp.write_text(json.dumps(dict(pch=revision,generator=stamp,files=list(files),records=records)),encoding='utf8')
    tmp.replace(INDEX)
    print('Recovered',len(records),'expression bindings')


if __name__=='__main__':
    prepare()
