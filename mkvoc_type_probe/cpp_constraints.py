"""Evaluate the supported constraint expressions and retain their atomic identities."""
import re
import operator

from cpp_expression_types import integer

from cpp_flow import EnumArgument, Local, raw, template_decl, template_params, function_params, specifier
from cpp_symbols import child
from ifc_cpp import T, Unsupported, check, single


INTEGRAL = {'bool','char','short','int','long','long long','unsigned','unsigned int',
            'unsigned short','unsigned long','unsigned long long','signed char','unsigned char',
            'wchar_t','char8_t','char16_t','char32_t'}
FLOATING = {'float','double','long double'}
TRUE = (frozenset(),)


def conjunction(left,right):
    check(len(left)*len(right)<=128,'constraint normalization limit')
    return tuple(a|b for a in left for b in right)


def atom(identity):
    return (frozenset((identity,)),)


class Constraints:
    def __init__(self,rules):
        self.rules = rules
        self.flow = rules.flow
        self.active = set()

    @staticmethod
    def numeric(value):
        return isinstance(value,T) and value.head in INTEGRAL|FLOATING

    def check(self,sym,env):
        result = TRUE
        for p in template_params(sym):
            constraint = child(p.node,'typeConstraint')
            if not constraint and p.kind=='template':
                # A concept imported from another buffer is not known during
                # parsing. Resolve the ambiguous "C T" in its current scope.
                spec = specifier(p.node)
                name = child(spec,'unqualifiedId')
                if name and any(s.kind=='concept' for s in self.flow.index.resolve(sym.unit,name)):
                    constraint = spec
                elif isinstance(env[p],EnumArgument):
                    enum = env[p].symbol.scope.node
                    if not spec or spec.kind!='AutoTypeSpecifier' and not (name and any(
                            s.node is enum for s in self.flow.index.resolve(sym.unit,name))):
                        return None
                elif not (isinstance(env[p],int) or isinstance(env[p],tuple)
                          and all(isinstance(item,int) for item in env[p])):
                    return None
            if constraint:
                for arg in env[p] if isinstance(env[p],tuple) else (env[p],):
                    ok,terms = self.concept(sym.unit,constraint,env,(arg,))
                    if not ok:
                        return None
                    result = conjunction(result,terms)
        if sym.kind=='function':
            for param in function_params(sym.node):
                constraint = child(specifier(param),'typeConstraint')
                if constraint:
                    ok,terms = self.concept(sym.unit,constraint,env,(env[param],))
                    if not ok:
                        return None
                    result = conjunction(result,terms)
        for owner in (template_decl(sym),sym.node,child(sym.node,'initDeclaratorList')):
            clause = child(owner,'requiresClause')
            if clause:
                ok,terms = self.expression(sym.unit,clause.one('expression'),env)
                if not ok:
                    return None
                result = conjunction(result,terms)
        return result

    def standard(self,name,args):
        value = args[0]
        name = {'is_integral_v':'integral','is_floating_point_v':'floating_point',
                'is_same_v':'same_as','is_convertible_v':'convertible_to'}.get(name,name)
        if name=='same_as' and len(args)==2:
            return value==args[1]
        if name=='derived_from' and len(args)==2:
            return (isinstance(value,Local) and isinstance(args[1],Local)
                    and self.rules.standard_conversion(value,args[1]) is not None)
        if name=='convertible_to' and len(args)==2:
            target = args[1]
            kind = 'lvalue' if isinstance(value,T) and value.head=='&' else 'rvalue'
            if isinstance(target,T) and target.head in ('&','&&'):
                if target.head=='&&' and kind=='lvalue':
                    return False
                inner = target.args[0]
                if target.head=='&' and not (isinstance(inner,T) and inner.head=='const'):
                    return kind=='lvalue' and value==target
            return self.rules.conversion(raw(value),raw(target),(kind,False)) is not None
        if name in ('constructible_from','is_constructible_v'):
            values = args[1:]
            if isinstance(value,Local):
                ctors = self.rules.conversions.constructors(value,values,True,('rvalue',False))
                if ctors:
                    from cpp_conversions import deleted
                    rank = min(r for r,_ in ctors)
                    matches = [s for r,s in ctors if r==rank]
                    return len(matches)==1 and not deleted(matches[0])
                if not values:
                    return not value.head.unit.scopes[value.head.node].names.get(value.head.name)
            return len(values)==1 and self.rules.conversion(values[0],value,direct=True) is not None
        check(len(args)==1,'standard concept arguments')
        key = value.head if isinstance(value,T) else ''
        if name in ('is_reference_v','is_lvalue_reference_v','is_rvalue_reference_v'):
            return key in {'is_reference_v':('&','&&'),'is_lvalue_reference_v':('&',),
                           'is_rvalue_reference_v':('&&',)}[name]
        if name=='is_pointer_v':
            return key=='*'
        if name=='is_const_v':
            return key=='const'
        if name=='is_arithmetic_v':
            return self.numeric(value)
        if name=='integral':
            return key in INTEGRAL
        if name=='floating_point':
            return key in FLOATING
        if name in ('signed_integral','unsigned_integral'):
            return key in INTEGRAL and (key.startswith('unsigned') or key=='bool')==(name=='unsigned_integral')
        raise Unsupported('unknown standard concept')

    def concept(self,u,n,env,implicit=()):
        name = child(n,'unqualifiedId') or n
        args = implicit+self.flow.arguments(u,name,env)
        ns = child(n,'nestedNameSpecifier')
        if ns and ns.text.strip()=='std::' and args:
            return self.standard(name.name,args),atom(('std',name.name,args))
        hits = self.flow.index.resolve(u,name)
        sym = single((s for s in hits if s.kind=='concept'),'concept')
        check(sym not in self.active,'recursive constraint')
        params = template_params(sym)
        check(len(params)==len(args),'concept argument count')
        self.active.add(sym)
        try:
            return self.expression(sym.unit,sym.node.one('expression'),dict(zip(params,args)))
        finally:
            self.active.remove(sym)

    def constant(self,u,n,env):
        self.flow.tick()
        if n.kind=='IntLiteralExpression':
            return integer(n.text)[0]
        if n.kind=='BoolLiteralExpression':
            return n.text=='true'
        if n.kind=='NestedExpression':
            return self.constant(u,n.one('expression'),env)
        if n.kind=='SizeofPackExpression':
            symbol = single(self.flow.index.lookup(u,u.scopes[n],n.start,n.name),'pack')
            check(isinstance(env.get(symbol),tuple),'unbound pack')
            return len(env[symbol])
        if n.kind in ('SizeofTypeExpression','SizeofExpression'):
            ty = (self.flow.type_id(u,n.one('typeId'),env) if n.kind=='SizeofTypeExpression'
                  else self.flow.expr(u,n.one('expression'),env))
            ty = raw(ty)
            sizes = {'bool':1,'char':1,'unsigned char':1,'signed char':1,'char8_t':1,'char16_t':2,
                     'wchar_t':2,'short':2,'unsigned short':2,'int':4,'unsigned int':4,'float':4,
                     'char32_t':4,'long':4,'unsigned long':4,'long long':8,'unsigned long long':8,
                     '*':8,'double':8,'long double':8}
            check(isinstance(ty,T) and ty.head in sizes,'unknown object layout')
            return sizes[ty.head]
        if n.kind=='IdExpression':
            hits = self.flow.index.resolve(u,n.one('unqualifiedId'))
            if len(hits)==1:
                s = hits[0]
                if s.kind=='template' and isinstance(env.get(s),int):
                    return env[s]
                if s.initializer and any(c.kind=='ConstexprSpecifier' for c in s.node.children):
                    check(s not in self.active,'recursive initializer')
                    self.active.add(s)
                    try:
                        return self.constant(s.unit,s.initializer.one('expression'),env)
                    finally:
                        self.active.remove(s)
            return self.concept(u,n,env)[0]
        op = n.attrs.get('opLoc')
        if n.kind=='UnaryExpression' and op in ('+','-','!','~'):
            return {'+':operator.pos,'-':operator.neg,'!':operator.not_,'~':operator.invert}[op](
                self.constant(u,n.one('expression'),env))
        if n.kind=='BinaryExpression':
            a = self.constant(u,n.one('leftExpression'),env)
            if op=='&&' and not a or op=='||' and a:
                return bool(a)
            b = self.constant(u,n.one('rightExpression'),env)
            if op in ('&&','||'):
                return bool(b)
            if op in ('/','%'):
                check(b!=0,'division by zero')
                quotient = abs(a)//abs(b)*(-1 if (a<0)!=(b<0) else 1)
                return quotient if op=='/' else a-quotient*b
            if op in ('<<','>>'):
                check(0<=b<64,'invalid shift')
                return a<<b if op=='<<' else a>>b
            functions = {'==':operator.eq,'!=':operator.ne,'>':operator.gt,'<':operator.lt,
                         '>=':operator.ge,'<=':operator.le,'+':operator.add,'-':operator.sub,
                         '*':operator.mul,'&':operator.and_,'|':operator.or_,'^':operator.xor}
            check(op in functions,'unsupported constant operator')
            check(max(a.bit_length(),b.bit_length())<=64,'constant computation limit')
            return functions[op](a,b)
        raise Unsupported('constant expression')

    def expression(self,u,n,env):
        self.flow.tick()
        op = n.attrs.get('opLoc')
        if n.kind=='NestedExpression':
            return self.expression(u,n.one('expression'),env)
        if n.kind=='BinaryExpression' and op in ('&&','||'):
            a,left = self.expression(u,n.one('leftExpression'),env)
            if op=='&&' and not a:
                return False,left
            if op=='||' and a:
                return True,left+atom(n.one('rightExpression'))
            b,right = self.expression(u,n.one('rightExpression'),env)
            if op=='&&':
                return a and b,conjunction(left,right)
            check(len(left)+len(right)<=128,'constraint normalization limit')
            return a or b,left+right
        identity = atom((n,tuple(v for p,v in env.items() if getattr(p,'kind',None)=='type parameter')))
        if n.kind in ('RightFoldExpression','LeftFoldExpression') and op in ('&&','||'):
            expr = n.one('expression')
            values = (self.expression(u,expr,sub)[0] for sub in self.flow.expand(u,expr,env))
            return (all(values) if op=='&&' else any(values)),identity
        if n.kind=='IdExpression':
            name = n.one('unqualifiedId')
            if name.kind=='SimpleTemplateId' or any(s.kind=='concept' for s in self.flow.index.resolve(u,name)):
                return self.concept(u,n,env)
        if n.kind=='UnaryExpression' and op=='!':
            return not self.expression(u,n.one('expression'),env)[0],identity
        if n.kind=='RequiresExpression':
            return self.requirements(u,n,dict(env)),identity
        return bool(self.constant(u,n,env)),identity

    def requirements(self,u,n,env):
        from ifc_bindings import UNKNOWN
        try:
            clause = child(n,'parameterDeclarationClause')
            for p in clause.by_role('parameterDeclarationList') if clause else ():
                value = self.flow.pointers(self.flow.spec(u,specifier(p),env),child(p,'declarator'))
                self.rules.bind_parameter(u,p,value,env)
            body = n.one('requirementBody')
            for item in body.by_role('requirementList'):
                if item.kind=='TypeRequirement':
                    self.flow.spec(u,item,env)
                    continue
                expr = item.one('expression')
                if item.kind=='NestedRequirement':
                    if not self.expression(u,expr,env)[0]:
                        return False
                    continue
                value = self.flow.expr(u,expr,env)
                if item.kind=='CompoundRequirement':
                    suffix = u.tree.text[expr.end:item.end].split('->',1)[0]
                    if re.search(r'\bnoexcept\b',suffix):
                        fn = self.rules.selected.get(expr)
                        if expr.kind=='CallExpression' and (not fn or not any(
                                e.text.replace(' ','') in ('noexcept','noexcept(true)')
                                for e in fn.node.walk('NoexceptSpecifier'))):
                            return False
                    target = child(item,'typeConstraint')
                    if target and not self.concept(u,target,env,(value,))[0]:
                        return False
                else:
                    check(item.kind=='SimpleRequirement','unknown requirement')
            return True
        except UNKNOWN:
            return False
