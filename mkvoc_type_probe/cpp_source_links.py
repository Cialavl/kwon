"""Fallback navigation in a non-module translation unit and its project headers."""
from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache

from cpp_ast import ParseError
import cpp_inactive
import cpp_trait_links
import cpp_type_links
from cpp_flow import declarator, function_params, template_params
from cpp_symbols import Unit, ancestry, child, qualified, qualifier_ids, name_start


@dataclass(frozen=True)
class Entry:
    scope: tuple
    kind: str
    member: bool
    file: str
    start: int
    location: dict
    params: tuple
    minimum: int
    variadic: bool
    definition: bool
    result: str
    const: bool
    needs_template_args: bool
    result_const: bool
    bases: tuple
    param_const: tuple
    generic: frozenset
    indirect: bool
    class_start: int
    static: bool
    trait: cpp_trait_links.Trait | None


def method_const(fn):
    chunk = child(declarator(fn),'declaratorChunkList')
    qualifiers = child(chunk,'parametersAndQualifiers')
    return bool(qualifiers and any(n.kind=='ConstQualifier' for n in qualifiers.children))


def type_name(n):
    parts = [x.text for x in n.children if x.role in ('typeSpecifierList','declSpecifierList')
             and x.kind not in ('ConstQualifier','VolatileQualifier','StaticSpecifier','InlineSpecifier',
                                'ConstexprSpecifier','FriendSpecifier')]
    return ' '.join(parts)


def entries(unit):
    for sym in unit.declarations.values():
        if sym.scope.kind not in ('namespace','global','class','enum'):
            continue
        if sym.kind not in ('field','variable','function','enumerator','class','enum','alias'):
            continue
        params = ()
        param_const = ()
        generic = frozenset()
        minimum = 0
        variadic = const = needs_args = False
        if sym.kind=='function':
            if sym.node.kind=='SimpleDeclaration' and child(sym.node,'declSpecifierList') and any(
                    n.kind=='FriendSpecifier' for n in sym.node.by_role('declSpecifierList')):
                continue
            args = function_params(sym.node)
            params = tuple(type_name(n) for n in args)
            param_const = tuple(any(q.kind=='ConstQualifier' for q in a.children)
                                if declarator(a) and declarator(a).by_role('ptrOpList') else None
                                for a in args)
            generic = frozenset(s.name for s in template_params(sym))
            variadic = bool(args and '...' in args[-1].text)
            minimum = sum(not child(a,'expression') for a in args)-int(variadic)
            const = method_const(sym.node)
            parent = sym.node.parent
            # With zero call arguments there is no expression from which
            # to deduce a required, non-pack function template parameter.
            if parent.kind=='TemplateDeclaration' and sym.scope.kind=='class':
                needs_args = any('=' not in n.text and '...' not in n.text
                                 for n in parent.by_role('templateParameterList'))
        if sym.kind=='alias':
            ty = child(sym.node,'typeId')
            result = ty.text if ty else ''
        else:
            result = type_name(sym.node)
        clause = child(sym.node,'baseClause') if sym.kind=='class' else None
        bases = tuple(tag.name for b in clause.by_role('baseSpecifierList')
                      if (tag:=child(b,'unqualifiedId')) and tag.name) if clause else ()
        result_const = any(n.kind=='ConstQualifier' for n in sym.node.children)
        decl = declarator(sym.node) if sym.kind=='field' else None
        indirect = bool(decl and decl.by_role('ptrOpList'))
        member = sym.scope.kind=='class'
        class_start = sym.node.start if sym.kind=='class' else sym.scope.node.start if member else -1
        static = member and any(n.kind=='StaticSpecifier' for n in sym.node.children)
        trait = cpp_trait_links.trait_info(sym) if sym.kind=='class' else None
        yield sym.name,Entry(sym.scope.path,sym.kind,sym.scope.kind=='class',unit.path,
                             sym.start,sym.location(),params,minimum,variadic,
                             sym.node.kind=='FunctionDefinition',result,const,needs_args,result_const,bases,
                             param_const,generic,indirect,class_start,static,trait)


@lru_cache(maxsize=512)
def disk_entries(parser,path,stamp):
    tree = parser.parse(path.read_text(encoding='utf-8-sig'),path)
    return tuple(entries(Unit(tree,path)))


def collect(project,u):
    index = defaultdict(list)
    for name,item in entries(u):
        index[name].append(item)
    # The fast preprocessor records potential edges from both arms of #if.
    # A completed Clang TU provides the active include set for this buffer.
    active=set(u.header_active) if hasattr(u,'header_active') and not u.header_failed else None
    for path in u.tree.headers:
        if active is not None and path not in active:continue
        opened = project.index.units.get(str(path).casefold())
        try:
            rows = entries(opened) if opened else disk_entries(project.parser,path,path.stat().st_mtime_ns)
            for name,item in rows:
                index[name].append(item)
        except (ParseError,OSError,UnicodeError,RecursionError):
            continue
    return index


def class_members(index,items,owner):
    # Stop at the first declaring level. Do not merge unrelated classes
    # into the candidate set just because a field name is common.
    if not owner:
        return []
    heads = {owner[-1]}
    seen = set()
    while heads and len(seen)<48:
        found = [x for x in items if x.scope and x.scope[-1] in heads]
        if found:
            return found
        seen.update(heads)
        heads = {b for key in heads for tag in index.get(key,()) for b in tag.bases}-seen
    return []


def object_const(expr):
    fn = next((n for n in ancestry(expr) if n.kind=='FunctionDefinition'),None)
    return method_const(fn) if fn else None


def owner_hint(project,u,receiver,*,argument=False,depth=0):
    if not receiver or depth>10:
        return (),None
    if receiver.kind in ('BracedTypeConstruction','TypeConstruction'):
        spelling = receiver.text.split('{',1)[0].split('(',1)[0]
        return qualified(spelling if argument else spelling.split('<',1)[0]),False
    if receiver.kind in ('MemberExpression','CallExpression') and hasattr(u,'include_index'):
        call = receiver.kind=='CallExpression'
        expr = child(receiver,'baseExpression') if call else receiver
        if not expr:
            return (),None
        member = child(expr,'memberId')
        name = child(member or expr,'unqualifiedId')
        if not name:
            return (),None
        base,cv = owner_hint(project,u,child(expr,'baseExpression'),depth=depth+1)
        rows = [x for x in u.include_index.get(name.name,())
                if x.kind==('function' if call else 'field') and x.result]
        if base:
            typed = class_members(u.include_index,rows,base)
            if typed:
                rows = typed
        if call:
            argc = len(receiver.by_role('expressionList'))
            rows = [x for x in rows if x.minimum<=argc and (x.variadic or argc<=len(x.params))]
            if cv is not None and any(x.const==cv for x in rows):
                rows = [x for x in rows if x.const==cv]
        results = {x.result for x in rows}
        if len(results)==1:
            result = results.pop()
            qualifications = {x.result_const for x in rows}
            if len(qualifications)==1 and (call or qualifications=={True} or all(x.indirect for x in rows)):
                cv = qualifications.pop()
            elif call:
                cv = None
            return qualified(result if argument else result.split('<',1)[0]),cv
        return (),None
    if receiver.kind=='IdExpression':
        name = child(receiver,'unqualifiedId')
        if name:
            hits = project.index.resolve(u,name)
            if not hits and hasattr(u,'include_index') and not child(receiver,'nestedNameSpecifier'):
                scope = u.scopes[name].path
                fields = [x for x in u.include_index.get(name.name,())
                          if x.kind=='field' and scope[:len(x.scope)]==x.scope]
                if fields:
                    level = max(len(x.scope) for x in fields)
                    fields = [x for x in fields if len(x.scope)==level]
                    if len(fields)==1:
                        field = fields[0]
                        ty = field.result if argument else field.result.split('<',1)[0]
                        return qualified(ty),field.result_const or object_const(receiver)
            if len(hits)==1:
                decl = hits[0].node
                # Receiver lookup uses class names, but matching overload
                # arguments must preserve the specialization's arguments.
                spelling = type_name(decl)
                owner = qualified(spelling if argument else spelling.split('<',1)[0])
                const = any(n.kind=='ConstQualifier' for n in decl.children)
                # A constexpr object is const. A constexpr reference or
                # pointer does not make its referent or pointee const.
                d = declarator(decl)
                by_value = d is not None and not d.by_role('ptrOpList')
                if owner==('auto',) and hits[0].initializer:
                    value = child(hits[0].initializer,'expression')
                    if value and value.kind in ('CallExpression','BracedTypeConstruction','TypeConstruction'):
                        deduced,cv = owner_hint(project,u,value,argument=argument,depth=depth+1)
                        if deduced and 'auto' not in deduced:
                            return deduced,(const if by_value else cv)
                if by_value and any(n.kind=='ConstexprSpecifier' for n in decl.children):
                    const = True
                # Plain auto copies strip top-level cv qualifiers even if
                # the initializer is a dependent forwarding reference.
                if owner==('auto',) and by_value:
                    return (),const
                return owner,const if owner and 'auto' not in owner else None
    if receiver.kind=='ThisExpression':
        return u.scopes[receiver].path[-1:],object_const(receiver)
    return (),None


def template_owners(index,u,param,seen=()):
    """Follow explicit template-template arguments through local forwarding calls."""
    if param in seen or len(seen)>=12 or param.unit is not u:
        return set()
    template = param.node.parent
    fn = child(template,'declaration')
    if (param.node.kind not in ('TemplateTypeParameter','TemplatePackTypeParameter') or
            param.node.role!='templateParameterList'
            or not fn or fn.kind!='FunctionDefinition'):
        return set()
    slot = template.by_role('templateParameterList').index(param.node)
    if not hasattr(u,'explicit_calls'):
        u.explicit_calls = defaultdict(list)
        for node in u.binding_tree.root.walk('SimpleTemplateId'):
            if node.role=='unqualifiedId' and node.parent.role=='baseExpression' and node.parent.parent.kind=='CallExpression':
                u.explicit_calls[node.name].append(node)
    names = [s.name for s in u.declarations.values() if s.node is fn and s.kind=='function']
    if len(names)!=1:
        return set()
    owners = set()
    for call in u.explicit_calls.get(names[0],()):
        hits = index.resolve(u,call)
        if not any(s.node is fn for s in hits):
            continue
        args = call.by_role('templateArgumentList')
        if len(hits)!=1 or slot>=len(args):
            return set()
        spec = child(child(args[slot],'typeId'),'typeSpecifierList')
        arg = child(spec,'unqualifiedId')
        if not arg or arg.kind!='NameId' or spec.text!=args[slot].text:
            return set()
        actual = index.resolve(u,arg)
        if len(actual)!=1 or actual[0].unit is not u:
            return set()
        sym = actual[0]
        choices = {sym} if sym.kind=='class' else template_owners(index,u,sym,seen+(param,))
        if not choices:
            return set()
        owners.update(choices)
    return owners


def static_member(index,u,owner,name,seen=()):
    # Follow a single unambiguous inheritance chain. Member hiding or
    # competing partial specializations must not select a different body.
    if owner in seen or len(seen)>=12 or owner.unit is not u:
        return None
    scope = owner.scope.path+(owner.name,)
    items = u.table.get(scope,{}).get(name,())
    if items:
        if len(items)==1 and items[0].scope.node is owner.node and items[0].kind=='function':
            if any(n.kind=='StaticSpecifier' for n in items[0].node.children):
                return items[0]
        return None
    clause = child(owner.node,'baseClause')
    if not clause or len(clause.by_role('baseSpecifierList'))!=1:
        return None
    base = child(child(clause,'baseSpecifierList'),'unqualifiedId')
    parents = index.resolve(u,base) if base else []
    if len(parents)==1 and parents[0].kind=='class':
        return static_member(index,u,parents[0],name,seen+(owner,))


def dependent_call(index,u,prefix,name,call):
    template = child(prefix,'templateId')
    hits = index.resolve(u,template) if template else []
    if len(hits)!=1 or hits[0].node.kind not in ('TemplateTypeParameter','TemplatePackTypeParameter'):
        return []
    owners = template_owners(index,u,hits[0])
    targets = {static_member(index,u,owner,name) for owner in owners}
    if len(targets)==1 and None not in targets:
        target = targets.pop()
        params = function_params(target.node)
        argc = len(call.by_role('expressionList'))
        pack = bool(params and '...' in params[-1].text)
        required = sum(not child(p,'expression') for p in params)-int(pack)
        if required<=argc and (pack or argc<=len(params)):
            return [target.location()]
    return []


def inherited_field(index,u,name):
    """Follow each base path, respecting hiding and rejecting ambiguous subobjects."""
    scope = u.scopes[name]
    while scope and scope.kind!='class':
        scope = scope.parent
    if not scope or scope.names.get(name.name) or not child(scope.node,'baseClause'):
        return []
    pending = [scope]
    found = None
    for _ in range(48):
        if not pending:
            return [found.location()] if found else []
        current = pending.pop()
        matches = current.names.get(name.name)
        if matches:
            if found or len(matches)!=1 or matches[0].kind!='field':
                return []
            found = matches[0]
            continue
        clause = child(current.node,'baseClause')
        if clause:
            for base in clause.by_role('baseSpecifierList'):
                tag = child(base,'unqualifiedId')
                parents = index.resolve(u,tag) if tag and tag.kind=='NameId' else []
                if len(parents)!=1 or parents[0].unit is not u or parents[0].node.kind!='ClassSpecifier':
                    return []
                pending.append(u.scopes[parents[0].node])
    return []


def lookup(project,u,offset):
    if u.module or u.imports:
        return []
    name = next((n for n in u.node_at(offset) if n.kind in ('NameId','SimpleTemplateId','SimpleNestedNameSpecifier')
                 and name_start(n)==offset),None)
    if not name:
        try:
            return cpp_inactive.lookup(project,u,offset)
        except (ParseError,RecursionError):
            return []
    if offset in u.declarations:
        return []
    if name.kind in ('NameId','SimpleTemplateId'):
        types = cpp_type_links.lookup(project,u,name)
        if types:
            return types
    qualifier = name.kind=='SimpleNestedNameSpecifier'
    if not qualifier and name.parent.kind not in ('IdExpression','NamedTypeSpecifier','UsingDeclarator'):
        return []
    expr = name.parent
    receiver = None
    if expr.role=='memberId' and expr.parent.kind=='MemberExpression':
        expr = expr.parent
        receiver = child(expr,'baseExpression')
    call = expr.parent if expr.role=='baseExpression' and expr.parent.kind=='CallExpression' else None
    prefix = child(name if qualifier else name.parent,'nestedNameSpecifier')
    if receiver and call:
        concrete = cpp_type_links.instantiated_method(project,u,receiver,call,name.name)
        if concrete:
            return concrete
    if call and not receiver and prefix and prefix.kind=='TemplateNestedNameSpecifier':
        locations = dependent_call(project.index,u,prefix,name.name,call)
        if locations:
            return locations
    if not u.tree.headers and not receiver and not prefix:
        if not call and name.kind=='NameId' and expr.kind=='IdExpression':
            return inherited_field(project.index,u,name)
        return []
    if not hasattr(u,'include_index'):
        if getattr(u,'header_active',None) and name.name and not u.declarations.get(offset):
            if not hasattr(u,'include_names'):
                from cpp_navigation import source_names
                names={s.name for s in u.declarations.values()}
                for path in set(u.tree.headers).intersection(u.header_active):
                    try:
                        other=project.index.units.get(str(path).casefold())
                        if other:names.update(s.name for s in other.declarations.values())
                        else:names.update(source_names(path,path.stat().st_mtime_ns))
                    except (OSError,UnicodeError):continue
                u.include_names=names
            if name.name not in u.include_names:return []
        u.include_index = collect(project,u)
    if prefix and not receiver and expr.kind=='IdExpression':
        refined = cpp_trait_links.lookup(project.index,u,prefix,name.name,call)
        if refined is not None:
            return refined
    owner,const = owner_hint(project,u,receiver)
    if not u.tree.headers and receiver and (not owner or 'auto' in owner):
        return []
    scope = u.scopes[name].path
    kinds = ('field','variable','function','enumerator')
    if qualifier or name.parent.kind in ('NamedTypeSpecifier','UsingDeclarator'):
        kinds = ('class','enum','alias') if qualifier else (*kinds,'class','enum','alias')
    items = [x for x in u.include_index.get(name.name,())
             if x.kind in kinds
             and (x.file!=u.path or x.member or x.start<offset)
             and (not call or x.kind=='function')]
    if receiver:
        members = {x.scope for x in items if x.member}
        items = [x for x in items if x.scope in members]
    if prefix:
        path = tuple(n.name for n in qualifier_ids(prefix) if n.name)
        if path and not prefix.text.startswith('::'):
            path = project.index.expand_alias(u,u.scopes[name],offset,path)
        if path:
            exact = [x for x in items if x.scope[-len(path):]==path]
            if not exact:
                exact = class_members(u.include_index,items,path)
            if not exact:
                exact = [x for x in items if path[-1] in x.scope]
            if not exact:
                aliases = {y.result for y in u.include_index.get(path[-1],()) if y.kind=='alias'}
                exact = [x for x in items if x.scope and x.scope[-1] in aliases]
            items = exact
    if call:
        argc = len(call.by_role('expressionList'))
        # Default arguments can be supplied on the earlier declaration
        # even when the out-of-class implementation omits them.
        allowed = {(x.scope,x.params,x.param_const,x.const) for x in items
                   if x.minimum<=argc and (x.variadic or argc<=len(x.params))}
        items = [x for x in items if (x.scope,x.params,x.param_const,x.const) in allowed]
        if not argc and name.kind=='NameId':
            items = [x for x in items if not x.needs_template_args]
    if not items:
        return []
    if owner:
        typed = class_members(u.include_index,items,owner)
        if typed:
            items = typed
        elif not u.tree.headers:
            return []
    if receiver is None and not prefix:
        local = [x for x in items if scope[:len(x.scope)]==x.scope]
        if scope and not any(x.scope==scope for x in local):
            inherited = class_members(u.include_index,[x for x in items if x.member],scope)
            if inherited:
                # Keep out-of-class implementations from the same class.
                owners = {x.scope for x in inherited}
                local = [x for x in items if x.scope in owners]
        if not local and scope:
            local = [x for x in items if x.member and x.scope[-1:]==scope[-1:]]
        if local:
            depth = max(len(x.scope) for x in local)
            items = [x for x in local if len(x.scope)==depth]
            if call and all(x.member and x.scope==scope for x in items):
                fn = next((n for n in ancestry(name) if n.kind=='FunctionDefinition'),None)
                if fn and not any(n.kind=='StaticSpecifier' for n in fn.children):
                    const = method_const(fn)
    homes = [x for x in items if x.file==u.path]
    if homes:
        items = homes
    if len(items)>1:
        # Once the definition is visible, an earlier prototype is redundant.
        definitions = {(x.scope,x.params,x.param_const,x.const) for x in items if x.definition}
        items = [x for x in items if x.definition or (x.scope,x.params,x.param_const,x.const) not in definitions]
    if call and len(items)>1 and const is not None:
        compatible = [x for x in items if x.const==const]
        if compatible:
            items = compatible
    if call and len(items)>1:
        for i,arg in enumerate(call.by_role('expressionList')):
            actual,cv = owner_hint(project,u,arg,argument=True)
            if arg.kind=='IdExpression' and owner:
                ident = child(arg,'unqualifiedId')
                if ident:
                    constants = class_members(u.include_index,[x for x in u.include_index.get(ident.name,())
                                              if x.kind=='field' and x.scope==scope],owner)
                    if len(constants)==1 and (not actual or actual==('auto',)):
                        actual = qualified(constants[0].result)
            expression = arg
            if arg.kind=='IdExpression' and not actual:
                refs = project.index.resolve(u,child(arg,'unqualifiedId'))
                if len(refs)==1:
                    expression = child(refs[0].initializer,'expression')
            if expression and expression.kind=='LambdaExpression':
                accepted = [x for x in items if i<len(x.params) and x.params[i] in x.generic]
                if accepted:
                    items = accepted
                continue
            if not actual or 'auto' in actual:
                continue
            exact = [x for x in items if i<len(x.params) and qualified(x.params[i])==actual]
            if not exact and len(actual)>1:
                exact = [x for x in items if i<len(x.params) and qualified(x.params[i])==actual[-1:]]
            if exact:
                items = exact
                if cv is not None and all(x.param_const[i] is not None for x in items):
                    compatible = [x for x in items if x.param_const[i]==cv]
                    if compatible:
                        items = compatible
    return [x.location for x in items] if len(items)==1 else []
