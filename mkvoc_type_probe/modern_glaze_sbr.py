"""Supplemental MSVC evidence for SBRs rejected by the ordinary strict reader."""
from collections import defaultdict
from pathlib import Path
from modern_glaze import BASE,ROOT,FILES,read,write,prepare
from modern_sbr import NAME,anchors


def explicit_records(data):
    # Use only closed frames after an explicit file and line pair. Never infer
    # the current owner from the stack after a return to a parent file.
    if not data.startswith(b'\x00\x03\x00\x07\x00'):
        raise ValueError('unsupported SBR version or column encoding')
    pos = data.index(0,5)+1
    stack,decls,refs,names = [],[],set(),{}
    owner,line = None,0
    while pos<len(data):
        code = data[pos]
        kind,width = code&63,2+(code>>6)
        pos += 1
        if kind==1:
            stop = data.index(0,pos)
            raw = data[pos:stop]
            if raw not in names:
                path = Path(raw.decode('utf8','replace'))
                names[raw] = path.relative_to(ROOT).as_posix() if path.is_relative_to(ROOT) else None
            owner,line = names[raw],0
            stack.append(pos)
            pos = stop+1
        elif kind==10:
            stack.pop()
            owner,line = None,0
        elif kind==2:
            line = data[pos]+(data[pos+1]<<8)
            pos += 2
        elif kind==3:
            ident = pos+3
            stop = data.index(0,ident+width)
            if owner and line:
                match = NAME.match(data[ident+width:stop])
                if match:
                    name = match[1].decode()
                    if (line,name) in anchors(owner,ROOT):
                        key = int.from_bytes(data[ident:ident+width],'little')
                        gen = data[pos]==4 and data[ident+width:ident+width+2]==b'?$'
                        decls.append((stack[-1],key,owner,line,name,data[pos],gen))
            pos = stop+1
        elif kind in (4,5,11,12,13):
            if kind in (4,5) and owner and line:
                refs.add((stack[-1],owner,line,int.from_bytes(data[pos:pos+width],'little')))
            pos += width+int(kind==12)
        elif kind not in (8,9):
            raise ValueError(f'unknown record {code} at {pos-1}')
    if pos!=len(data):
        raise ValueError('incomplete record')
    drop = set(stack)
    definitions = defaultdict(set)
    for frame,key,file,line,name,kind,gen in decls:
        if frame not in drop:
            definitions[key].add((file,line,name,kind,gen))
    rows = set()
    for frame,file,line,key in refs:
        if frame in drop:
            continue
        for target,at,name,kind,gen in definitions.get(key,()):
            if file==target:
                continue
            src = anchors(file,ROOT).get((line,name),())
            dst = anchors(target,ROOT).get((at,name),())
            if len(src)==len(dst)==1:
                rows.add((file,line,src[0],name,target,at,dst[0],kind,gen))
    return dict(incompleteFrames=stack,rows=sorted(rows))


def collect(path):
    out = BASE/path.stem
    if read(out/'msvc.json')['status']:
        raise ValueError(path)
    result = explicit_records((out/'msvc.sbr').read_bytes())
    write(out/'explicit.json',result)
    print(path.stem,len(result['incompleteFrames']),len(result['rows']),flush=True)


if __name__=='__main__':
    prepare()
    for file in FILES:
        collect(file)
