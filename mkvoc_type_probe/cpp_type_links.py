"""Secondary links for explicit instantiation and forward-declared source types."""
from collections import defaultdict
from functools import lru_cache
from pathlib import Path

from cpp23_syntax import LEX
from cpp_ast import ParseError
from cpp_environment import database
from cpp_flow import function_params,template_params
from cpp_symbols import Unit, child, qualifier_ids, span


def owner(node):
    scope = child(node,'nestedNameSpecifier')
    return tuple(n.name for n in qualifier_ids(scope) if n.name)


def spelling(node):
    return tuple(t[0] for t in LEX.finditer(node.text) if not t[0].startswith(('//','/*')))


def declarations(u):
    rows = defaultdict(list)
    for node in u.binding_tree.root.walk('ElaboratedTypeSpecifier'):
        parent = node.parent
        if parent.kind!='SimpleDeclaration' or parent.by_role('initDeclaratorList'):
            continue
        name = child(node,'unqualifiedId')
        if not name or not name.name:
            continue
        explicit = parent.parent.kind=='ExplicitInstantiation'
        if explicit and parent.parent.text.lstrip().startswith('extern'):
            continue
        scope = u.scopes[node]
        rows[name.name].append((scope,owner(node),spelling(name),name))
    return rows


@lru_cache(maxsize=64)
def source_text(path,stamp):
    return path.read_text(encoding='utf-8-sig')


@lru_cache(maxsize=8)
def disk_unit(parser,path,stamp,config_stamp):
    return Unit(parser.parse(source_text(path,stamp),path),path)


def consumers(project,u,name):
    """Try a bounded local compilation database for closed users of a header."""
    opened = project.index.units
    header = Path(u.path)
    if not header.is_absolute() or header.suffix.lower() not in ('.h','.hpp','.hh','.hxx','.inl'):
        return opened.values()
    # Do not run the commands, scan arbitrary directories or use a partial
    # sample of a large database to choose between different instantiations.
    try:
        # Ordinary CMake databases list translation units, not their headers.
        root = config = None
        for parent in header.resolve().parents:
            if parent==parent.parent:
                break
            config = next((p for p in (parent/'compile_commands.json',parent/'build/compile_commands.json')
                           if p.is_file()),None)
            if config:
                root = parent
                break
        if not root or not config.resolve().is_relative_to(root):
            return opened.values()
        config_stamp = config.stat().st_mtime_ns
        records = database(config,config_stamp)
        budget = 4*1024*1024
        pending = []
        count = 0
        for path in records:
            if path.suffix.lower() not in ('.cc','.cpp','.cxx') or not path.is_relative_to(root):
                continue
            path = path.resolve()
            if not path.is_relative_to(root) or str(path).casefold() in opened:
                continue
            count += 1
            stamp = path.stat()
            budget -= stamp.st_size
            if count>64 or budget<0:
                return opened.values()
            if name in source_text(path,stamp.st_mtime_ns):
                pending.append((path,stamp.st_mtime_ns))
                if len(pending)>8:
                    return opened.values()
        closed = [disk_unit(project.parser,path,stamp,config_stamp) for path,stamp in pending]
        return [*opened.values(),*closed]
    except (OSError,ValueError,KeyError,TypeError,ParseError,RecursionError):
        return opened.values()


def instantiated_method(project,u,receiver,call,method):
    """For a field of type T, require the visible instances of its owner to agree."""
    if receiver.kind!='IdExpression':
        return []
    fields = project.index.resolve(u,child(receiver,'unqualifiedId'))
    if len(fields)!=1 or fields[0].kind!='field':
        return []
    field = fields[0]
    cls = child(field.scope.node,'unqualifiedId')
    if not cls or cls.kind!='NameId' or cls.start not in u.declarations:
        return []
    owner_sym = u.declarations[cls.start]
    slots = template_params(owner_sym)
    spec = next((n for n in field.node.by_role('declSpecifierList') if n.kind=='NamedTypeSpecifier'),None)
    tag = child(spec,'unqualifiedId')
    if not slots or not tag or tag.kind!='NameId':
        return []
    formals = project.index.resolve(u,tag)
    if len(formals)!=1 or formals[0] not in slots:
        return []
    slot = slots.index(formals[0])
    argc = len(call.by_role('expressionList'))
    results = set()
    for unit in consumers(project,u,cls.name):
        if unit is not u and Path(u.path) not in unit.tree.headers:
            continue
        if cls.name not in unit.occurrences:
            continue
        for site in unit.binding_tree.root.walk('SimpleTemplateId'):
            if site.name!=cls.name or site.parent.kind!='NamedTypeSpecifier':
                continue
            prefix = project.index.expand_alias(unit,unit.scopes[site],site.start,owner(site.parent))
            if prefix:
                if prefix!=owner_sym.scope.path:
                    continue
            else:
                visible = project.index.resolve(unit,site)
                if owner_sym not in visible:
                    # A header-only global class need not appear in the
                    # translation unit's local declaration table.
                    if visible or owner_sym.scope.path or unit is u:
                        continue
                    if any(other is not u and Path(other.path) in unit.tree.headers and
                           other.table.get((),{}).get(cls.name) for other in project.index.units.values()):
                        continue
            args = site.by_role('templateArgumentList')
            if len(args)<=slot:
                return []
            actual = child(child(child(args[slot],'typeId'),'typeSpecifierList'),'unqualifiedId')
            if not actual or actual.kind!='NameId':
                return []
            classes = project.index.resolve(unit,actual)
            if len(classes)==1 and classes[0].kind in ('type parameter','template'):
                continue  # Still dependent, not a concrete instance.
            if len(classes)!=1 or classes[0].kind!='class':
                return []
            target = classes[0]
            candidates = target.unit.table.get(target.scope.path+(target.name,),{}).get(method,())
            viable = []
            for s in candidates:
                if s.scope.node is target.node and s.kind=='function':
                    params = function_params(s.node)
                    if sum(not child(p,'expression') for p in params)<=argc<=len(params):
                        viable.append(s)
            if len(viable)!=1:
                return []
            results.add(viable[0])
            if len(results)>1:
                return []
    return [results.pop().location()] if results else []


def lookup(project,u,name):
    parent = name.parent
    scope = u.scopes[name]
    if parent.kind=='ElaboratedTypeSpecifier':
        # A nested class may be defined outside its enclosing class.
        path = scope.path+owner(parent)
        hits = [s for s in u.declarations.values() if s.kind=='class' and s.name==name.name
                and s.scope.path+owner(s.node)==path and s.start!=name.start]
        return [hits[0].location()] if len(hits)==1 else []
    if name.role=='templateId' and parent.kind=='TemplateNestedNameSpecifier':
        hits = [s for s in project.index.resolve(u,name) if s.kind in ('class','alias','type parameter')]
        return [hits[0].location()] if len(hits)==1 else []
    if parent.kind!='NamedTypeSpecifier':
        return []
    if not hasattr(u,'type_declarations'):
        u.type_declarations = declarations(u)
    rows = u.type_declarations.get(name.name,())
    if not rows:
        return []
    prefix = project.index.expand_alias(u,scope,name.start,owner(parent))
    wanted = spelling(name)
    while scope:
        paths = {scope.path+prefix}
        if not prefix:
            paths.update(path for at,path,one in scope.imports if at<=name.start and one in (None,name.name))
        hits = [decl for site,qualifier,text,decl in rows
                if text==wanted and decl.start<name.start and site.path+qualifier in paths
                and (site.kind in ('class','global','namespace','template') or site is scope)]
        if hits:
            if len(hits)!=1:
                return []
            start = hits[0].start
            return [dict(path=u.path,range=span(u.tree,start,start+len(name.name)))]
        scope = scope.parent
    return []
