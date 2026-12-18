"""Refine dependent qualified names using a surrounding if constexpr branch."""
from dataclasses import dataclass

from cpp_flow import template_params
from cpp_symbols import ancestry, child, qualifier_ids


@dataclass(frozen=True)
class Trait:
    primary: bool
    pattern: tuple
    flags: tuple


def single_type(template):
    args = template.by_role('templateArgumentList')
    if len(args)!=1:
        return None
    spec = child(child(args[0],'typeId'),'typeSpecifierList')
    if spec and spec.kind=='NamedTypeSpecifier' and spec.text==args[0].text:
        return spec


def trait_info(sym):
    """Keep only source facts in the cached header index, not the header AST."""
    tag = child(sym.node,'unqualifiedId')
    if not tag:
        return None
    primary = tag.kind=='NameId'
    if primary and len(template_params(sym))!=1:
        return None
    flags = []
    names = sym.unit.scopes[sym.node].names
    for name,group in names.items():
        if len(group)!=1 or group[0].kind!='field':
            continue
        field = group[0]
        value = child(field.initializer,'expression')
        if not value or value.kind!='BoolLiteralExpression':
            continue
        spec = {n.kind for n in field.node.by_role('declSpecifierList')}
        if {'StaticSpecifier','ConstexprSpecifier'}<=spec:
            flags.append((name,value.text=='true'))
    clause = child(sym.node,'baseClause')
    if clause and 'value' not in names and len(clause.children)==1:
        base = child(clause,'baseSpecifierList')
        ident = child(base,'unqualifiedId')
        prefix = child(base,'nestedNameSpecifier')
        if (ident and ident.name in ('true_type','false_type') and prefix
                and prefix.text in ('std::','::std::')):
            flags.append(('value',ident.name=='true_type'))
    spec = single_type(tag)
    target = child(spec,'unqualifiedId')
    pattern = ()
    if target and target.kind=='SimpleTemplateId':
        prefix = child(spec,'nestedNameSpecifier')
        pattern = tuple(n.name for n in qualifier_ids(prefix))+(target.name,)
        if prefix and prefix.text.startswith('::'):
            pattern = ('',)+pattern
    return Trait(primary,pattern,tuple(flags))


def classes(entries,scope,path):
    """Resolve a relative class name in the nearest enclosing namespace."""
    if not path:
        return []
    pool = [x for x in entries.get(path[-1],()) if x.kind=='class']
    if path[0]=='':
        return [x for x in pool if x.scope==path[1:-1]]
    for i in range(len(scope),-1,-1):
        matches = [x for x in pool if x.scope==scope[:i]+path[:-1]]
        if matches:
            return matches
    return []


def template_key(index,u,prefix):
    template = child(prefix,'templateId')
    if not template:
        return None
    spec = single_type(template)
    arg = child(spec,'unqualifiedId')
    if not arg or arg.kind!='NameId' or child(spec,'nestedNameSpecifier'):
        return None
    refs = index.resolve(u,arg)
    if len(refs)!=1 or refs[0].kind not in ('alias','type parameter'):
        return None
    scope = u.scopes[template]
    path = tuple(n.name for n in qualifier_ids(child(prefix,'nestedNameSpecifier')))
    if prefix.text.startswith('::'):
        path = ('',)+path
    else:
        path = index.expand_alias(u,scope,template.start,path)
    return path+(template.name,),refs[0]


def guard(index,u,branch,prefix):
    stmt = branch.parent
    cond = child(stmt,'condition')
    if not cond or not stmt.attrs.get('constexprLoc'):
        return None
    truth = branch.role=='statement'
    if cond.kind=='UnaryExpression' and cond.text.startswith('!'):
        truth = not truth
        cond = child(cond,'expression')
    if not cond or cond.kind!='IdExpression':
        return None
    flag = child(cond,'unqualifiedId')
    key = template_key(index,u,child(cond,'nestedNameSpecifier'))
    if not flag or not key:
        return None
    path,arg = key
    direct = prefix.kind=='TemplateNestedNameSpecifier'
    if direct:
        if template_key(index,u,prefix)!=key:
            return None
    elif (prefix.kind!='SimpleNestedNameSpecifier' or child(prefix,'nestedNameSpecifier')
          or index.lookup(u,u.scopes[prefix],prefix.start,prefix.name)!=[arg]):
        return None
    variants = classes(u.include_index,u.scopes[cond].path,path)
    if not variants or any(not x.trait for x in variants):
        return None
    if sum(x.trait.primary for x in variants)!=1:
        return None
    # An unknown predicate cannot rule out a competing specialization.
    values = [dict(x.trait.flags).get(flag.name) for x in variants]
    if None in values:
        return None
    choices = [x for x,value in zip(variants,values) if value==truth]
    if len(choices)!=1:
        return []
    selected = choices[0]
    if direct:
        return [selected]
    if not selected.trait.pattern:
        return []
    return classes(u.include_index,selected.scope,selected.trait.pattern)


def lookup(index,u,prefix,name,call):
    """None allows normal lookup. An empty list denotes a known ambiguity."""
    for branch in ancestry(prefix):
        if (branch.role not in ('statement','elseStatement') or not branch.parent
                or branch.parent.kind!='IfStatement'):
            continue
        owners = guard(index,u,branch,prefix)
        if owners is None:
            continue
        if len(owners)!=1:
            return []
        owner = owners[0]
        items = [x for x in u.include_index.get(name,()) if x.member and x.static
                 and x.file==owner.file and x.class_start==owner.class_start]
        if call:
            argc = len(call.by_role('expressionList'))
            items = [x for x in items if x.kind=='function' and x.minimum<=argc
                     and (x.variadic or argc<=len(x.params))]
        return [items[0].location] if len(items)==1 else []
