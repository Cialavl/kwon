"""User-defined implicit conversions between standard conversion sequences."""
from dataclasses import dataclass

from cpp_flow import Local, declarator, function_params, raw, template_params
from cpp_symbols import child
from ifc_cpp import Unsupported


@dataclass(frozen=True)
class UserConversion:
    function: object
    after: int


def compare_rank(a,b):
    # A standard conversion beats a user-defined conversion. Subsequent
    # conversions are comparable only when they use the same function.
    if isinstance(a,UserConversion):
        if not isinstance(b,UserConversion):
            return 1
        if a.function!=b.function:
            return 0
        a,b = a.after,b.after
    elif isinstance(b,UserConversion):
        return -1
    return (a>b)-(a<b)


def deleted(sym):
    body = child(sym.node,'functionBody')
    return bool(body and body.kind=='DeleteFunctionBody')


class Conversions:
    def __init__(self,rules):
        self.rules = rules
        self.flow = rules.flow
        self.active = set()

    def explicit(self,sym,env):
        spec = next((n for n in sym.node.children if n.kind=='ExplicitSpecifier'),None)
        if not spec:
            return False
        cond = child(spec,'expression')
        return not cond or self.rules.constraints.expression(sym.unit,cond,env)[0]

    def constructors(self,target,values,direct,category):
        if not isinstance(target,Local):
            return []
        result = []
        for sym in self.flow.fields(target).get(target.head.name,()):
            if sym.kind!='function' or sym.scope.node is not target.head.node:
                continue
            env = self.flow.class_env(target,sym)
            if not direct and self.explicit(sym,env):
                continue
            params = function_params(sym.node)
            if len(params)<len(values) or any(not child(p,'expression') for p in params[len(values):]):
                continue
            ranks = []
            for i,(param,value) in enumerate(zip(params,values)):
                decl = child(param,'declarator')
                ref = next((r.text for r in decl.by_role('ptrOpList') if r.kind=='ReferenceOperator'),'') if decl else ''
                cv = any(c.kind=='ConstQualifier' for c in param.children)
                if ref=='&' and not cv and category!=('lvalue',False) or ref=='&&' and category[0]=='lvalue':
                    break
                pattern = self.rules.pattern(sym.unit,param,template_params(sym),env)
                from cpp_resolution import match
                if match(pattern,value,env):
                    rank = 0
                else:
                    rank = self.rules.standard_conversion(value,pattern)
                if rank is None:
                    break
                ranks.append(rank)
                self.rules.bind_parameter(sym.unit,param,value,env)
            else:
                if all(p in env for p in template_params(sym)) and self.rules.constraints.check(sym,env) is not None:
                    result.append((tuple(ranks),sym))
        return result

    def operators(self,source,target,direct,category):
        if not isinstance(source,Local):
            return []
        result = []
        for name,group in self.flow.fields(source).items():
            if not name.startswith('operator'):
                continue
            for sym in group:
                decl = declarator(sym.node)
                conversion = next(decl.walk('ConversionFunctionId'),None) if decl else None
                if not conversion:
                    continue
                env = self.flow.class_env(source,sym)
                if not direct and self.explicit(sym,env):
                    continue
                quals = next(decl.walk('ParametersAndQualifiers'),None)
                cv = bool(quals and any(c.kind=='ConstQualifier' for c in quals.children))
                suffix = quals.text.split('noexcept')[0].rstrip() if quals else ''
                if (category[1] and not cv or suffix.endswith('&&') and category[0]=='lvalue'
                        or suffix.endswith('&') and not suffix.endswith('&&') and category[0]=='rvalue' and not cv):
                    continue
                node = conversion.one('typeId')
                if template_params(sym):
                    from cpp_resolution import match
                    if not match(self.rules.pattern(sym.unit,node,template_params(sym),env),target,env):
                        continue
                if self.rules.constraints.check(sym,env) is None:
                    continue
                ty = raw(self.flow.type_id(sym.unit,node,env))
                rank = self.rules.standard_conversion(ty,target)
                if rank is not None:
                    result.append(((int(cv and not category[1]),rank),sym))
        return result

    def resolve(self,source,target,category=('rvalue',False),direct=False):
        if not isinstance(source,Local) and not isinstance(target,Local):
            return None
        key = source,target,direct
        if key in self.active:
            raise Unsupported('recursive conversion')
        self.active.add(key)
        try:
            ctors = self.constructors(target,[source],direct,category)
            ops = self.operators(source,target,direct,category)
            if ctors and ops and not direct:
                return None
            choices = ctors or ops
            if not choices:
                return None
            best = min(r for r,_ in choices)
            tied = [s for r,s in choices if r==best]
            if len(tied)!=1 or deleted(tied[0]):
                return None
            return UserConversion(tied[0],0 if ctors else best[-1])
        finally:
            self.active.remove(key)
