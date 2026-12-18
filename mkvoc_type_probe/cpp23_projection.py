"""Map the actual WASM preprocessor output back to a physical source buffer.

The uninstrumented token stream is authoritative. A second pass carries opaque
region labels, which are accepted only if removing them yields identical tokens.
No header is opened by WASM. The host supplies the same project macro prelude
as the ordinary AST.
"""
from bisect import bisect_left,bisect_right
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import json
import re
from cpp23_tokens import tokenize,SPLICE,STRING
from cpp23_phases import header_test
from cpp23_directives import Directives
from cpp_environment import environment,header_directives,sources


LINE_MARKER = re.compile(r'(?m)^#[ \t]+\d+[ \t]+"[^\n]*"[ \t]*(?=\r?$)')
DEFINE = re.compile(r'(?m)^[ \t]*#[ \t]*define[ \t]+(\w+)(\()?')
BUILTINS = frozenset('__FILE__ __LINE__ __COUNTER__ __DATE__ __TIME__ __TIMESTAMP__'.split())
EXPANSION_SITE = re.compile(r'(?m)^[ \t]*(?:#|%:)[ \t]*(?:define\b|include[ \t]*<(?:cinttypes|inttypes.h)>)|'
                            r'\b__(?:FILE|LINE|COUNTER|DATE|TIME|TIMESTAMP)__\b')


@dataclass(slots=True)
class Region:
    begin: int
    end: int
    tokens: list
    macro: str = ''


@dataclass(slots=True)
class Origin:
    start: int
    end: int
    macro: str
    argument: bool = False


@lru_cache(maxsize=1)
def va_macros():
    # Read the actual x64 SDK macro. Do not replace a type argument with
    # an expression or insert a fabricated cast in the grammar.
    from msvc_frontend import TOOLS
    folder = TOOLS/'14.53.36930/include'
    if not (folder/'vadefs.h').is_file():
        return ''
    defs = SPLICE.sub('',(folder/'vadefs.h').read_text(encoding='utf-8-sig'))
    branch = defs.partition('#elif defined _M_X64')[2].split('#else',1)[0]
    lines = [line for line in branch.splitlines() if re.match(r'\s*#define\s+__crt_va_arg\(',line)]
    public = (folder/'stdarg.h').read_text(encoding='utf-8-sig')
    lines.extend(line for line in public.splitlines() if re.match(r'\s*#define\s+va_arg\b',line))
    return '\n'.join(lines)


def chunks(tokens):
    """Separate complete logical directive lines and ordinary token runs."""
    start = 0
    i = 0
    while i<len(tokens):
        if tokens[i].value=='#' and (not i or tokens[i-1].category=='newline'):
            if start<i:
                yield False,tokens[start:i]
            start = i
            while i<len(tokens) and tokens[i].category!='newline':
                i += 1
            yield True,tokens[start:i]
            start = i
        i += 1
    if start<len(tokens):
        yield False,tokens[start:]


def partition(tokens,names):
    plain = [t for t in tokens if t.category!='newline']
    start = i = 0
    while i<len(plain):
        first = plain[i]
        if first.value not in names:
            i += 1
            continue
        if start<i:
            yield Region(plain[start].start,plain[i-1].end,plain[start:i])
        last = i+1
        # This also handles an object-like alias to a function macro.
        if last<len(plain) and plain[last].value=='(':
            depth = 0
            while last<len(plain):
                v = plain[last].value
                depth += (v=='(')-(v==')')
                last += 1
                if not depth:
                    break
        yield Region(first.start,plain[last-1].end,plain[i:last],first.value)
        start = i = last
    if start<len(plain):
        yield Region(plain[start].start,plain[-1].end,plain[start:])


def lines(text):
    return [0]+[m.end() for m in re.finditer('\n',text)]


def restore_header_tests(text,path,part,profile):
    begin,end = part[0].start,part[-1].end
    line = text[begin:end]
    for t in reversed(part):
        if t.value=='__has_include':
            test = header_test(path,text,t.start,profile)
            if test:
                a,b,value = test
                line = line[:a-begin]+value+line[b-begin:]
    return line


def plan(text,path,profile,with_crt,inherited=""):
    from cpp23_syntax import LEX
    file = Path(path).absolute()
    file = sources().get(file,file)
    profile = profile or environment(file)
    headers = {}
    includes = {a:body for a,b,body in header_directives(file,text,LEX.finditer(text),profile,headers)}
    pieces = []
    preamble = profile.preamble()+inherited
    trace = Directives(text,preamble)
    names = set(BUILTINS)
    names.update(m[1] for m in DEFINE.finditer(preamble))
    for directive,part in chunks(tokenize(text,True,header_names=False)):
        if not directive:
            pieces.append(part)
            continue
        name = part[1].value if len(part)>1 else ''
        event = trace.directive(part,text)
        if event:
            pieces.append(event)
            continue
        if name=='include':
            line = includes.get(part[0].start,'')
            if with_crt and len(part)>3 and part[2].value=='<':
                header = ''.join(t.value for t in part[3:-1])
                if header in ('cstdarg','stdarg.h') and profile.msvc_stl:
                    line += '\n'+va_macros()
        elif name=='pragma':
            line = ''
        else:
            line = restore_header_tests(text,file,part,profile)
            if part[0].value=='#' and line.startswith('%:'):
                line = '#'+line[2:]
            if name=='define' and len(part)>2:
                names.add(part[2].value)
        names.update(m[1] for m in DEFINE.finditer(line))
        pieces.append((line,trace.definition(line) if name in ('define','undef') else line))
    if trace.stack:
        raise ValueError('missing #endif')
    plain,marked = [preamble],[preamble]
    locations,regions = [],[]
    pos = len(preamble)
    for piece in pieces:
        if isinstance(piece,tuple):
            plain.append(piece[0]+'\n')
            marked.append(piece[1]+'\n')
            pos += len(piece[0])+1
            continue
        block = list(partition(piece,names))
        if not block:
            continue
        begin,end = block[0].begin,block[-1].end
        locations.append((pos,pos+end-begin,begin))
        plain.append(text[begin:end]+'\n')
        pos += end-begin+1
        last = begin
        for section in block:
            marked.extend((text[last:section.begin],' '+trace.prefix+str(len(regions))+' ',
                           text[section.begin:section.end]))
            regions.append(section)
            last = section.end
        marked.append('\n')
    return ''.join(plain),''.join(marked),locations,regions,trace,headers


def argument_positions(code,records,locations):
    """Get candidate argument addresses. Repeated arguments keep independent tokens."""
    starts = lines(code)
    offsets = [x[0] for x in locations]
    result = []
    for word,sl,sc,el,ec in records:
        hit = None
        if 0<sl<=el<=len(starts) and sc and ec:
            a,b = starts[sl-1]+sc-1,starts[el-1]+ec-1
            i = bisect_right(offsets,a)-1
            if i>=0 and a<b<=locations[i][1]:
                delta = locations[i][2]-offsets[i]
                hit = a+delta,b+delta
        result.append((word,hit))
    return result


def align_literals(tokens,records):
    """The printed stream still has each literal, the TU may have merged them."""
    if len(tokens)==len(records):
        return records
    aligned = []
    i = 0
    for word,hit in records:
        if i>=len(tokens):
            return []
        if STRING.match(word) and STRING.match(tokens[i].value):
            while i<len(tokens) and STRING.match(tokens[i].value):
                aligned.append(('',None))
                i += 1
        else:
            aligned.append((word,hit))
            i += 1
    return aligned if i==len(tokens) else []


def without_markers(text):
    # Do not strip line-like contents from a multi-line raw string.
    if 'R"' not in text:
        return LINE_MARKER.sub('',text)
    from cpp23_syntax import LEX
    raw = [(m.start(),m.end()) for m in LEX.finditer(text) if m['delim'] is not None]
    return LINE_MARKER.sub(lambda m:m[0] if any(a<m.start()<b for a,b in raw) else '',text)


class Projection:
    def __init__(self,source,expanded,tokens,origins,headers):
        self.source,self.expanded,self.headers = source,expanded,headers
        self.tokens,self.origins = tokens,origins
        self.starts = [t.start for t in tokens]
        self.ends = [t.end for t in tokens]
        self.macros = {o.macro for o in origins if o.macro}

    def span(self,a,b):
        i = bisect_right(self.ends,a)
        j = bisect_left(self.starts,b)
        if j<=i:
            p = self.origins[i].start if i<len(self.origins) else len(self.source)
            return p,p,None
        left,right = self.origins[i],self.origins[j-1]
        if j==i+1 and (not left.macro or left.argument):
            token = self.tokens[i]
            if self.expanded[token.start:token.end]==self.source[left.start:left.end]:
                return (left.start+max(0,a-token.start),left.end-max(0,token.end-b),
                        left if left.macro else None)
        # Endpoints can occur in reverse order when a macro reorders its arguments.
        start,end = left.start,right.end
        if left.macro or right.macro:
            part = self.origins[i:j]
            start = min(o.start for o in part)
            end = max(o.end for o in part)
        origin = left if left.macro and left.macro==right.macro else None
        return start,end,origin

    def restore(self,tree):
        if tree.text!=self.expanded:
            raise ValueError('source mapping does not match parser input')
        diagnostics = []
        for d in tree.diagnostics:
            a,b = tree.offset(*d['span'][:2]),tree.offset(*d['span'][2:])
            if a is not None and b is not None:
                diagnostics.append((d,self.span(a,b)))
        for node in tree.root.walk():
            a,b,origin = self.span(node.start,node.end)
            if origin:
                node.attrs['macro'] = origin.macro
                if origin.argument and self.source[a:b]==node.text:
                    node.attrs['argument'] = True
                elif not node.children or node.kind in ('NameId','IdExpression','IdDeclarator'):
                    node.attrs['expandedText'] = node.text
            node.start,node.end = a,b
        tree.text = self.source
        tree.starts = lines(self.source)
        tree.root.start,tree.root.end = 0,len(self.source)
        tree.headers.update(self.headers)
        tree.adaptations['macro_expansion'] = len(self.macros)
        for d,(a,b,_) in diagnostics:
            d['span'] = [v for x in (a,b) for v in (tree.location(x)['line'],tree.location(x)['column'])]
        return tree


def project(parser,text,path,profile=None,with_crt=False,*,inherited=""):
    code,marked,locations,regions,trace,headers = plan(text,path,profile,with_crt,inherited)
    # The WASM preprocessor quotes its path verbatim for __FILE__. An
    # unescaped Windows \U would begin a universal-character-name.
    filename = json.dumps(str(path),ensure_ascii=False)[1:-1]
    raw = parser._exchange(code,filename,op='expand',marked=marked)
    expanded = without_markers(raw['plain'])
    tokens = tokenize(expanded)
    traced = tokenize(without_markers(raw['marked']))
    addresses = align_literals(tokens,argument_positions(code,raw['origins'],locations))
    selected,line_fixes = trace.match(regions,lines(text),tokens,traced)
    origins = []
    i = 0
    while i<len(tokens):
        section = regions[selected[i]]
        j = i+1
        while j<len(tokens) and selected[j]==selected[i]:
            j += 1
        if [t.value for t in section.tokens]==[t.value for t in tokens[i:j]]:
            origins.extend(Origin(t.start,t.end,'') for t in section.tokens)
        elif not section.macro:
            raise ValueError(f'unmapped expansion at source offset {section.begin}')
        else:
            for k in range(i,j):
                hit = addresses[k][1] if addresses and addresses[k][0]==tokens[k].value else None
                if hit and section.begin<hit[0]<hit[1]<=section.end and text[slice(*hit)]==tokens[k].value:
                    origins.append(Origin(*hit,section.macro,True))
                else:
                    origins.append(Origin(section.begin,section.end,section.macro))
        i = j
    if line_fixes:
        for t,value in reversed(line_fixes):
            expanded = expanded[:t.start]+value+expanded[t.end:]
        tokens = tokenize(expanded)
        if len(tokens)!=len(origins):
            raise ValueError('line-control substitutions changed token count')
    return Projection(text,expanded,tokens,origins,headers)


def editor_projection(parser,tree,profile):
    """Keep the ordinary frontend's diagnostics. Only replace a tree when
    expansion succeeds and the declaration structure is still accounted for.
    """
    from cpp23_syntax import adapted
    from cpp_ast import ParseError
    if not EXPANSION_SITE.search(tree.text) or any(d['category']=='syntax' for d in tree.diagnostics):
        return tree
    if not any(n.parent and (n.start==n.end or n.start<n.parent.start or n.end>n.parent.end or
               n.kind=='NameId' and n.name and n.name!=n.text) for n in tree.root.walk()):
        return tree
    try:
        view = project(parser,tree.text,tree.path,profile)
        if not view.macros:
            return tree
        parsed = adapted(parser,tree.path,view.expanded,profile)
        old = [n.kind for n in tree.root.children if n.role!='preprocessing']
        if parsed.diagnostics or [n.kind for n in parsed.root.children]!=old:
            tree.adaptations['macro_projection_mismatch'] = 1
            return tree
        mapped = view.restore(parsed)
    except (ValueError,ParseError):
        tree.adaptations['macro_projection_failed'] = 1
        return tree
    for n in tree.root.by_role('preprocessing'):
        n.tree,n.parent = mapped,mapped.root
        mapped.root.children.append(n)
    mapped.root.children.sort(key=lambda n:n.start)
    mapped.headers.update(tree.headers)
    mapped.external_headers.update(tree.external_headers)
    mapped.include_watch = getattr(tree,"include_watch",{})
    mapped.annotation_starts = getattr(tree,'annotation_starts',{})
    mapped.reflection = getattr(tree,'reflection',{})
    mapped.adaptations = {**tree.adaptations,**mapped.adaptations}
    mapped.diagnostics = tree.diagnostics
    mapped.context_notes = tree.context_notes
    return mapped
