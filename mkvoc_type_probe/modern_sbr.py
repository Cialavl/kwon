"""Read line-oriented MSVC /FR SBR 3.0 records and recover unique source anchors."""
from collections import defaultdict,Counter
from functools import lru_cache
import json
from pathlib import Path
import re

from cpp23_syntax import LEX
from modern_frontends import STD,directory,selected

NAME = re.compile(rb'^(?:\?\?\$|\?\$|\?)?([A-Za-z_]\w*)(?:@|$)')


@lru_cache(maxsize=256)
def anchors(file,root=STD):
    rows = defaultdict(list)
    text = (root/file).read_text(encoding='utf-8-sig')
    line,last = 1,0
    for m in LEX.finditer(text):
        line += text.count('\n',last,m.start())
        last = m.start()
        if m[0].isidentifier():
            start = text.rfind('\n',0,last)+1
            col = 1+len(text[start:last].encode('utf-16-le'))//2
            rows[line,m[0]].append(col)
    return rows


def decode(data,path,*,root=STD,headers=False):
    if not data.startswith(b'\x00\x03\x00\x07\x00'):
        raise ValueError('unsupported SBR version or column encoding')
    pos = data.index(0,5)+1
    stack,decls,refs = [],defaultdict(set),set()
    owner,line = None,0
    main = path.relative_to(root).as_posix()
    names = {}
    while pos<len(data):
        code = data[pos]
        kind,width = code&0x3f,2+(code>>6)
        pos += 1
        if kind==1:
            stop = data.index(0,pos)
            raw = data[pos:stop]
            if raw not in names:
                p = Path(raw.decode('utf8','replace'))
                names[raw] = p.relative_to(root).as_posix() if p.is_relative_to(root) else None
            stack.append((owner,line))
            owner,line = names[raw],0
            pos = stop+1
        elif kind==10:
            owner,line = stack.pop()
        elif kind==2:
            line = data[pos]+(data[pos+1]<<8)
            pos += 2
        elif kind==3:
            ident = pos+3
            stop = data.index(0,ident+width)
            if owner and line:
                m = NAME.match(data[ident+width:stop])
                if m:
                    name = m[1].decode()
                    if (line,name) in anchors(owner,root):
                        ordinal = int.from_bytes(data[ident:ident+width],'little')
                        # A variable template specialization can be recorded
                        # at its point of instantiation, even inside a call.
                        generated = data[pos]==4 and data[ident+width:ident+width+2]==b'?$'
                        decls[ordinal].add((owner,line,name,data[pos],generated))
            pos = stop+1
        elif kind in (4,5,11,12,13):
            if kind in (4,5) and owner and (headers or owner==main) and line:
                ordinal = int.from_bytes(data[pos:pos+width],'little')
                refs.add((owner,line,ordinal) if headers else (line,ordinal))
            pos += width+int(kind==12)
        elif kind not in (8,9):
            raise ValueError(f'unsupported SBR record {code:#x} at {pos-1}')
    if stack or pos!=len(data):
        raise ValueError('unbalanced SBR file')
    return main,decls,refs


def resolve(data,path):
    main,decls,refs = decode(data,path)
    groups = defaultdict(set)
    counts = Counter()
    source = anchors(main)
    for line,ordinal in refs:
        if not decls.get(ordinal):
            counts['no_project_target'] += 1
        for target,at,name,kind,generated in decls.get(ordinal,()):
            if target==main and at==line:
                counts['same_line'] += 1
                continue
            sites = source.get((line,name),())
            places = anchors(target)[at,name]
            if len(sites)!=1 or len(places)!=1:
                counts['column_not_unique' if sites else 'no_source_token'] += 1
                continue
            groups[line,sites[0],name].add((target,at,places[0],kind,generated))
    rows = [[*site,sorted(choices)] for site,choices in sorted(groups.items())]
    return dict(rows=rows,counts=dict(counts))


def analyze(path,*,out=None):
    out = out or directory(path)
    meta = json.loads((out/'msvc.json').read_bytes())
    if meta['status']!=0:
        result = dict(rows=[],error='MSVC rejected source')
    else:
        try:
            result = resolve((out/'msvc.sbr').read_bytes(),path)
        except ValueError as exc:
            result = dict(rows=[],error=str(exc))
    (out/'sbr.json').write_text(json.dumps(result),encoding='utf8')
    return result


if __name__=='__main__':
    for path in selected():
        result = analyze(path)
        print(path.parent.name,len(result['rows']),flush=True)
