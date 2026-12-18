"""Resolve imported IFC call sites and re-evaluate return types from a body-only edit.
Targeted subset: by-value factory calls, member calls, and one trailing parameter pack.
"""
from collections import defaultdict
from dataclasses import dataclass
from functools import cache
from hashlib import sha256
import struct

from ifc_cpp import T, Unsupported, check, single
from ifc_eval import NoMatch, match_end, positions, split
from ifc_overlay import OverlayEngine, tokenize, string_parts


@dataclass(frozen=True)
class Site:
    module: str
    call: int
    ref: tuple
    source_line: int
    args_index: int
    reference_row: int


def return_expr(body):
    check(body[:2]==('{','return') and body[-2:]==(';','}'), 'expected one return statement')
    return body[2:-2]


class ModuleEngine(OverlayEngine):
    def source_matches(self,mod,data):
        f = self.units[mod]
        digest = sha256(data).digest()
        return any(h[-1]==3 and struct.pack('<8I',*h[1:-1])==digest and
                   f.string(f.row('name.source-file',h[0]>>3)[0]).replace('\\','/').split('/')[-1]==f.source
                   for _,h in self.rows(mod,'.msvc.trait.file-hash'))

    def reverse_index(self):
        # Only direct imported template calls. No name or file matching here.
        result = defaultdict(list)
        for m,f in self.units.items():
            for i,z in self.rows(m,'expr.call'):
                callee = z[3]
                if callee & 63 != 7:
                    continue
                ident,args = f.row('expr.template-id',callee>>6)[3:]
                if ident & 63 != 5:
                    continue
                decl = f.row('expr.decl',ident>>6)[3]
                if decl & 31 != 20:
                    continue
                target = self.ref(m,decl)
                if target[1] & 31 != 10 or target[0] not in self.units:
                    continue
                result[target].append(Site(m,i,target,f.row('src.line',z[0])[1],args,decl>>5))
        return result

    def stored_call(self,site):
        f = self.units[site.module]
        ty = f.row('expr.call',site.call)[2]
        if ty&31==6:
            ty = f.row('type.pointer',ty>>5)[0]
        return self.ty(site.module,ty)

    @cache
    def site_env(self,site):
        # Template signature remains fixed. Recover the compiler's previous deduction
        # of the arguments, without reusing the old instantiated return.
        ref = site.ref
        args = self.args(site.module,site.args_index)
        formals = self.formals(ref)
        bound = self.bind(formals,args)
        signature = self.words(ref,6)
        left = signature.index('(')
        params = split(signature[left+1:match_end(signature,left)])
        decl = self.row((ref[0],self.row(ref)[5]))
        types = [self.ty(ref[0],self.row(x)[3]) for x in self.chart(ref[0],decl[5])]
        env = {}
        for param,t in zip(params,types,strict=True):
            check(param[-1].isidentifier(),'expected named parameter')
            env[str(param[-1])] = self.replace(t.args[0] if t.head=='...' else t,bound)
        return env

    def syntax_default(self,m,v):
        # IFC 0.44 type-id, type specifier sequence, name, and one dependent argument.
        f = self.units[m]
        tag,i = v&127,v>>7
        if tag==18:
            seq,decl,*_ = f.row('syntax.type-id',i)
            check(not decl,'complex default declarator')
            return self.syntax_default(m,seq)
        if tag==4:
            return self.syntax_default(m,f.row('syntax.type-specifier-seq',i)[0])
        if tag==58:
            expr, = f.row('syntax.expression',i)
            if expr&63==11:
                path = f.row('expr.qualified-name',expr>>6)[3]
                expr = list(self.unpack(m,path))[-1]
            if expr&63==33:
                return self.syntax_default(m,f.row('expr.syntax-tree',expr>>6)[0])
            check(expr&63==8,'unknown dependent name')
            return T(self.expr_ref(m,f.row('expr.unqualified-id',expr>>6)[4]))
        if tag==74:
            name,_,args,*_ = f.row('syntax.template-id',i)
            check(args&127==73,'expected template argument list')
            arg = f.row('syntax.template-argument-list',args>>7)[0]
            check(arg&127==70,'single type argument required')
            ty = f.row('syntax.type-template-argument',arg>>7)[0]
            return T(self.syntax_default(m,name).head,(self.syntax_default(m,ty),))
        raise Unsupported(('default syntax',tag))

    def type_expr(self,w,env):
        result = super().type_expr(w,env)
        if not isinstance(result,T) or not isinstance(result.head,tuple) or result.head[1]&31!=10:
            return result
        formals = self.formals(result.head)
        args = list(result.args)
        for p in formals[len(args):]:
            if self.pack(p):
                break
            check(self.row(p)[5],('missing required argument',self.name(p)))
            f = self.units[p[0]]
            d = f.row('expr.decl',self.row(p)[5]-1)[3]
            value = f.row('decl.default-arg',d>>5)[4]
            if value&63==33:
                pattern = self.syntax_default(p[0],f.row('expr.syntax-tree',value>>6)[0])
            else:
                pattern = self.default(p)
            args.append(self.replace(pattern,self.bind(formals[:len(args)],args)))
        return T(result.head,tuple(args))

    def equivalent(self,x,y):
        # IFC sometimes retains an alias in a nested position but expands it in
        # the storage type. Compare only differing nodes after following aliases.
        if x==y:
            return True
        if not (isinstance(x,T) and isinstance(y,T)):
            return False
        if x.head!=y.head:
            a,b = self.norm(x),self.norm(y)
            if a==x and b==y:
                return False
            return self.equivalent(a,b)
        return len(x.args)==len(y.args) and all(self.equivalent(a,b) for a,b in zip(x.args,y.args))

    def expression(self,w,env,library,namespace):
        # Function names come from the current buffer, including names absent
        # from the old template body. Arguments are types, not runtime values.
        if len(w)==1:
            if w[0].startswith('"'):
                text,suffix = string_parts(w[0])
                return self.fresh_arg(library,suffix,text).ty
            check(w[0] in env,('unbound parameter',w[0]))
            return env[w[0]]
        dots = list(positions(w,'.'))
        obj = None
        if dots:
            obj = self.expression(w[:dots[-1]],env,library,namespace)
            w = w[dots[-1]+1:]
        check('(' in w,'expected call')
        i = w.index('(')
        check(match_end(w,i)==len(w)-1,'trailing or incomplete input')
        name = ''.join(w[:i])
        arguments = []
        for part in split(w[i+1:-1]):
            if part[-1]=='...':
                pack = single({p for p in part if isinstance(env.get(p),tuple)},'value pack')
                for item in env[pack]:
                    arguments.append(self.expression(part[:-1],{**env,pack:item},library,namespace))
            else:
                arguments.append(self.expression(part,env,library,namespace))
        if obj is not None:
            return self.member_call(obj,name,arguments)
        if name=='std::move':
            return single(arguments,'move parameter')  # by-value uses only
        if name in env and not arguments:
            return env[name]
        if '::' in name:
            check(name.startswith(namespace+'::'),'unexpected qualification')
            name = name.split('::')[-1]
        ref = self.factory_ref(library,name)
        check(self.name(ref,True)==namespace+'::'+name,'unexpected factory namespace')
        return self.projection(ref,{},arguments)


class BodyBuffer:
    expression = staticmethod(return_expr)

    def __init__(self,engine,ref,source):
        self.ref = ref
        self.source = source
        self.head = engine.words(ref,6)
        self.outside,self.original = self.read(source)
        check(self.original==engine.words(ref),'source and IFC template sentences differ')
        self.body = self.original

    def read(self,source):
        w = tokenize(source)
        n = len(self.head)
        i = single((j+n for j in range(len(w)-n) if w[j:j+n]==self.head),
                   'template signature changed or ambiguous')
        check(w[i]=='{','expected body')
        stop = match_end(w,i)
        return w[:i]+w[stop+1:],w[i:stop+1]

    def parse(self,source):
        outside,body = self.read(source)
        check(outside==self.outside,'only this template body may change')
        check(return_expr(body),'incomplete return expression')
        return body


@dataclass
class Consumer:
    mod: str
    local: str
    layout: str
    field: str
    layout_expr: tuple
    root_expr: tuple
    old_result: T
    old_layout: T
    old_root: T

    @classmethod
    def read(cls,g,site,source,layout,field):
        # Narrow downstream scope: inline auto caller(), inline auto layout(),
        # and the decltype field initialized from that layout in this interface.
        m = site.module
        f = g.units[m]
        words = tokenize(source)
        def get_function(index):
            decl = f.row('decl.function',index)
            name = f.name(decl[0])
            line = f.row('src.line',decl[1])[1]
            i = single((j for j,t in enumerate(words) if t==name and t.where[0]==line
                        and words[j+1:j+4]==('(',')','{')),('function',name))
            body = words[i+3:match_end(words,i+3)+1]
            ty = f.row('type.function',decl[3]>>5)[0]
            return name,return_expr(body),g.ty(m,ty)
        locals_ = [(i,f.row('src.line',z[1])[1]) for i,z in g.rows(m,'decl.function')
                   if f.row('src.line',z[1])[1]<=site.source_line and f.location(z).startswith(f.source+':')]
        name,expr,result = get_function(max(locals_,key=lambda a:a[1])[0])
        check(expr[0]==g.name(site.ref) and expr[0].where[0]==site.source_line,'wrong caller')
        check(g.equivalent(result,g.stored_call(site)),'inconsistent call record')
        _,out,layout_type = get_function(single((j for j,n,z in f.declarations('decl.function',{layout})),layout))
        check(name in out,'caller not referenced by selected layout')
        fld = single((z for _,z in g.rows(m,'decl.field') if f.string(z[0])==field),field)
        line = f.row('src.line',fld[1])[1]
        k = single((j for j,t in enumerate(words) if t=='decltype' and t.where[0]==line),'decltype field')
        stop = match_end(words,k+1)
        check(words[stop+1]==field,'field mismatch')
        inner = words[k+2:stop]
        check(layout in inner,'layout not referenced by field')
        return cls(m,name,layout,field,out,inner,result,layout_type,g.ty(m,fld[3]))

    def downstream(self,g,new,library,namespace):
        layout = g.expression(self.layout_expr,{self.local:new},library,namespace)
        j = self.root_expr.index(self.layout)
        qualified = ''.join(self.root_expr[j-2:j+1]) if self.root_expr[j-1]=='::' else self.layout
        root = g.expression(self.root_expr,{qualified:layout},library,namespace)
        return layout,root


@dataclass(frozen=True)
class Inferred:
    result: T
    layout: T | None
    root: T | None


class ModuleSession:
    """An in-process revision cache for a single signature-preserving template edit."""
    def __init__(self,engine,library,namespace,module,source,name,controls,callers,
                 *,buffer_class=BodyBuffer,consumer_class=Consumer):
        self.engine = engine
        self.library,self.namespace = library,namespace
        self.reverse = engine.reverse_index()
        self.definition = engine.factory_ref(module,name)
        self.buffer = buffer_class(engine,self.definition,source)
        self.dependents = self.reverse[self.definition]
        check(self.dependents,'no recorded specializations')
        self.consumers = {}
        self.cache = {}
        self.evaluations = defaultdict(int)
        self.revision = 0
        self.failed = None
        self.other = []
        for site in self.dependents:
            self.consumers[site] = consumer_class.read(engine,site,*callers[site.module])
        for control in controls:
            ref = engine.factory_ref(module,control)
            for site in self.reverse[ref]:
                self.other.append(site)
                self.cache[site] = self.compute(site,engine.words(ref))
        self.edit(source)

    def compute(self,site,body):
        self.evaluations[site] += 1
        e = self.engine
        expr = self.buffer.expression(body) if site in self.consumers else return_expr(body)
        result = e.expression(expr,e.site_env(site),self.library,self.namespace)
        layout = root = None
        if site in self.consumers:
            layout,root = self.consumers[site].downstream(e,result,self.library,self.namespace)
        return Inferred(result,layout,root)

    def edit(self,text):
        # Discard invalidated answers even if the new buffer is incomplete.
        self.revision += 1
        self.failed = None
        for site in self.dependents:
            self.cache.pop(site,None)
        try:
            body = self.buffer.parse(text)
            answers = {site:self.compute(site,body) for site in self.dependents}
        except (Unsupported,NoMatch,IndexError,ValueError,KeyError) as exc:
            self.failed = str(exc) or 'unsupported template substitution'
            return False
        self.buffer.body = body
        self.cache.update(answers)
        return True

    def query(self,site,path):
        check(site in self.cache,'no current result: '+str(self.failed))
        e = self.engine
        e.events.clear()
        e.traces.clear()
        out = self.cache[site].root
        check(out is not None,'no downstream field registered')
        for item in path:
            out = e.subscript(out,e.fresh_arg(self.library,'_id',item)).ty
        return out
