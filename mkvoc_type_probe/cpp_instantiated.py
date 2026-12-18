"""Resolve reference IDs in the complete instantiated tree emitted by the SDK compiler."""
from collections import defaultdict
from functools import lru_cache
from pathlib import Path
import re


# The text printer abbreviates consecutive files and lines. Consume locations
# on every node, including intervening types and statements. Never resolve
# an entity by a name search when the referenced declaration ID is missing.
LOCATION = re.compile(rb'(?:\bcol:(\d+)|\bline:(\d+):(\d+)|([a-zA-Z]:[\\/][^<>:\r\n]*):(\d+):(\d+))')
MEMBER = re.compile(rb'(?:\.|->)([A-Za-z_]\w*) (0x[\da-fA-F]+)\b')
REFERENCE = re.compile(rb"\b(?:Function|Field|CXXMethod|Var|EnumConstant|NonTypeTemplateParm) (0x[\da-fA-F]+) '([A-Za-z_]\w*)'")
DECL = re.compile(rb'\b(?:Field|Function|CXXMethod|Var|EnumConstant|NonTypeTemplateParm)Decl (0x[\da-fA-F]+) ')
NAME = re.compile(rb'[A-Za-z_]\w*')


@lru_cache(maxsize=320)
def source(path):
    return path.read_bytes().removeprefix(b'\xef\xbb\xbf').split(b'\n')


def verify(path,line,column):
    if not path or not 0<line<=len(source(path)) or column<=0:
        return
    row = source(path)[line-1]
    i = column-1
    match = NAME.match(row,i)
    if match and (not i or not re.match(rb'\w',row[i-1:i])):
        return path,line-1,len(row[:i].decode('utf8','replace').encode('utf-16-le'))//2,match[0]


def extract(stream,allowed):
    path,line = None,0
    files = {}
    decls = {}
    uses = defaultdict(set)
    for row in stream:
        # Trim type spellings; they may contain source paths for lambdas.
        prefix = row.partition(b"'")[0]
        col = 0
        for match in LOCATION.finditer(prefix):
            if match[1]:
                col = int(match[1])
            elif match[2]:
                line,col = int(match[2]),int(match[3])
            else:
                name = match[4]
                if name not in files:
                    candidate = Path(name.decode('utf8','replace'))
                    files[name] = candidate if candidate in allowed else None
                path = files[name]
                line,col = int(match[5]),int(match[6])
        if not path or not col:
            continue
        if b'MemberExpr ' in prefix:
            member = MEMBER.search(row)
            if not member:
                continue
            word,entity = member.groups()
        elif b'DeclRefExpr ' in prefix:
            ref = REFERENCE.search(row)
            if not ref:
                continue
            entity,word = ref.groups()
        else:
            if b'Decl ' not in prefix:
                continue
            decl = DECL.search(prefix)
            # Implicit builtins inherit the coordinates of a call site.
            if decl and b' implicit ' not in prefix:
                point = verify(path,line,col)
                if point and re.search(rb'\b'+re.escape(point[-1])+rb'\b',prefix[match.end():]):
                    decls[decl[1]] = point
            continue
        point = verify(path,line,col)
        if point and point[-1]==word:
            uses[entity].add(point)
    result = defaultdict(set)
    for entity,sites in uses.items():
        target = decls.get(entity)
        if target:
            for p,l,c,w in sites:
                if target[-1]==w and target[:3]!=(p,l,c):
                    result[p,l,c,w.decode()].add(target[:3])
    return result
