"""Local class specialization, base lookup and overload ordering for one Flow."""
from collections import defaultdict
from dataclasses import dataclass
import re

from cpp23_syntax import LEX
from cpp_conversions import Conversions, UserConversion, compare_rank, deleted
from cpp_flow import EnumArgument, Local, raw, template_params, template_decl, declarator, function_params, specifier
from cpp_symbols import ancestry, child
from ifc_cpp import T, check, single, Unsupported


@dataclass(frozen=True)
class Wild:
    key: object


@dataclass(frozen=True)
class Expansion:
    key: object


def is_pack(p):
    return bool(p.node.attrs.get('ellipsisLoc') or any(p.node.walk('ParameterPack')))


@dataclass(frozen=True)
class Family:
    name: str
    args: tuple


def match(pattern,value,bindings):
    if isinstance(value,Expansion):
        return False
    """Directional deduction. Symbols on the right are rigid in partial ordering."""
    if isinstance(pattern,Wild):
        return bindings.setdefault(pattern.key,value)==value
    if isinstance(pattern,Family):
        if isinstance(value,Local):
            name = value.head.full
        elif isinstance(value,Family):
            name = value.name
        else:
            return False
        return pattern.name==name and matches(pattern.args,value.args,bindings)
    if isinstance(pattern,T) and isinstance(value,T) and pattern.head==value.head:
        return matches(pattern.args,value.args,bindings)
    return pattern==value


def matches(patterns,values,env):
    if patterns and isinstance(patterns[-1],Expansion):
        fixed = len(patterns)-1
        rest = tuple(values[fixed:])
        if env.setdefault(patterns[-1].key,rest)!=rest:
            return False
        patterns,values = patterns[:fixed],values[:fixed]
    return len(patterns)==len(values) and all(match(p,v,env) for p,v in zip(patterns,values))


def implies(left,right):
    # DNF clauses consist of sets of atomic constraint identities.
    return all(any(b<=a for b in right) for a in left)


@dataclass
class Candidate:
    sym: object
    env: dict
    patterns: tuple
    conditions: tuple
    ranks: tuple = ()
    generic: bool = True
    pack: bool = False

    def better(self,other):
        order = [compare_rank(a,b) for a,b in zip(self.ranks,other.ranks)]
        if any(order):
            return max(order)<=0
        if self.generic!=other.generic:
            return not self.generic
        if not matches(other.patterns,self.patterns,{}):
            return False
        if not matches(self.patterns,other.patterns,{}):
            return True
        if self.pack!=other.pack:
            return not self.pack
        return implies(self.conditions,other.conditions) and not implies(other.conditions,self.conditions)


def best(choices):
    return [a for a in choices if not any(b is not a and b.better(a) for b in choices)]


def object_kind(n):
    return 'private' if re.match(r'class\b',n.text) else 'public'


def combine_access(left,right):
    if 'private' in (left,right):
        return 'private'
    return 'protected' if 'protected' in (left,right) else 'public'


class Resolver:
    def __init__(self,flow):
        from cpp_constraints import Constraints
        self.flow = flow
        self.index = flow.index
        self.constraints = Constraints(self)
        self.conversions = Conversions(self)
        self.base_cache = {}
        self.members = {}
        self.owners = {}
        self.selected = {}

    def pattern(self,u,node,params,env):
        spec = specifier(node)
        check(spec,'type pattern')
        name = child(spec,'unqualifiedId')
        hits = self.index.resolve(u,name) if name else []
        if spec.kind in ('AutoTypeSpecifier','PlaceholderTypeSpecifier'):
            value = Wild(node)
        elif len(hits)==1 and hits[0] in params:
            value = Wild(hits[0])
        elif len(hits)==1 and hits[0].kind=='enumerator':
            value = EnumArgument(hits[0])
        elif name and name.kind=='SimpleTemplateId' and hits and all(s.kind=='class' for s in hits):
            value = Family(single({s.full for s in hits},'class name'),self.patterns(u,name,params,env))
        else:
            value = self.flow.spec(u,spec,env)
        return self.flow.pointers(value,child(node,'declarator'))

    def patterns(self,u,name,params,env):
        parts = []
        for arg in name.by_role('templateArgumentList'):
            if arg.kind=='TypeTemplateArgument':
                pat = self.pattern(u,arg.one('typeId'),params,env)
                if arg.text.rstrip().endswith('...'):
                    check(isinstance(pat,Wild),'unsupported pack pattern')
                    pat = Expansion(pat.key)
                parts.append(pat)
            elif arg.kind=='ExpressionTemplateArgument' and arg.one('expression').kind in (
                    'IntLiteralExpression','BoolLiteralExpression'):
                parts.append(self.constraints.constant(u,arg.one('expression'),env))
            else:
                raise Unsupported('template value pattern')
        return tuple(parts)

    def default_argument(self,param,env):
        default = child(param.node,'typeId')
        if default:
            return self.flow.type_id(param.unit,default,env)
        expr = child(param.node,'expression')
        check(expr,'missing template argument')
        return self.constraints.constant(param.unit,expr,env)

    def fill(self,params,args,outer):
        variadic = params and is_pack(params[-1])
        fixed = len(params)-bool(variadic)
        check(variadic or len(args)<=fixed,'template arity')
        for p in params[len(args):fixed]:
            args += (self.default_argument(p,{**outer,**dict(zip(params,args))}),)
        env = dict(zip(params,args))
        if variadic:
            env[params[-1]] = tuple(args[fixed:])
        return tuple(args),env

    def instantiate(self,targets,args,outer,owner=None):
        self.flow.tick()
        check(all(s.kind=='class' for s in targets),'class template')
        # Dependent uses in a template body can refer to a specialization
        # declared after the body, but before its use in this translation unit.
        if targets and outer and self.flow.point and targets[0].unit is self.flow.point[0]:
            first = targets[0]
            visible = first.unit.table.get(first.scope.path,{}).get(first.name,())
            targets = list(dict.fromkeys([*targets,*(s for s in visible if s.kind=='class'
                and s.start<=self.flow.point[1] and s.node.one('unqualifiedId').kind=='SimpleTemplateId')]))
        primary = [s for s in targets if s.node.one('unqualifiedId').kind=='NameId']
        if primary:
            head = single(primary,'primary template')
            params = template_params(head)
            args,_ = self.fill(params,args,outer)
        choices = []
        for s in targets:
            params = template_params(s)
            name = s.node.one('unqualifiedId')
            patterns = (tuple(Expansion(p) if is_pack(p) else Wild(p) for p in params) if s in primary
                        else self.patterns(s.unit,name,params,outer))
            env = {}
            if not matches(patterns,args,env) or any(p not in env for p in params):
                continue
            conditions = self.constraints.check(s,{**outer,**env})
            if conditions is not None:
                choices.append(Candidate(s,env,patterns,conditions,generic=bool(params)))
        selected = single(best(choices),'class specialization')
        return Local(selected.sym,args,tuple(selected.env.items()),owner)

    def bases(self,ty):
        if ty in self.base_cache:
            return self.base_cache[ty]
        sym = ty.head
        clause = child(sym.node,'baseClause')
        result = []
        if clause:
            start = clause.start
            for base in clause.by_role('baseSpecifierList'):
                words = [m[0] for m in LEX.finditer(sym.unit.tree.text,start,base.start)]
                access = next((w for w in words if w in ('public','protected','private')),object_kind(sym.node))
                parent = self.flow.spec(sym.unit,base,self.flow.class_env(ty))
                check(isinstance(parent,Local),'source base')
                result.append((parent,access,'virtual' in words))
                start = base.end
        self.base_cache[ty] = result
        return result

    def distance(self,ty,target,seen=(),path=()):
        if ty==target:
            return [(path,len(seen))]
        if not isinstance(ty,Local) or ty.head in seen:
            return []
        self.flow.tick()
        return [(p,d) for base,access,virtual in self.bases(ty) if access=='public'
                for p,d in self.distance(base,target,seen+(ty.head,),(base,) if virtual else path+(ty,base))]

    def conversion(self,ty,target,category=('rvalue',False),direct=False):
        rank = self.standard_conversion(ty,target)
        if rank is not None:
            return rank
        return self.conversions.resolve(ty,target,category,direct)

    def standard_conversion(self,ty,target):
        if ty==target:
            return 0
        if isinstance(ty,T) and isinstance(target,T):
            if ty.head=='*' and target.head=='*':
                if target.args==(T('void'),):
                    return 20
                ty,target = ty.args[0],target.args[0]
            elif self.constraints.numeric(ty) and self.constraints.numeric(target):
                return 1 if (target==T('int') and ty.head in ('char','bool','short') or
                             target==T('double') and ty.head=='float') else 2
        paths = self.distance(ty,target)
        if len({p for p,_ in paths})==1:
            return 2+min(d for _,d in paths)
        return None

    def inherited(self,ty,stack=()):
        if ty in self.members:
            return self.members[ty]
        self.flow.tick()
        cls = ty.head
        check(cls not in stack,'cyclic inheritance')
        access = object_kind(cls.node)
        levels,using = [],defaultdict(dict)
        for decl in cls.node.by_role('declarationList'):
            if decl.kind=='AccessDeclaration':
                access = decl.attrs['accessLoc']
                levels.append((decl.start,access))
            if decl.kind=='UsingDeclaration':
                for entry in decl.by_role('usingDeclaratorList'):
                    ns = child(entry,'nestedNameSpecifier')
                    name = child(entry,'unqualifiedId')
                    if ns and name:
                        key = ns.text.rstrip(':').split('<')[0].split('::')[-1]
                        using[name.name][key] = access
        direct = cls.unit.scopes[cls.node].names
        result = defaultdict(list)
        for name,group in direct.items():
            for sym in group:
                level = next((v for i,v in reversed(levels) if i<sym.start),object_kind(cls.node))
                result[name].append((sym,ty,level,()))
        sources = defaultdict(set)
        for base,access,virtual in self.bases(ty):
            for name,rows in self.inherited(base,stack+(cls,)).items():
                if name in using:
                    if base.head.name not in using[name]:
                        continue
                elif name in direct:
                    continue
                for sym,owner,level,path in rows:
                    if level=='private':
                        continue
                    via = using.get(name,{}).get(base.head.name,combine_access(level,access))
                    # A virtual base subobject is shared across both paths.
                    route = path if path and path[0]=='virtual' else (
                        ('virtual',base,*path) if virtual else (base,*path))
                    if sym.kind in ('alias','class','enum'):
                        route = ()
                    if name not in using:
                        sources[name].add((owner,route))
                    row = (sym,owner,via,route)
                    if row not in result[name]:
                        result[name].append(row)
        for name,paths in sources.items():
            if len(paths)>1:
                result[name] = []
        self.members[ty] = result
        return result

    def fields(self,ty,site=None):
        inside = site and ty.head.node in ancestry(site)
        result = {}
        for name,rows in self.inherited(ty).items():
            for sym,owner,level,_ in rows:
                if inside or level=='public':
                    result.setdefault(name,[]).append(sym)
                    self.owners[ty,sym] = owner
        return result

    def owner(self,ty,sym):
        return self.owners.get((ty,sym),ty)

    def associated(self,u,site,name,args):
        # Only associated namespaces participate. A class and its reachable
        # bases/template type arguments can contribute different namespaces.
        pending = [raw(t) for t in args]
        scopes,seen = set(),set()
        while pending:
            self.flow.tick()
            ty = pending.pop()
            if isinstance(ty,T) and ty.head in ('*','const','&','&&'):
                pending.extend(ty.args)
                continue
            if not isinstance(ty,Local) or ty in seen:
                continue
            seen.add(ty)
            owner = ty.head.scope
            while owner and owner.kind not in ('namespace','global'):
                owner = owner.parent
            if owner:
                scopes.add(owner.path)
            pending.extend(ty.args)
            pending.extend(base for base,_,_ in self.bases(ty))
        return [s for unit in self.index.visible(u) for path in scopes
                for s in unit.table.get(path,{}).get(name,()) if s.kind=='function'
                and (s.start<=site.start if unit is u else s.exported)]

    def adl(self,u,fn,ordinary,env,args=None):
        if (child(fn,'nestedNameSpecifier') or fn.kind!='IdExpression' or
                any(s.kind!='function' or s.scope.kind not in ('namespace','global') for s in ordinary)):
            return ordinary
        name = fn.one('unqualifiedId').name
        if args is None:
            args = [self.flow.expr(u,a,env) for a in fn.parent.by_role('expressionList')]
        if not any(isinstance(raw(a),Local) or isinstance(raw(a),T) and raw(a).head=='*' for a in args):
            return ordinary
        return list(dict.fromkeys([*ordinary,*self.associated(u,fn,name,args)]))

    @staticmethod
    def bind_parameter(u,p,value,env):
        env[p] = value
        for group in u.scopes[p].names.values():
            for s in group:
                if s.node is p:
                    env[s] = value

    def category(self,u,expr):
        if expr is None:
            return None,False
        if expr.kind=='NestedExpression':
            return self.category(u,child(expr,'expression'))
        if expr.kind=='IdExpression':
            hits = self.index.resolve(u,expr.one('unqualifiedId'))
            const = len(hits)==1 and any(c.kind in ('ConstQualifier','ConstexprSpecifier')
                                         for c in hits[0].node.children)
            return 'lvalue',const
        if expr.kind=='MemberExpression':
            return self.category(u,expr.one('baseExpression'))
        if expr.kind=='UnaryExpression' and expr.attrs.get('opLoc')=='*':
            return 'lvalue',False
        if expr in self.selected:
            decl = declarator(self.selected[expr].node)
            if decl and any(op.text=='&' for op in decl.by_role('ptrOpList')):
                return 'lvalue',False
        return 'rvalue',False

    def candidate(self,sym,args,outer,explicit,sites,caller,receiver):
        u,fn = sym.unit,sym.node
        formals = template_params(sym)
        params = function_params(fn)
        if len(explicit)>len(formals):
            return None
        env = {**outer,**dict(zip(formals,explicit))}
        ranks,patterns = [],[]
        if receiver:
            ty,base = receiver
            env.update(self.flow.class_env(ty,sym))
            if params and params[0].attrs.get('thisLoc'):
                args = [ty,*args]
                sites = [base,*sites]
            else:
                decl = declarator(fn)
                quals = next(decl.walk('ParametersAndQualifiers'),None) if decl else None
                cv = bool(quals and any(c.kind=='ConstQualifier' for c in quals.children))
                kind,const = self.category(caller,base)
                suffix = re.sub(r'\bnoexcept.*','',quals.text).rstrip() if quals else ''
                if const and not cv or (suffix.endswith('&&') and kind=='lvalue'
                        or suffix.endswith('&') and not suffix.endswith('&&') and kind=='rvalue' and not cv):
                    return None
                ranks.append(int(cv and not const))
        pack = bool(params and any(params[-1].walk('ParameterPack')))
        fixed = len(params)-int(pack)
        if len(args)>fixed and not pack or any(not child(p,'expression') for p in params[len(args):fixed]):
            return None
        generic = template_decl(sym) is not None
        for i,param in enumerate(params[:fixed]):
            spec = specifier(param)
            if not spec:
                raise Unsupported('parameter type')
            if spec.kind in ('AutoTypeSpecifier','PlaceholderTypeSpecifier'):
                generic = True
            if i>=len(args):
                value = self.flow.spec(u,spec,env)
                self.bind_parameter(u,param,self.flow.pointers(value,child(param,'declarator')),env)
                continue
            value = raw(args[i])
            pat = self.pattern(u,param,formals[len(explicit):],env)
            patterns.append(pat)
            ref = next((n.text for decl in param.by_role('declarator') for n in decl.by_role('ptrOpList')
                        if n.kind=='ReferenceOperator'),'')
            cv = any(c.kind=='ConstQualifier' for c in param.children)
            category,const = self.category(caller,sites[i] if i<len(sites) else None)
            forwarding = ref=='&&' and isinstance(pat,Wild) and not cv
            if (ref=='&' and not cv and (category=='rvalue' or const)
                    or ref=='&&' and not forwarding and category=='lvalue'):
                return None
            if match(pat,value,env):
                rank = 0
            elif isinstance(pat,(Wild,Family)):
                return None
            else:
                rank = self.conversion(value,pat,(category,const))
                if rank is None:
                    return None
                value = pat
            if isinstance(rank,UserConversion):
                if ref=='&' and not cv:
                    return None
                ranks.append(rank)
            else:
                ranks.append(rank*4+int(bool(ref and cv and not const)))
            self.bind_parameter(u,param,value,env)
        if pack:
            rest = tuple(args[fixed:])
            self.bind_parameter(u,params[-1],rest,env)
            for formal in formals:
                if '...' in formal.node.text:
                    env[formal] = rest
            patterns.extend(Wild((params[-1],i)) for i in range(len(rest)))
            ranks.extend([0]*len(rest))
        for p in formals:
            if p not in env:
                if child(p.node,'typeId') or child(p.node,'expression'):
                    env[p] = self.default_argument(p,env)
                elif is_pack(p):
                    env[p] = ()
                else:
                    return None
        terms = self.constraints.check(sym,env)
        if terms is None:
            return None
        return Candidate(sym,env,tuple(patterns),terms,tuple(ranks),generic,pack)

    def choose(self,caller,call,group,args,outer,explicit=(),receiver=None):
        self.flow.tick()
        sites = call.by_role('indexExpression' if call.kind=='SubscriptExpression' else 'expressionList')
        if call.kind=='BinaryExpression':
            sites = [call.one('rightExpression')]
            if not receiver:
                sites.insert(0,call.one('leftExpression'))
        candidates = []
        for sym in group:
            if sym.kind!='function':
                continue
            choice = self.candidate(sym,args,outer,explicit,sites,caller,receiver)
            if choice:
                candidates.append(choice)
        return best(candidates)

    def invoke(self,u,call,group,args,env,explicit=(),receiver=None):
        choice = single(self.choose(u,call,group,args,env,explicit,receiver),'viable overload')
        sym = self.selected[call] = choice.sym
        check(not deleted(sym),'deleted function')
        if sym.unit.module in self.flow.b.initial:
            return self.flow.b.declaration(sym)
        return self.flow.invoke(sym.unit,sym.node,args,choice.env,prepared=True)

    def navigation(self,u,name,hits,receiver=None):
        call = name.parent.parent
        if receiver:
            call = call.parent
        if (not call or call.kind!='CallExpression' or
                name.parent.role!='baseExpression' and not receiver):
            return hits
        args = [self.flow.expr(u,a,{}) for a in call.by_role('expressionList')]
        choices = self.choose(u,call,hits,args,{},self.flow.arguments(u,name,{}),receiver)
        return [c.sym for c in choices]

