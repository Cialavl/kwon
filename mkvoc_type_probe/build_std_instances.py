"""Supplement dependent member navigation with source-checked compiler evidence."""
from collections import defaultdict
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re

from build_std_headers import PCH,MANIFEST
from cpp_clang_api import runtime
from msvc_frontend import TOOLS,SDK

SAMPLE = Path(__file__).with_name('sdk_samples')/'containers.cpp'
INDEX = PCH.with_name('instances.json')
TOKEN = re.compile(rb'[A-Za-z_]\w*')


@lru_cache(maxsize=96)
def lines(path):
    return path.read_bytes().removeprefix(b'\xef\xbb\xbf').splitlines()


def point(loc,word):
    if not loc.file:
        return
    path = Path(str(loc.file))
    if not path.is_relative_to(TOOLS) and not path.is_relative_to(SDK):
        return
    data = lines(path)[loc.line-1]
    start = loc.column-1
    tok = TOKEN.match(data,start)
    if tok and tok[0]==word.encode() and not (start and re.match(rb'\w',data[start-1:start])):
        return path,loc.line,loc.column


def witness(element,char,*,fresh=None,sample=SAMPLE,include_types=False):
    code = ('#define KWON_SDK_PREAMBLE\nusing KwonElement = '+element+';\nusing KwonChar = '+char+';\n'
            +sample.read_text(encoding='utf8'))
    args = json.loads(MANIFEST.read_bytes())['args']
    if fresh is None:
        args += ['-include-pch',str(PCH)]
    else:
        code = fresh+'\n'+code
    _,ci,idx = runtime()
    name = 'kwon-instances.cpp'
    tu = idx.parse(name,args=args,unsaved_files=[(name,code)],options=513)
    errors = [str(d) for d in tu.diagnostics if d.severity>=ci.Diagnostic.Error]
    if errors:
        raise ValueError(errors[:4])
    seeds = [n for n in tu.cursor.get_children() if n.spelling=='kwon_sdk']
    calls = [f for n in seeds for f in n.get_children() if f.spelling=='instantiate']
    if not calls:
        raise RuntimeError('Missing probe entry')
    visited = set()
    data = defaultdict(set)
    kinds = {k.value for k in (ci.CursorKind.DECL_REF_EXPR,ci.CursorKind.MEMBER_REF_EXPR)}
    if include_types:
        kinds.update(k.value for k in (ci.CursorKind.TYPE_REF,ci.CursorKind.TEMPLATE_REF,ci.CursorKind.MEMBER_REF))
    while calls:
        current = calls.pop()
        if current in visited:
            continue
        visited.add(current)
        for item in current.walk_preorder():
            if item._kind_id==ci.CursorKind.CALL_EXPR.value:
                ref = item.referenced
                if ref:
                    calls.append(ref.get_definition() or ref)
            elif item._kind_id in kinds and item.referenced:
                word = item.referenced.spelling if include_types else item.spelling
                if not word.isidentifier():
                    continue
                at = point(item.location,word)
                if at:
                    dst = point((item.referenced.get_definition() or item.referenced).location,word)
                    if dst and dst!=at:
                        data[(*at,word)].add(dst)
    return data


def common(left,right):
    # Different element and character types must independently name the
    # same unique source declaration. Never break ties by popularity.
    return {k:next(iter(v)) for k,v in left.items() if len(v)==1 and right.get(k)==v}


def prepare():
    revision = PCH.stat().st_mtime_ns
    digest = hashlib.sha256(SAMPLE.read_bytes()+Path(__file__).read_bytes()).hexdigest()
    if INDEX.exists():
        prior = json.loads(INDEX.read_bytes())
        if prior['pch']==revision and prior['digest']==digest:
            print('Reusing',INDEX)
            return
    table = common(witness('int','char'),witness('unsigned long','wchar_t'))
    files = {}
    records = [[files.setdefault(src,len(files)),l,c,word,files.setdefault(dest,len(files)),dl,dc]
               for (src,l,c,word),(dest,dl,dc) in sorted(table.items())]
    tmp = INDEX.with_suffix('.tmp.json')
    tmp.write_text(json.dumps(dict(pch=revision,digest=digest,files=list(map(str,files)),records=records)),encoding='utf8')
    tmp.replace(INDEX)
    print(len(records),'consistent instance bindings')


if __name__=='__main__':
    prepare()
