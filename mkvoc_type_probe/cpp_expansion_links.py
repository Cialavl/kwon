"""Confirm a physical F12 destination per active inclusion, without synthesizing locations."""
from collections import Counter,defaultdict
from functools import lru_cache
from cpp_build_context import revision
import re
from cpp_build_activity import skipped,disabled_lines,physical

@lru_cache(maxsize=4096)
def _undefined(path,stamp):
    raw=path.read_bytes()
    if b'undef' not in raw:return frozenset()
    return frozenset(re.findall(rb'(?m)^\s*#\s*undef\s+(\w+)',raw.replace(b'\\\r\n',b'').replace(b'\\\n',b'')))

def collect(tu,ci,path,events,views,links,docs,allowed,point):
    # The ordinary token pass covers the primary FileID. Only promote a
    # single-view hit if this particular spelling was actually enabled there.
    total=len(views)
    masked=Counter(i for view in views for i in view)
    primary=disabled_lines(skipped(tu,ci,tu.get_file(str(path))))
    resolved={}
    for line,col,word,p,l,c,*_ in links:
        if masked[line]==total-1 and line not in primary:
            resolved[line,col,word]=[(p,l,c)]
    # For multiple active expansions, count distinct physical Clang FileIDs.
    # Repeated AST visits to one spelling (e.g. template instantiations)
    # cannot supply witnesses for other includes.
    parents=defaultdict(set)
    ancestry=[]
    for event in events:
        if not event.include or not event.source:continue
        ancestry[event.depth-1:]=[(physical(event.source.name),event.location.line)]
        if physical(event.include.name)==path:
            for parent,line in ancestry:parents[parent].add(line)
    by_site=defaultdict(lambda:defaultdict(set))
    directives=defaultdict(dict)
    definitions=defaultdict(set)
    replacement_uses=defaultdict(list)
    from cpp_header_index import INCLUDE
    roots=tu.cursor.get_children()
    todo=[roots]
    while todo:
        cur=next(todo[-1],None)
        if cur is None:
            todo.pop()
            continue
        kind=cur._kind_id
        if kind==500:continue
        src=cur.location
        if not src.file:continue
        origin=physical(src.file.name)
        if kind==503:
            if origin==path:
                line=src.line-1
                if 0<=line<len(docs[path]) and INCLUDE.match(docs[path][line]):
                    dest=cur.get_included_file()
                    if dest and physical(dest.name) in allowed:
                        directives[line][src.int_data-src.offset]=str(physical(dest.name))
            continue
        if kind==501:
            if origin in allowed:
                definitions[cur.spelling].add((origin,src.line-1,src.column))
            if origin==path and 0<src.line<=len(docs[path]):
                row=docs[path][src.line-1]
                body=re.match(r'^\s*#\s*define\s+\w+(?:\(([^)]*)\))?\s+',row)
                if body:
                    parameters=set(re.findall(r'\w+',body[1] or ''))
                    for m in re.compile(r'\b[A-Za-z_]\w*(?=\s*\()').finditer(row,body.end()):
                        if m[0] not in parameters and definitions.get(m[0]):
                            col=len(row[:m.start()].encode('utf-16-le'))//2
                            replacement_uses[src.line-1,col,m[0]].append(src.int_data-src.offset)
            continue
        if origin!=path:
            if origin not in parents or kind==502:continue
            span=cur.extent
            if not any(span.start.line<=l<=span.end.line for l in parents[origin]):continue
            todo.append(cur.get_children())
            continue
        if kind!=502:todo.append(cur.get_children())
        if 1<=kind<=40 or src.int_data & 0x80000000:continue
        row=src.line-1
        if row<0 or row>=len(docs[path]) or masked[row]>=total-1:continue
        ref=cur.referenced
        if not ref or not ref.location.file:continue
        word=ref.spelling
        if not word.isidentifier():continue
        col=point(docs[path][row],src.column,word)
        if col is None or re.match(r'\w',docs[path][row].encode()[src.column-1+len(word.encode()):].decode('utf8','replace')):continue
        loc=ref.location
        target=physical(loc.file.name)
        if target not in allowed or target.drive.startswith('\\'):continue
        if target not in docs:
            docs[target]=target.read_text(encoding='utf-8-sig',errors='replace').split('\n')
        line=loc.line-1
        if not 0<=line<len(docs[target]):continue
        offset=point(docs[target][line],loc.column,word)
        if offset is None or (target==path and (line,offset)==(row,col)):continue
        if re.match(r'\w',docs[target][line].encode()[loc.column-1+len(word.encode()):].decode('utf8','replace')):continue
        by_site[row,col,word][src.int_data-src.offset].add((str(target),line,offset))
    for site,bindings in by_site.items():
        if len(bindings)!=total-masked[site[0]] or any(len(v)!=1 for v in bindings.values()):continue
        resolved[site]=sorted(set.union(*bindings.values()))
    for line,bindings in directives.items():
        if len(bindings)==total-masked[line]:
            resolved[line,0,'']=[(name,0,0) for name in sorted(set(bindings.values()))]
    # Clang does not emit an expansion cursor for an identifier in an
    # unexpanded replacement list. Require a unique preceding definition
    # at every occurrence, with no #undef in the input closure.
    undefined=set()
    if replacement_uses:
        for dest in allowed:
            if dest in docs:
                undefined.update(re.findall(rb'(?m)^\s*#\s*undef\s+(\w+)', '\n'.join(docs[dest]).encode()))
            elif dest.is_file():
                undefined.update(_undefined(dest,revision(dest)))
    for site,ids in replacement_uses.items():
        row,col,word=site
        if len(set(ids))!=total-masked[row] or len(definitions[word])!=1 or word.encode() in undefined:continue
        dest,dl,dc=next(iter(definitions[word]))
        if dest not in docs:docs[dest]=dest.read_text(encoding='utf-8-sig',errors='replace').split('\n')
        x=point(docs[dest][dl],dc,word)
        if x is not None:resolved[site]=[(str(dest),dl,x)]
    return [(*site,targets) for site,targets in resolved.items()]

def lookup(unit,req):
    line=req['line']
    for column,word,targets in unit.header_resolved.get(line,()):
        if not word:
            from cpp_header_index import INCLUDE
            from cpp_symbols import at_utf16
            match=INCLUDE.match(unit.tree.text.split('\n')[line])
            if match:
                group=1 if match[1] else 2
                pos=at_utf16(unit.tree,line,req['character'])-unit.tree.starts[line]
                if match.start(group)-1<=pos<=match.end(group):return word,targets
            continue
        if column<=req['character']<column+len(word.encode('utf-16-le'))//2:
            return word,targets
