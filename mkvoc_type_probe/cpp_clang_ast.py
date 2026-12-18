"""Stream Clang's source-level bindings. Compiler addresses never survive a TU."""
from collections import defaultdict
from functools import lru_cache
from pathlib import Path
import re

# Clang compresses a file/line pair relative to the preceding printed position.
_POINT = rb'(?:[A-Za-z]:[\\/][^<>\r\n]+?:\d+:\d+|/[^<>\r\n]+?:\d+:\d+|(?:line:\d+:|col:)\d+)'
_LOCATION = re.compile(rb'<('+_POINT+rb')(?:, ('+_POINT+rb'))?>(?: ('+_POINT+rb'))?')
_DECL = re.compile(rb'\b\w+Decl (0x[0-9a-fA-F]+)\b')
_REF = re.compile(rb"\b\w+ (0x[0-9a-fA-F]+) '([a-zA-Z_]\w*)'")
_MEMBER = re.compile(rb" (?:->|\.)([a-zA-Z_]\w*) (0x[0-9a-fA-F]+)")
_CALL = re.compile(rb'\b(?:CXXMember|CXXOperator|CUDAKernel)?CallExpr ')
_INDENT = re.compile(rb'[ |\x60-]*')
_TOKEN = re.compile(rb'[a-zA-Z_]\w*')
_TYPE = re.compile(rb" '([^']+)'")
_NUMERIC_CONVERSION = re.compile(rb'<(?:IntegralCast|FloatingCast|FloatingToIntegral|IntegralToFloating)>')
_SUFFIXES = {'.h','.hpp','.hh','.hxx','.inl','.inc','.ipp','.tpp','.cpp','.cc','.cxx','.c++','.c'}


def read_ast(stream,root,overlays):
    """Return ordinary source locations, never an unbound guess by name."""
    owned = {}
    @lru_cache(maxsize=None)
    def local(spelling):
        path = Path(spelling.decode('utf-8','replace'))
        if not path.is_relative_to(root) or path.suffix.lower() not in _SUFFIXES:
            return None
        if path not in owned:
            if not path.resolve().is_relative_to(root):
                return None
            try:
                content = overlays[path] if path in overlays else path.read_bytes()
            except OSError:
                return None
            owned[path] = content.removeprefix(b'\xef\xbb\xbf').splitlines()
        return path

    @lru_cache(maxsize=100000)
    def token(file,line,col):
        if file is None or line<1 or line>len(owned[file]) or col<1:
            return None
        source = owned[file][line-1]
        name = _TOKEN.match(source,col-1)
        if not name or col>1 and _TOKEN.fullmatch(source[col-2:col-1]):
            return None
        before = source[:col-1]
        utf16 = col-1 if before.isascii() else len(before.decode('utf8','replace').encode('utf-16-le'))//2
        return file,line-1,utf16,name[0].decode()

    # Keep references until all declarations (including late instantiations)
    # have been seen. The same source can occur in many different contexts.
    declarations,uses,calls = {},[],[]
    file,line = None,0
    for text in stream:
        if not file and b':\\' not in text and b':/' not in text and b'</' not in text:
            continue
        loc = _LOCATION.search(text)
        if not loc:
            continue
        marks = []
        for p in loc.groups():
            if not p:
                marks.append(None)
                continue
            if p.startswith(b'col:'):
                col = int(p[4:])
            else:
                prefix,num,column = p.rsplit(b':',2)
                if prefix!=b'line':
                    file = local(prefix)
                line,col = int(num),int(column)
            marks.append((file,line,col))
        if not file:
            calls.clear()
            continue
        head = text[:loc.start()]
        level = _INDENT.match(head).end()
        while calls and calls[-1][0]>=level:
            calls.pop()
        # For an overloaded call in a header, include order can change which
        # declarations are visible. Preserve direct argument conversions so
        # a context-free lookup can distinguish exact and converted matches.
        if calls and calls[-1][3] is not None:
            args = calls[-1][3]
            depth = level-calls[-1][0]
            if depth==2:
                typ = _TYPE.match(text,loc.end())
                if b'ImplicitCastExpr ' in head and _NUMERIC_CONVERSION.search(text,loc.end()):
                    args.append(('',1))
                elif typ and (b'<LValueToRValue>' in text or b'Literal ' in head):
                    args.append((typ[1].decode('utf8','replace'),0))
                else:
                    args.append(('',0))
            elif depth==4 and args and args[-1]==('',1):
                typ = _TYPE.match(text,loc.end())
                if typ and (b'<LValueToRValue>' in text or b'Literal ' in head):
                    args[-1] = (typ[1].decode('utf8','replace'),1)
        if marks[2] and b'Decl ' in head:
            decl = _DECL.search(head)
            if decl and b' implicit ' not in text:
                here = token(*marks[2])
                if here:
                    declarations[decl[1]] = here
            continue
        if _CALL.search(head):
            result = _TYPE.match(text,loc.end())
            if result:
                calls.append([level,marks[0],result[1],None])
            continue
        if b'DeclRefExpr ' in head:
            match = _REF.search(text,loc.end())
            if not match:
                continue
            identity,word = match.groups()
        elif b'MemberExpr ' in head:
            match = _MEMBER.search(text,loc.end())
            if not match:
                continue
            word,identity = match.groups()
        else:
            continue
        site = token(*(marks[1] or marks[0]))
        if not site or site[3]!=word.decode():
            site = token(*marks[0])
        if not site or site[3]!=word.decode():
            continue
        call = calls[-1] if calls and calls[-1][1]==marks[0] else None
        if call and call[3] is None:
            call[3] = []
        uses.append((site,identity,call))

    links = defaultdict(set)
    for site,identity,call in uses:
        dest = declarations.get(identity)
        if not dest or dest==site or dest[3]!=site[3]:
            continue
        ty = call[2].decode('utf8','replace') if call else ''
        if len(ty)>1024 or '<dependent' in ty or ty in ('auto','<overloaded function type>'):
            ty = ''
        rank = tuple(call[3]) if call and call[3] and all(t for t,_ in call[3]) else ()
        links[site].add((*dest[:3],ty,rank))
    return links,tuple(owned)
