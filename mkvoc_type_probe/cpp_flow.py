"""Demand-driven type flow for an editor request. No cross-revision AST cache."""
from dataclasses import dataclass, field

from cpp_symbols import Symbol, child, qualified, ancestry
import cpp_expression_types as scalar
from ifc_cpp import T, Unsupported, single, check
from ifc_overlay import string_parts


@dataclass(frozen=True)
class Local:
    head: Symbol
    args: tuple = ()
    bindings: tuple = field(default=(),compare=False,repr=False)
    owner: object = None


@dataclass(frozen=True)
class Template:
    targets: tuple


@dataclass(frozen=True)
class EnumArgument:
    symbol: Symbol


@dataclass(eq=False)
class Closure:
    unit: object
    node: object
    captured: dict


def raw(t):
    while isinstance(t,T) and t.head in ('const','&','&&') and t.args:
        t = t.args[0]
    return t


def specifier(node):
    return next((s for s in node.children if s.role in
                 ('typeSpecifier','declSpecifierList','typeSpecifierList')
                 and s.kind not in ('ConstQualifier','VolatileQualifier','StaticSpecifier',
                                    'InlineSpecifier','ConstexprSpecifier','ConstinitSpecifier')),None)


def template_decl(sym):
    parent = sym.node.parent
    if parent and parent.kind=='SimpleDeclaration':
        parent = parent.parent
    return parent if parent and parent.kind=='TemplateDeclaration' else None


def template_params(sym):
    parent = template_decl(sym)
    if not parent:
        return []
    unit = sym.unit
    if not hasattr(unit,'template_slots'):
        unit.template_slots = {}
    if parent not in unit.template_slots:
        params = []
        for n in parent.by_role('templateParameterList'):
            scope = unit.scopes[n]
            param = next((s for group in scope.names.values() for s in group if s.node is n),None)
            if not param and sym.kind=='class' and n.kind in (
                    'ParameterDeclaration','TypenameTypeParameter','TemplateTypeParameter','TemplatePackTypeParameter'):
                # Unnamed parameters consume arguments, but must never
                # introduce a user-visible identifier into this scope.
                kind = 'template' if n.kind=='ParameterDeclaration' else 'type parameter'
                param = Symbol(unit,scope,'',kind,n,n.start,n.end,False)
            if param:
                params.append(param)
        unit.template_slots[parent] = params
    return unit.template_slots[parent]


def declarator(fn):
    return (child(fn,'declarator') or child(fn,'lambdaDeclarator') or
            child(child(fn,'initDeclaratorList'),'declarator'))


def function_params(fn):
    decl = declarator(fn)
    clause = next(decl.walk('ParameterDeclarationClause'),None) if decl else None
    return clause.by_role('parameterDeclarationList') if clause else []


def returns(block,condition):
    stack = [block]
    while stack:
        node = stack.pop()
        if node.kind in ('LambdaExpression','FunctionDefinition','ClassSpecifier'):
            continue
        if node.kind=='IfStatement' and node.attrs.get('constexprLoc'):
            branch = child(node,'statement' if condition(node.one('condition')) else 'elseStatement')
            if branch:
                stack.append(branch)
        elif node.kind=='ReturnStatement':
            yield node.one('expression')
        else:
            stack.extend(reversed(node.children))


class Flow:
    def __init__(self,bindings):
        from cpp_resolution import Resolver
        self.b,self.index,self.g = bindings,bindings.index,bindings.g
        self.rules = Resolver(self)
        self.active = set()
        self.cache = {}
        self.point = None
        self.work = 0

    def tick(self):
        self.work += 1
        check(self.work<=5000,'deduction work budget')

    def symbol(self,sym,env):
        self.tick()
        if sym in env:
            return env[sym]
        if not self.active:
            self.point = (sym.unit,sym.start)
        # A recursive alias may visit the same declaration with successively
        # smaller packs or different template values. Only an identical
        # specialization in this chain is a cycle.
        key = (sym,tuple(env.items()),self.point) if env else sym
        if key in self.cache:
            return self.cache[key]
        check(key not in self.active,'cyclic symbol dependency')
        self.active.add(key)
        try:
            value = self.infer(sym,env)
            self.cache[key] = value
            return value
        finally:
            self.active.remove(key)

    def callback_parameter(self,sym,env):
        lam = next((n for n in ancestry(sym.node) if n.kind=='LambdaExpression'),None)
        check(lam and lam.parent.kind=='CallExpression','unbound lambda')
        call = lam.parent
        args = call.by_role('expressionList')
        index = function_params(lam).index(sym.node)
        slot = args.index(lam)
        fn = call.one('baseExpression')
        name = ''.join(fn.text.split())
        projection = slot==2 and name in ('std::ranges::min_element','std::ranges::max_element',
                                          'std::ranges::minmax_element')
        if index==0 and (projection or slot==1 and name in (
                'std::ranges::any_of','std::ranges::all_of','std::ranges::none_of',
                'std::ranges::find_if','std::ranges::find_if_not','std::ranges::for_each',
                'std::ranges::count_if')):
            ty = raw(self.expr(sym.unit,args[0],env))
            if isinstance(ty,Local):
                fields = self.fields(ty)
                value = single(fields.get('value_type',()),'range value type')
                return self.symbol(value,self.class_env(ty,value))
            check(self.g and isinstance(ty,T) and isinstance(ty.head,tuple) and ty.args,
                  'object range')
            if self.g.name(ty.head,True) in ('std::map','std::unordered_map','std::multimap',
                                            'std::unordered_multimap'):
                pair = single((r for r in self.b.imported_types('std').get('std::pair',())
                               if r[1]&31==10),'pair type')
                return T(pair,(T('const',(ty.args[0],)),ty.args[1]))
            check(self.g.name(ty.head,True) in ('std::vector','std::array','std::deque','std::list',
                  'std::span','std::basic_string','std::basic_string_view','std::forward_list'),
                  'range element')
            return ty.args[0]
        check(fn.kind=='IdExpression','free callback')
        callee = single(self.index.resolve(sym.unit,fn.one('unqualifiedId')),'callback overload')
        formal = function_params(callee.node)[slot]
        type_node = specifier(formal)
        check(type_node and ''.join(type_node.text.split()).startswith(
              ('std::function<','std::move_only_function<')),'callable signature')
        chunk = next(type_node.walk('FunctionDeclaratorChunk'),None)
        check(chunk,'callback prototype')
        clause = next(chunk.walk('ParameterDeclarationClause'),None)
        check(clause,'callback parameter list')
        param = clause.by_role('parameterDeclarationList')[index]
        return self.pointers(self.spec(callee.unit,specifier(param),env),declarator(param))

    def infer(self,sym,env):
        u,n = sym.unit,sym.node
        if sym.kind in ('function','field','alias') and u.module in self.b.initial:
            if sym.kind!='field' or not self.b.stale:
                return self.b.declaration(sym)
        if sym.kind=='function':
            return self.invoke(u,n,(),env)
        if sym.kind=='parameter' and specifier(n) and specifier(n).kind=='AutoTypeSpecifier':
            return self.callback_parameter(sym,env)
        if sym.kind=='class':
            return Local(sym,tuple(env[p] for p in template_params(sym)))
        if sym.kind=='forward':
            # A member type can be incomplete in its owning module. Resolve
            # the complete class using the imports at the point of use.
            context = getattr(self,'consumer',u)
            found = self.index.lookup(context,context.global_scope,len(context.tree.text),
                                      sym.name,sym.scope.path,True)
            complete = single((s for s in found if s.kind=='class'),'incomplete class')
            return self.symbol(complete,env)
        if sym.kind=='alias':
            return self.type_id(u,n.one('typeId'),env)
        if sym.kind=='capture':
            value = child(sym.initializer,'expression')
            if not value:
                value = single(sym.initializer.by_role('expressionList'),'capture initializer')
            return self.expr(u,value,env)
        if n.role=='rangeDeclaration':
            container = raw(self.expr(u,n.parent.one('rangeInitializer'),env))
            if isinstance(container,Local):
                items = self.fields(container)
                check('begin' in items and 'end' in items,'range members')
                element = self.symbol(single(items.get('value_type',()),'element alias'),
                                      self.class_env(container,items['value_type'][0]))
            else:
                check(self.g and isinstance(container,T),'range type')
                scope,_ = self.g.scope(container)
                check(all(any(self.g.members(scope,16,k)) for k in ('begin','end')),'range members')
                element = self.g.nested(container,'value_type')
            if sym.kind!='binding':
                return element
        if sym.kind=='binding':
            owner = raw(element if n.role=='rangeDeclaration' else
                        self.expr(u,child(sym.initializer,'expression'),env))
            check(isinstance(owner,Local),'aggregate binding')
            fields = [field for group in self.fields(owner).values()
                      for field in group if field.kind=='field']
            names = n.by_role('bindingList')
            check(len(fields)==len(names),'binding count')
            i = next(i for i,item in enumerate(names) if item.start==sym.start)
            return self.symbol(fields[i],self.class_env(owner,fields[i]))
        spec = specifier(n)
        if spec and spec.kind in ('AutoTypeSpecifier','DecltypeAutoSpecifier') and sym.initializer:
            init = child(sym.initializer,'expression')
            if not init:
                init = single(sym.initializer.by_role('expressionList'),'initializer')
            return self.expr(u,init,env)
        if sym.kind=='field' and u.module in self.b.initial:
            # An edited imported alias can replace the stored field type.
            # Keep the field's own declarator (e.g. pointer to an alias).
            name = child(spec,'unqualifiedId')
            targets = self.index.resolve(u,name) if name and name.kind=='NameId' else []
            if len(targets)!=1 or targets[0].kind!='alias':
                return self.b.declaration(sym)
        check(sym.kind in ('field','variable','parameter'),'not an object')
        value = self.spec(u,spec,env)
        decl = child(n,'declarator')
        for item in n.by_role('initDeclaratorList'):
            if item.start<=sym.start<item.end:
                decl = child(item,'declarator')
        return self.pointers(value,decl)

    @staticmethod
    def pointers(t,decl):
        if decl:
            for op in decl.by_role('ptrOpList'):
                if op.text.strip()=='*':
                    t = T('*',(t,))
        return t

    def type_id(self,u,node,env):
        value = self.spec(u,specifier(node),env)
        if any(s.kind=='ConstQualifier' for s in node.children):
            value = T('const',(value,))
        decl = child(node,'declarator')
        if decl:
            for op in decl.by_role('ptrOpList'):
                if op.text in ('*','&','&&'):
                    value = T(op.text,(value,))
        return value

    def expand(self,u,node,env):
        packs = {s for n in node.walk('NameId') for s in self.index.resolve(u,n)
                 if isinstance(env.get(s),tuple)}
        count = single({len(env[s]) for s in packs},'matching argument packs')
        return [{**env,**{p:env[p][i] for p in packs}} for i in range(count)]

    def arguments(self,u,name,env):
        parts = []
        for arg in name.by_role('templateArgumentList'):
            if arg.kind=='ExpressionTemplateArgument':
                literal = arg.one('expression')
                parts.append(self.rules.constraints.constant(u,literal,env))
            else:
                check(arg.kind=='TypeTemplateArgument','template argument')
                type_id = arg.one('typeId')
                if arg.text.rstrip().endswith('...'):
                    parts.extend(self.type_id(u,type_id,values) for values in self.expand(u,arg,env))
                    continue
                nested = child(specifier(type_id),'unqualifiedId')
                if nested and nested.kind=='NameId':
                    hits = self.index.resolve(u,nested)
                    if len(hits)==1 and hits[0].kind=='enumerator':
                        parts.append(EnumArgument(hits[0]))
                        continue
                    if len(hits)==1 and hits[0].kind=='template' and hits[0] in env:
                        parts.append(env[hits[0]])
                        continue
                    if hits and all(s.kind in ('class','alias') and template_decl(s) for s in hits):
                        parts.append(Template(tuple(hits)))
                        continue
                parts.append(self.type_id(u,type_id,env))
        return tuple(parts)

    def spec(self,u,node,env):
        check(node,'no type specifier')
        if node.kind=='DecltypeSpecifier':
            return self.expr(u,node.one('expression'),env)
        if node.kind in ('IntegralTypeSpecifier','FloatingPointTypeSpecifier','SizeTypeSpecifier','SignTypeSpecifier'):
            return scalar.fundamental(node)
        if node.kind=='VoidTypeSpecifier':
            return T(node.text)
        check(node.kind in ('NamedTypeSpecifier','TypenameSpecifier','BaseSpecifier','TypeRequirement'),
              ('unresolved type',node.kind))
        name = node.one('unqualifiedId')
        ns = child(node,'nestedNameSpecifier')
        if ns and ns.kind in ('DecltypeNestedNameSpecifier','TemplateNestedNameSpecifier'):
            return self.nested(u,name,env)[1]
        targets = self.index.resolve(u,name)
        if not targets and ns and ns.kind=='SimpleNestedNameSpecifier':
            owner = self.index.lookup(u,u.scopes[name],name.start,ns.name)
            if len(owner)==1 and owner[0].kind in ('alias','class','type parameter'):
                return self.nested(u,name,env)[1]
        if not targets:
            if ns and ns.text=='std::' and name.name in (
                    'remove_cvref_t','remove_reference_t','remove_const_t','remove_pointer_t','add_pointer_t'):
                ty = single(self.arguments(u,name,env),'unary type trait')
                if name.name=='remove_cvref_t':
                    return raw(ty)
                if name.name=='add_pointer_t':
                    return T('*',(ty,))
                tags = {'remove_reference_t':('&','&&'),'remove_const_t':('const',),'remove_pointer_t':('*',)}
                return ty.args[0] if isinstance(ty,T) and ty.head in tags[name.name] else ty
            return self.b.imported_specialization(self.b.imported_type(u,name),self.arguments(u,name,env))
        if len(targets)==1 and isinstance(env.get(targets[0]),Template):
            targets = env[targets[0]].targets
        if name.kind=='SimpleTemplateId' and all(s.kind=='class' for s in targets):
            return self.rules.instantiate(targets,self.arguments(u,name,env),env)
        sym = single(targets,'named type')
        if name.kind=='SimpleTemplateId':
            args = self.arguments(u,name,env)
            params = template_params(sym)
            _,bindings = self.rules.fill(params,args,env)
            env = {**env,**bindings}
            check(self.rules.constraints.check(sym,env) is not None,'alias constraints')
        return self.symbol(sym,env)

    def fields(self,ty,site=None):
        return self.rules.fields(ty,site)

    def class_env(self,ty,sym=None):
        if sym:
            ty = self.rules.owner(ty,sym)
        result = self.class_env(ty.owner) if ty.owner else {}
        result.update(ty.bindings or zip(template_params(ty.head),ty.args))
        return result

    def nested(self,u,name,env):
        ns = name.parent.one('nestedNameSpecifier')
        if ns.kind=='DecltypeNestedNameSpecifier':
            ty = self.spec(u,ns.one('decltypeSpecifier'),env)
        elif ns.kind=='TemplateNestedNameSpecifier':
            templ = ns.one('templateId')
            prefix = child(ns,'nestedNameSpecifier')
            if prefix and prefix.kind in ('TemplateNestedNameSpecifier','DecltypeNestedNameSpecifier'):
                ty = self.nested(u,templ,env)[1]
            else:
                targets = (self.index.lookup(u,u.scopes[templ],templ.start,templ.name,qualified(prefix.text))
                           if prefix else self.index.resolve(u,templ))
                args = self.arguments(u,templ,env)
                if targets:
                    if len(targets)==1 and targets[0].kind=='alias':
                        alias = targets[0]
                        _,values = self.rules.fill(template_params(alias),args,env)
                        ty = self.symbol(alias,{**env,**values})
                    else:
                        ty = self.rules.instantiate(targets,args,env)
                else:
                    ty = self.b.imported_specialization(self.b.imported_type(u,templ),args)
        else:
            check(ns.kind=='SimpleNestedNameSpecifier','simple qualifier')
            path = qualified(ns.text)
            check(path,'type qualifier')
            alias = single(self.index.lookup(u,u.scopes[name],name.start,path[-1],path[:-1]),'type qualifier')
            check(alias.kind in ('alias','class','type parameter'),'type qualifier')
            ty = self.symbol(alias,env)
        ty = raw(ty)
        if isinstance(ty,Local):
            members = self.fields(ty).get(name.name,())
            if members and all(s.kind=='class' for s in members):
                value = self.rules.instantiate(members,self.arguments(u,name,env),
                                               self.class_env(ty,members[0]),ty)
                return dict(**value.head.location(),full=value.head.full),value
            member = single(members,'source alias')
            check(member.kind in ('alias','class'),'member type')
            values = self.class_env(ty,member)
            if name.kind=='SimpleTemplateId':
                _,bound = self.rules.fill(template_params(member),self.arguments(u,name,env),values)
                values.update(bound)
            return dict(**member.location(),full=member.full),self.symbol(member,values)
        check(self.g and isinstance(ty,T),'IFC type')
        scope,outer = self.g.scope(ty)
        decl = single(self.g.members(scope,8,name.name),'member alias')
        return self.b.location(decl),self.g.alias(decl,(),outer)

    def bind_pattern(self,u,spec,value,env):
        if not spec or spec.kind!='NamedTypeSpecifier':
            return
        name = child(spec,'unqualifiedId')
        if not name:
            return
        hits = self.index.resolve(u,name)
        if len(hits)==1 and hits[0].kind=='type parameter':
            param = hits[0]
            check(param not in env or env[param]==value,'template argument mismatch')
            env[param] = value
        elif name.kind=='SimpleTemplateId' and isinstance(value,Local):
            check(hits==[value.head],'template parameter head')
            args = name.by_role('templateArgumentList')
            check(len(args)==len(value.args),'template argument count')
            for pat,v in zip(args,value.args):
                self.bind_pattern(u,specifier(pat.one('typeId')),v,env)

    def invoke(self,u,fn,args,outer,prepared=False):
        self.tick()
        check(fn.kind in ('FunctionDefinition','LambdaExpression','SimpleDeclaration'),'callable')
        instance = (fn,tuple(outer.items()))
        check(instance not in self.active,'recursive auto return')
        env = dict(outer)
        params = [] if prepared else function_params(fn)
        if prepared:
            args = ()
        if params and any(params[-1].walk('ParameterPack')):
            fixed = len(params)-1
            check(len(args)>=fixed,'source pack arity')
            args = [*args[:fixed],tuple(args[fixed:])]
        check(len(params)==len(args),'source call arity')
        for param,value in zip(params,args):
            self.bind_pattern(u,specifier(param),value,env)
            for group in u.scopes[param].names.values():
                for symbol in group:
                    if symbol.node is param:
                        env[symbol] = value
        decl = declarator(fn)
        if decl:
            trailing = next(decl.walk('TrailingReturnType'),None)
            if trailing:
                return self.type_id(u,trailing.one('typeId'),env)
        spec = specifier(fn)
        if spec and spec.kind not in ('AutoTypeSpecifier','DecltypeAutoSpecifier'):
            return self.pointers(self.spec(u,spec,env),decl)
        body = child(fn,'functionBody') or child(fn,'statement')
        check(body,'no function body')
        self.active.add(instance)
        try:
            def condition(expr):
                return self.rules.constraints.expression(u,expr,env)[0]
            values = [self.expr(u,expr,env) if expr else T('void')
                      for expr in returns(body,condition)]
            if not values:
                return T('void')
            check(values and all(v==values[0] for v in values),'no unique return type')
            return values[0]
        finally:
            self.active.remove(instance)

    def receiver(self,u,node,env):
        if not hasattr(self,'consumer'):
            self.consumer = u
        value = raw(self.expr(u,node,env))
        member = node.parent
        if (member and member.kind=='MemberExpression' and member.attrs.get('accessLoc')=='->'):
            if self.g and isinstance(value,T) and isinstance(value.head,tuple):
                if self.g.name(value.head,True) in ('std::unique_ptr','std::shared_ptr') and value.args:
                    return raw(value.args[0])
                value = self.b.declared_result(value,'operator->',())
            check(isinstance(value,T) and value.head=='*','pointer receiver')
            return raw(value.args[0])
        return value

    def member(self,u,node,env,args=None):
        ty = self.receiver(u,node.one('baseExpression'),env)
        target = node.one('memberId').one('unqualifiedId')
        name = target.name
        if isinstance(ty,Local):
            group = self.fields(ty,node).get(name,())
            if args is None:
                sym = single(group,'source member')
                return self.symbol(sym,self.class_env(ty,sym))
            return self.rules.invoke(u,node.parent,group,args,env,self.arguments(u,target,env),
                                     (ty,node.one('baseExpression')))
        check(self.g and isinstance(ty,T),'member type')
        ty,scope = self.b.member_owner(ty,name)
        if args is not None:
            if not any(self.g.members(scope,10,name)):
                if sum(1 for _ in self.g.members(scope,16,name))>1:
                    return self.b.declared_result(ty,name,args)
            return self.g.member_call(ty,name,args,self.arguments(u,target,env))
        check(any(self.g.externally_visible(ref) for ref in self.g.members(scope,4,name)),
              'inaccessible imported field')
        return self.g.field_value(ty,name).ty

    def call(self,u,node,env):
        fn = node.one('baseExpression')
        args = []
        for arg in node.by_role('expressionList'):
            if arg.kind!='PackExpansionExpression':
                args.append(self.expr(u,arg,env))
                continue
            expr = arg.one('expression')
            packs = {s for n in expr.walk('NameId') for s in self.index.resolve(u,n)
                     if isinstance(env.get(s),tuple)}
            sizes = {len(env[p]) for p in packs}
            for i in range(single(sizes,'matching parameter packs')):
                args.append(self.expr(u,expr,{**env,**{p:env[p][i] for p in packs}}))
        if fn.kind=='MemberExpression':
            return self.member(u,fn,env,args)
        if fn.kind=='IdExpression':
            name = fn.one('unqualifiedId')
            hits = self.rules.adl(u,fn,self.index.resolve(u,name),env,args)
            if hits:
                if all(s.kind=='function' for s in hits):
                    if len(hits)==1 and hits[0].unit.module in self.b.initial:
                        return self.b.declaration(hits[0])
                    return self.rules.invoke(u,node,hits,args,env,self.arguments(u,name,env))
                if all(s.kind=='class' for s in hits):
                    return self.rules.instantiate(hits,self.arguments(u,name,env),env)
                sym = single(hits,'source call')
                target = self.symbol(sym,env)
            elif fn.text=='std::move' or fn.text.startswith('std::forward<'):
                return single(args,'forwarded argument')
            else:
                ref = single(self.b.imported_call(u,fn),'imported function')
                if ref[1]&31==10:
                    explicit = self.arguments(u,name,env)
                    return self.g.projection(ref,{},args,explicit)
                return self.b.function_result(ref,len(args))
        else:
            target = self.expr(u,fn,env)
        check(isinstance(target,Closure),'unresolved callable')
        return self.invoke(target.unit,target.node,args,target.captured)

    def expr(self,u,n,env):
        self.tick()
        check(n,'missing expression')
        k = n.kind
        if k=='IdExpression':
            name = n.one('unqualifiedId')
            sym = single(self.index.resolve(u,name),'identifier')
            return self.symbol(sym,env)
        if k=='ThisExpression':
            owner = next((p for p in ancestry(n) if p.kind=='ClassSpecifier'),None)
            check(owner,'enclosing class')
            sym = u.declarations[owner.one('unqualifiedId').start]
            return T('*',(self.symbol(sym,env),))
        if k in ('NestedExpression','EqualInitializer'):
            return self.expr(u,n.one('expression'),env)
        if k=='LambdaExpression':
            return Closure(u,n,env)
        if k=='CallExpression':
            return self.call(u,n,env)
        if k=='MemberExpression':
            return self.member(u,n,env)
        if k in ('CppCastExpression','CastExpression','VaArgExpression'):
            return self.type_id(u,n.one('typeId'),env)
        if k in ('SizeofTypeExpression','SizeofExpression','SizeofPackExpression','AlignofTypeExpression'):
            return T('unsigned long long')
        if k in ('RightFoldExpression','LeftFoldExpression','FoldExpression'):
            op = n.attrs.get('opLoc')
            values = []
            for item in n.children:
                has_pack = any(isinstance(env.get(s),tuple) for part in item.walk('NameId')
                               for s in self.index.resolve(u,part))
                frames = self.expand(u,item,env) if has_pack else [env]
                values.extend(raw(self.expr(u,item,frame)) for frame in frames)
            if not values and op in ('&&','||'):
                return T('bool')
            check(values and all(isinstance(v,T) for v in values),'unsupported fold operands')
            right = k=='RightFoldExpression'
            if right:
                values.reverse()
            result = values[0]
            for value in values[1:]:
                result = scalar.binary(op,value,result) if right else scalar.binary(op,result,value)
            return result
        if k in ('RequiresExpression','NoexceptExpression'):
            return T('bool')
        if k=='BinaryExpression':
            left = raw(self.expr(u,n.one('leftExpression'),env))
            right = raw(self.expr(u,n.one('rightExpression'),env))
            op = n.attrs.get('opLoc')
            if isinstance(left,Local) or isinstance(right,Local):
                name = 'operator'+(op or '')
                members = self.fields(left,n).get(name,()) if isinstance(left,Local) else ()
                free = self.index.lookup(u,u.scopes[n],n.start,name)
                free = list(dict.fromkeys([*free,*self.rules.associated(u,n,name,(left,right))]))
                check(not (members and free),'mixed operator candidates')
                if members:
                    return self.rules.invoke(u,n,members,[right],env,receiver=(left,n.one('leftExpression')))
                return self.rules.invoke(u,n,free,[left,right],env)
            check(isinstance(left,T) and isinstance(right,T),'binary operand type')
            return scalar.binary(op,left,right)
        if k=='ConditionalExpression':
            left = self.expr(u,n.one('iftrueExpression'),env)
            right = self.expr(u,n.one('iffalseExpression'),env)
            if raw(left)==raw(right):
                return left
            check(isinstance(raw(left),T) and isinstance(raw(right),T),'conditional with different types')
            return scalar.common(raw(left),raw(right))
        if k=='SubscriptExpression':
            owner = raw(self.expr(u,n.one('baseExpression'),env))
            args = [self.expr(u,a,env) for a in n.by_role('indexExpression')]
            if isinstance(owner,Local):
                group = self.fields(owner,n).get('operator[]',())
                return self.rules.invoke(u,n,group,args,env,receiver=(owner,n.one('baseExpression')))
            check(self.g and isinstance(owner,T),'subscript type')
            if args and all(v==T('int') for v in args):
                return self.b.declared_result(owner,'operator[]',args)
            return self.b.subscript(owner,single(args,'IFC subscript'))
        if k in ('BracedTypeConstruction','TypeConstruction'):
            spec = n.one('typeSpecifier')
            if spec.kind=='AutoTypeSpecifier':
                items = child(n,'bracedInitList') or n
                return self.expr(u,items.one('expressionList'),env)
            return self.spec(u,spec,env)
        if k=='UnaryExpression':
            value = raw(self.expr(u,n.one('expression'),env))
            op = n.attrs.get('opLoc')
            if op=='*' and isinstance(value,T) and value.head=='*':
                return value.args[0]
            if op=='&':
                return T('*',(value,))
            if op=='!' and isinstance(value,T):
                return T('bool')
            if op in ('+','-','~') and self.rules.constraints.numeric(value):
                return scalar.promoted(value)
        if k in ('UserDefinedStringLiteralExpression','StringLiteralExpression'):
            parts = n.by_role('literalPart')
            if parts:
                text = ''.join(string_parts(item.expanded)[0] for item in parts)
                suffix = n.attrs['suffix']
            else:
                text,suffix = string_parts(n.expanded)
            if k=='StringLiteralExpression':
                return text
            module = self.b.literal_module(tuple(u.imports),suffix,u)
            return self.g.fresh_arg(module,suffix,text).ty
        if k=='IntLiteralExpression':
            return scalar.integer(n.expanded)[1]
        if k=='NullptrLiteralExpression':
            return T('std::nullptr_t')
        if k=='CharLiteralExpression':
            return T({'u8':'char8_t','L':'wchar_t','u':'char16_t','U':'char32_t'}.get(
                n.text.partition("'")[0],'char'))
        if k=='BoolLiteralExpression':
            return T('bool')
        if k=='FloatLiteralExpression':
            return T({'f':'float','l':'long double'}.get(n.text[-1:].lower(),'double'))
        raise Unsupported(('unhandled expression',k))
