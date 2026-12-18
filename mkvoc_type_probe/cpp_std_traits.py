"""Conservative F12 selection for a void_t partial specialization over a standard type."""
from functools import lru_cache
import re

from cpp_environment import SNAPSHOT,environment
from cpp_symbols import child
from ifc_cpp import Reader,Unsupported


@lru_cache(maxsize=1)
def library(stamp):
    return Reader(SNAPSHOT/'ifc',modules={'std'})


@lru_cache(maxsize=256)
def alias(reader,name):
    unit = reader.units['std']
    for i,row in reader.rows('std','decl.alias'):
        if unit.string(row[0])==name and reader.name(('std',i<<5|8),True)=='std::'+name:
            result = reader.ty('std',row[5])
            if isinstance(result.head,tuple):
                return result.head
    return None


def direct_method(reader,owner,member,const):
    unit = reader.units['std']
    for ref in reader.members(owner,16,member):
        ty = reader.row(ref)[3]
        if ty&31!=11 or not reader.externally_visible(ref):
            continue
        func = unit.row('type.nonstatic-member-function',ty>>5)
        # Empty parameter list. cv qualifiers occupy the second byte.
        if not func[1] and (not const or func[5]&0x100):
            return True
    return False


@lru_cache(maxsize=64)
def homogeneous_overloads(reader,name):
    """Explicit std function overloads whose two parameters are the same X&."""
    unit = reader.units['std']
    found = set()
    for i,row in reader.rows('std','decl.template'):
        if row[5]&31!=15 or unit.name(row[0])!=name or reader.name(('std',i<<5|10),True)!='std::'+name:
            continue
        key = reader.row(('std',row[5]))[3]
        if key&31!=10:
            continue
        args = unit.row('type.function',key>>5)[1]
        if args&31!=18:
            continue
        start,count = unit.row('type.tuple',args>>5)
        if count!=2:
            continue
        try:
            first,second = (reader.ty('std',unit.row('heap.type',j)[0]) for j in (start,start+1))
            if first==second and first.head=='&' and first.args:
                found.add(first.args[0].head)
        except (Unsupported,ValueError,KeyError,IndexError):
            continue
    return found


def viable(reader,owner,expr,param):
    compact = re.sub(r'\s+','',expr.text)
    var = re.escape(param)
    method = re.fullmatch(r'(?:std::)?declval<(const)?'+var+r'(&&?)?>\(\)\.(\w+)\(\)',compact)
    if method:
        return direct_method(reader,owner,method[3],bool(method[1]))
    arg = r'(?:std::)?declval<'+var+r'&>\(\)'
    fn = re.fullmatch(r'std::(\w+)\('+arg+','+arg+r'\)',compact)
    return bool(fn and owner in homogeneous_overloads(reader,fn[1]))


def select(index,u,node,hits):
    # A declaration from an unrelated namespace must not participate.
    if len(hits)!=2 or any(s.kind!='variable' or s.unit is not u or
                           s.node.parent.kind!='TemplateDeclaration' for s in hits):
        return hits
    primary,partial = sorted(hits,key=lambda s:s.start)
    params = primary.node.parent.by_role('templateParameterList')
    formals = partial.node.parent.by_role('templateParameterList')
    if (len(params)!=2 or len(formals)!=1 or not formals[0].name
            or not re.search(r'=\s*void\s*$',params[1].text)):
        return hits
    pattern = next((n for n in partial.node.walk('SimpleTemplateId')
                    if n.start==partial.start),None)
    if not pattern:
        return hits
    args = pattern.by_role('templateArgumentList')
    actual = node.by_role('templateArgumentList')
    if len(actual)!=1 or len(args)!=2 or args[0].text!=formals[0].name:
        return hits
    void = child(child(child(args[1],'typeId'),'typeSpecifierList'),'unqualifiedId')
    if not void or void.name!='void_t' or len(void.by_role('templateArgumentList'))!=1:
        return hits
    decl = child(child(child(void,'templateArgumentList'),'typeId'),'typeSpecifierList')
    if not decl or decl.kind!='DecltypeSpecifier':
        return hits
    expr = child(decl,'expression')
    name = child(child(child(actual[0],'typeId'),'typeSpecifierList'),'unqualifiedId')
    if not expr or not name or name.kind!='NameId' or index.resolve(u,name):
        return hits
    if actual[0].text!='std::'+name.name:
        if actual[0].text!=name.name or not any(n.start<node.start and n.text.split()==['using','namespace','std;']
                                                for n in u.binding_tree.root.walk('UsingDirective')):
            return hits
    if not environment(u.path).msvc_stl:
        return hits
    try:
        reader = library((SNAPSHOT/'ifc/std.ifc').stat().st_mtime_ns)
        owner = alias(reader,name.name)
        if owner and viable(reader,owner,expr,formals[0].name):
            return [partial]
    except (OSError,Unsupported,KeyError,ValueError,IndexError):
        pass
    # Missing IFC evidence alone cannot prove substitution failure.
    return hits
