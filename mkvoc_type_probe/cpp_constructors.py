"""Keep object identity and the selected initialization call separate."""
from pathlib import Path
import re

from cpp_saved_links import location


def site(symbol):
    if not symbol or symbol.kind!='variable' or not symbol.initializer:
        return False
    # Copy initialization can also invoke a conversion or elide a copy.
    # Never turn a call buried inside an initializer into the object's F12.
    return symbol.initializer.text.lstrip().startswith(('(', '{'))


def selected(cursor,docs,allowed):
    """Extract only the outer CXXConstructExpr attached to this VarDecl."""
    if cursor._kind_id!=9: # CXCursor_VarDecl
        return
    origin=cursor.location
    expression=cursor
    for _ in range(8):
        nodes=[c for c in expression.get_children() if c._kind_id in (100,103)
               and c.location.offset==origin.offset and str(c.location.file)==str(origin.file)]
        if len(nodes)!=1:return
        expression=nodes[0]
        if expression._kind_id==103:break
    else:return
    ctor=expression.referenced
    if not ctor or ctor._kind_id!=24:return
    parent=ctor.semantic_parent
    if not parent or ctor.location==parent.location:return  # implicit special member
    if hasattr(ctor,'is_deleted_method') and ctor.is_deleted_method():return
    if cursor.type.get_canonical().get_declaration()!=parent:return
    definition=ctor.get_definition()
    for decl in ([definition,ctor] if definition else [ctor]):
        loc=decl.location
        if not loc.file:continue
        dest=Path(str(loc.file))
        if dest not in allowed:continue
        if dest not in docs:
            docs[dest]=dest.read_text(encoding='utf-8-sig').split('\n')
        if not 1<=loc.line<=len(docs[dest]):continue
        row=docs[dest][loc.line-1].encode()
        col=loc.column-1
        word=decl.spelling.partition('<')[0]
        if not word.isidentifier() or not re.match(re.escape(word)+r'\b',row[col:].decode()):continue
        utf16=len(row[:col].decode().encode('utf-16-le'))//2
        return str(dest),loc.line-1,utf16,word


def sites(unit):
    for sym in unit.declarations.values():
        if site(sym):
            pos=unit.tree.location(sym.start)
            yield (pos['line'],len(unit.tree.text[unit.tree.starts[pos['line']-1]:sym.start].encode())+1,sym.name)


def lookup(project,unit,symbol):
    if not site(symbol):return
    from cpp_module_events import inputs,collect,SDK_PCH,OPTIONS
    from cpp_header_index import table
    line=unit.tree.location(symbol.start)['line']
    slot=(line,len(unit.tree.text[unit.tree.starts[line-1]:symbol.start].encode())+1,symbol.name)
    hits=set()
    try:
        if unit.imports or unit.module:
            path=Path(unit.path).absolute()
            for group in inputs(project,unit):
                result=collect(path.parent,group,SDK_PCH.stat().st_mtime_ns,
                               OPTIONS.stat().st_mtime_ns,(path,tuple(sites(unit))))
                hit=result.get(slot)
                if not hit:return
                hits.add(hit)
        else:
            table(project,unit,wait=True,constructors=True)
            hit=getattr(unit,'header_constructors',{}).get(slot)
            if hit:hits.add(hit)
    except (OSError,UnicodeError,ValueError,RuntimeError,ImportError,AssertionError,IndexError):
        return
    if len(hits)==1:return location(*hits.pop())
