"""Extract physical reference evidence from the local MSVC v3 extended SBR stream."""
from collections import defaultdict,Counter
from functools import lru_cache
from pathlib import Path
import re
import struct

U16 = struct.Struct('<H')
TOKEN = re.compile(rb'(?:\?\$?)?([a-zA-Z_]\w*)(?:@|$)')


def decode(file):
    data = file.read_bytes()
    if data[:5]!=b'\0\3\0\7\0':
        raise ValueError(f'Unsupported SBR header in {file}')
    i = data.index(0,5)+1
    stack = []
    path = None
    line = 0
    files = {}
    definitions = defaultdict(set)
    references = []
    while i<len(data):
        op = data[i]
        tag = op & 63
        size = 3 if op & 64 else 2
        i += 1
        if tag==1:
            j = data.index(0,i)
            raw = data[i:j]
            if raw not in files:
                files[raw] = Path(raw.decode('mbcs'))
            stack.append(path)
            path = files[raw]
            i = j+1
        elif tag==10:
            path = stack.pop()
        elif tag==2:
            line = U16.unpack_from(data,i)[0]
            i += 2
        elif tag==3:
            kind = data[i]
            flags = U16.unpack_from(data,i+1)[0]
            i += 3
            ident = int.from_bytes(data[i:i+size],'little')
            i += size
            j = data.index(0,i)
            word = TOKEN.match(data,i,j)
            if word and path and line:
                definitions[ident].add((path,line-1,word[1].decode(),kind,flags))
            i = j+1
        elif tag in (4,5,11,12,13):
            if tag in (4,5,12) and path and line:
                references.append((path,line-1,int.from_bytes(data[i:i+size],'little')))
            i += size+(tag==12)
        elif tag==26:
            i += 4
        elif tag not in (8,9):
            raise ValueError(f'Unknown SBR record {op:#x} at {i-1}')
    # MSVC can leave the final template instantiation's module open even
    # after successful /c and /Zs. Each individual record must end in bounds.
    if i!=len(data):
        raise ValueError('Truncated SBR stream')
    return definitions,references


@lru_cache(maxsize=512)
def lines(path):
    return path.read_bytes().removeprefix(b'\xef\xbb\xbf').split(b'\n')


@lru_cache(maxsize=8192)
def words(word):
    return re.compile(rb'\b'+re.escape(word.encode())+rb'\b')


@lru_cache(maxsize=250000)
def columns(path,line,word):
    data = lines(path)
    if not 0<=line<len(data):
        return ()
    row = data[line].split(b'//',1)[0]
    return tuple(len(row[:m.start()].decode('utf-8','replace').encode('utf-16-le'))//2
                 for m in words(word).finditer(row))


@lru_cache(maxsize=125000)
def declaration(path,line,word,kind):
    cols = columns(path,line,word)
    if cols and kind in (1,16):
        row = lines(path)[line]
        # SBR sometimes assigns the first intrinsic call the role of a
        # definition. An operand of return is not a function declaration.
        if word.startswith('__builtin_') and re.match(rb'\s*(?:co_)?return\b',row):
            return
        # MSVC may report the last line of a signature. A same-named
        # operation inside its exception specification is a use.
        if re.match(rb'\s*(?:noexcept|requires)\b',row):
            if line and len(columns(path,line-1,word))==1:
                previous = lines(path)[line-1].split(b'//',1)[0]
                if re.search(rb'\b'+re.escape(word.encode())+rb'\s*\([^;{}]*\)\s*$',previous):
                    return path,line-1,columns(path,line-1,word)[0]
            return
    if len(cols)==1:
        return path,line,cols[0]
    if cols or kind not in (1,16) or not 0<=line<len(lines(path)):
        return
    # A method SBR can point to the closing parenthesis. Only walk back
    # through an unfinished parameter list, never through an earlier body.
    data = lines(path)
    for j in range(line-1,max(-1,line-12),-1):
        prefix = data[j].split(b'//',1)[0]
        if any(ch in prefix for ch in (b'{',b'}',b';')):
            break
        match = re.search(rb'\b'+re.escape(word.encode())+rb'\s*\(',prefix)
        if match:
            text = b' '.join(row.split(b'//',1)[0] for row in data[j:line])
            tail = text[match.end():]
            if tail.count(b')')<=tail.count(b'(') and len(columns(path,j,word))==1:
                return path,j,columns(path,j,word)[0]
            break


def links(file,allowed):
    defs,refs = decode(file)
    seen = defaultdict(set)
    counts = Counter()
    for p,l,num in refs:
        if p not in allowed:
            continue
        choices = defs.get(num,())
        if not choices:
            continue
        spellings = {d[2] for d in choices}
        if len(spellings)!=1:
            counts['conflicting_names'] += 1
            continue
        w = next(iter(spellings))
        cols = columns(p,l,w)
        if len(cols)!=1:
            counts['ambiguous_origin' if cols else 'other_origin'] += 1
            continue
        site = p,l,cols[0],w
        points = set()
        for j,a,_,kind,flags in choices:
            if j not in allowed:
                continue
            decl = declaration(j,a,w,kind)
            if decl:
                points.add(decl)
        if len(points)!=1 or site[:3] in points:
            counts['ambiguous_destination'] += 1
            continue
        seen[site].update(points)
        counts['bound'] += 1
    return seen,counts
