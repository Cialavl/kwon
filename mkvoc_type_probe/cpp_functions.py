"""Source signatures for declaration/definition navigation, without instantiation."""
from typing import NamedTuple

from cpp23_syntax import LEX, closing
from cpp_symbols import ancestry, child, qualifier_ids


def tokens(text,env=None,omit=()):
    result = []
    for m in LEX.finditer(text):
        word = m[0]
        if m.start() in omit or word.startswith(('//','/*')):
            continue
        # A parameter named T must not rewrite unrelated obj.T or ns::T.
        if env and word in env and result[-2:] not in ([':',':'],['-','>']) and result[-1:]!=['.']:
            result.extend(env[word])
        else:
            result.append(word)
    return tuple(result)


def declarator_id(decl):
    core = child(decl,'coreDeclarator')
    while core and core.kind in ('ParameterPack','NestedDeclarator'):
        core = child(child(core,'declarator') or core,'coreDeclarator')
    return child(core,'declaratorId')


def param_name(param):
    if param.kind!='ParameterDeclaration':
        return param.name
    name = declarator_id(child(param,'declarator'))
    return name.text if name else None


def parameter_type(param,env):
    # Keep qualifiers on the referred-to type. Top-level cv on a by-value
    # parameter does not distinguish overloads.
    decl = child(param,'declarator')
    omitted = set()
    if decl:
        for p in (param,*decl.walk('ParameterDeclaration')):
            name = declarator_id(child(p,'declarator'))
            if name:
                omitted.add(name.start-decl.start)
    suffix = tokens(decl.text,env,omitted) if decl else ()
    spec = []
    cv = []
    for item in param.by_role('typeSpecifierList'):
        if item.kind in ('ConstQualifier','VolatileQualifier'):
            cv.append(item.text)
        else:
            spec.extend(tokens(item.text,env))
    if not suffix or suffix==('.','.','.'):
        cv.clear()
    while suffix and suffix[-1] in ('const','volatile'):
        suffix = suffix[:-1]
    return (*sorted(cv),*spec,*suffix)


def constraint(node,env):
    clause = child(node,'requiresClause')
    if not clause:
        return ()
    # Parameters local to a requires-expression have their own bindings.
    result = []
    pos = clause.start
    for i,expr in enumerate(clause.walk('RequiresExpression')):
        if expr.start<pos:
            continue
        result.extend(tokens(clause.tree.text[pos:expr.start],env))
        local = env.copy()
        params = child(expr,'parameterDeclarationClause')
        if params:
            for j,param in enumerate(params.by_role('parameterDeclarationList')):
                name = param_name(param)
                if name:
                    local[name] = (f'@r{i}.{j}',)
        result.extend(tokens(expr.text,local))
        pos = expr.end
    return (*result,*tokens(clause.tree.text[pos:clause.end],env))


def template_head(node,env,level):
    """Bind names by template level and position, skipping default arguments."""
    params,arguments = [],[]
    for i,param in enumerate(node.by_role('templateParameterList')):
        slot = f'@t{level}.{i}'
        pack = bool(param.attrs.get('ellipsisLoc'))
        if param.kind in ('TemplateTypeParameter','TemplatePackTypeParameter'):
            # Names in a template-template parameter end at its closing >.
            kind = ('template',template_head(param,env.copy(),slot)[0])
        elif param.kind=='TypenameTypeParameter':
            concept = child(param,'typeConstraint')
            kind = ('specified',tokens(concept.text,env)) if concept else ('type',)
        else:
            ty = parameter_type(param,env)
            pack = ty[-3:]==('.','.','.')
            kind = ('specified',ty[:-3] if pack else ty)
        params.append((kind,pack))
        name = param_name(param)
        if name:
            env[name] = (slot,)
        arguments.append((slot,'.','.','.') if pack else (slot,))
    return (tuple(params),constraint(node,env)),tuple(arguments)


def template_id(node,env):
    return tuple(tokens(arg.text,env) for arg in node.by_role('templateArgumentList'))


def template_context(symbol,ident):
    env,heads,owners = {},[],[]
    params = ()
    for node in reversed(list(ancestry(symbol.node.parent))):
        if node.kind=='TemplateDeclaration':
            head,params = template_head(node,env,len(heads))
            # An explicitly specialized class has no template prefix when
            # one of its ordinary members is defined outside the class.
            wrapped = child(node,'declaration')
            if not params and child(wrapped,'declSpecifierList') and any(
                    n.kind=='ClassSpecifier' for n in wrapped.by_role('declSpecifierList')):
                continue
            heads.append(head)
        elif node.kind=='ClassSpecifier':
            name = child(node,'unqualifiedId')
            if name and name.kind=='SimpleTemplateId':
                owners.append((name.name,template_id(name,env)))
            elif name and params:
                owners.append((name.name,params))
            params = ()
    for name in qualifier_ids(child(ident,'nestedNameSpecifier')):
        if name.kind=='SimpleTemplateId':
            owners.append((name.name,template_id(name,env)))
    return env,tuple(heads),tuple(owners)


def result_type(node,decl,chunk,env):
    trailing = child(chunk,'trailingReturnType')
    if trailing:
        ty = child(trailing,'typeId')
        return tokens(ty.text,env) if ty else tokens(trailing.text,env)
    parts = [n for n in node.by_role('declSpecifierList')
             if n.kind not in ('InlineSpecifier','StaticSpecifier','ConstexprSpecifier',
                               'ConstevalSpecifier','FriendSpecifier','ExternSpecifier')]
    return tuple(t for p in (*parts,*decl.by_role('ptrOpList')) for t in tokens(p.text,env))


class Signature(NamedTuple):
    heads: tuple
    owners: tuple
    specialization: tuple | None
    params: tuple
    variadic: bool
    qualifiers: tuple
    requires: tuple
    result: tuple


def namespace_prefixes(symbol,words):
    """Expand lexical namespace aliases separately in each signature."""
    if ':' not in words:
        return words
    unit = symbol.unit
    result = []
    for i,word in enumerate(words):
        if (words[i+1:i+3]==(':',':') and words[max(0,i-2):i]!=(':',':')
                and word.isidentifier()):
            path = symbol.scope.path
            while True:
                choices = [s for owner in (path,path+('@anonymous',))
                           for s in unit.table.get(owner,{}).get(word,()) if s.start<symbol.start]
                if choices:
                    if all(s.kind=='namespace alias' for s in choices):
                        targets = {tokens(s.node.text.partition('=')[2].partition(';')[0]) for s in choices}
                        if len(targets)==1:
                            result.extend(targets.pop())
                            word = None
                    break
                if not path:
                    break
                path = path[:-1]
        if word is not None:
            result.append(word)
    return tuple(result)


def signature(symbol):
    node = symbol.node
    if node.kind=='SimpleDeclaration':
        node = next((d for d in node.by_role('initDeclaratorList')
                     if d.start<=symbol.start<d.end),None)
    decl = child(node,'declarator')
    if not decl:
        return None
    chunk = next((n for n in decl.by_role('declaratorChunkList')
                  if n.kind=='FunctionDeclaratorChunk'),None)
    args = child(chunk,'parametersAndQualifiers')
    if not args:
        return None
    ident = declarator_id(decl)
    env,heads,owners = template_context(symbol,ident)
    target = child(ident,'unqualifiedId')
    specialization = template_id(target,env) if target and target.kind=='SimpleTemplateId' else None
    clause = child(args,'parameterDeclarationClause')
    params = []
    if clause:
        for i,param in enumerate(clause.by_role('parameterDeclarationList')):
            params.append(namespace_prefixes(symbol,parameter_type(param,env)))
            name = param_name(param)
            if name:
                env[name] = (f'@p{i}',)
    if params==[('void',)]:
        params.clear()
    variadic = bool(clause and clause.attrs.get('ellipsisLoc'))
    words = tokens(args.text)
    end = closing(words,0,'(',')')
    if end==len(words):
        return None
    qualifiers = []
    for word in words[end+1:]:
        if word not in ('const','volatile','&'):
            break
        qualifiers.append(word)
    # A dependent return type can distinguish SFINAE overloads.
    result = namespace_prefixes(symbol,result_type(symbol.node,decl,chunk,env)) if heads else ()
    return Signature(heads,owners,specialization,tuple(params),variadic,tuple(qualifiers),
                     constraint(node,env),result)


def alias_map(symbol,other,owners):
    """Collect unambiguous using aliases in the shared lexical owner only."""
    aliases = {}
    patterns = dict(owners)
    scope = symbol.scope.path
    prefix = ()
    for depth in range(len(scope)+1):
        path = scope[:depth]
        if path:
            name = path[-1]
            prefix += (name,)
            if name in patterns:
                prefix += ('<',)
                for i,arg in enumerate(patterns[name]):
                    prefix += ((',',) if i else ())+arg
                prefix += ('>',)
            prefix += (':',':')
        for unit in {symbol.unit,other.unit}:
            for name,group in unit.table.get(path,{}).items():
                for alias in group:
                    if alias.kind!='alias':
                        continue
                    ty = child(alias.node,'typeId')
                    if not ty:
                        continue
                    env,heads,classes = template_context(alias,None)
                    if owners[:len(classes)]!=classes:
                        continue
                    slots = ()
                    if alias.node.parent.kind=='TemplateDeclaration':
                        slots = tuple(f'@t{len(heads)-1}.{i}' for i in range(len(heads[-1][0])))
                    value = slots,tokens(ty.text,env)
                    # Support both member aliases and their dependent qualified spelling.
                    for key in ((name,),(*prefix,name)):
                        if aliases.setdefault(key,value)!=value:
                            aliases[key] = None
    return aliases


def expand_alias(words,aliases):
    """Expand a base type or an alias-template-id, preserving its declarator."""
    seen = set()
    while words:
        start = int(words[0]=='typename')
        key = next((k for k in aliases if words[start:start+len(k)]==k and
                    words[start+len(k):start+len(k)+2]!=(':',':')),None)
        if not key or key in seen or not aliases[key]:
            break
        seen.add(key)
        slots,body = aliases[key]
        end = start+len(key)
        if slots:
            if words[end:end+1]!=('<',):
                break
            stop = closing(words,end,'<','>')
            if stop==len(words):
                break
            args = []
            first,depth = end+1,0
            for i in range(first,stop+1):
                word = words[i]
                if i==stop or (word==',' and depth==0):
                    args.append(words[first:i])
                    first = i+1
                depth += (word in ('<','(','['))-(word in ('>',')',']'))
            if len(args)!=len(slots):
                break
            mapping = dict(zip(slots,args))
            body = tuple(t for word in body for t in mapping.get(word,(word,)))
            end = stop+1
        words = body+words[end:]
    return words


def same_signature(symbol,expected,other):
    actual = signature(other)
    if actual==expected:
        return True
    if not actual or actual._replace(params=expected.params,result=expected.result)!=expected:
        return False
    if len(actual.params)!=len(expected.params):
        return False
    aliases = alias_map(symbol,other,expected.owners)
    return all(a==b or expand_alias(a,aliases)==expand_alias(b,aliases)
               for a,b in zip((*actual.params,actual.result),(*expected.params,expected.result)))
