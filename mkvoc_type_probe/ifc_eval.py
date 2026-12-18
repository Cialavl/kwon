"""Interpret a narrow subset of template bodies directly from IFC token sequences.
Only C++ constructs and a few standard-library operations have built-in semantics.
"""
from ifc_cpp import Reader, T, Record, check, single, Unsupported, Invalid
from dataclasses import dataclass
from functools import cache


@dataclass(frozen=True)
class Value:
    ty: T
    lvalue: bool = False


class Return(Exception):
    pass


class NoMatch(Exception):
    pass


def match_end(w,i):
    a = w[i]
    b = {'(':')','{':'}','[':']','<':'>'}[a]
    depth = 0
    for j in range(i,len(w)):
        depth += (w[j] == a) - (w[j] == b)
        if not depth:
            return j
    raise Unsupported(('unclosed',a,w))


def positions(w,symbol,angle=False):
    i = 0
    while i < len(w):
        if w[i] == symbol:
            yield i
        if w[i] in ('(','[','{') or (angle and w[i]=='<'):
            i = match_end(w,i)
        i += 1


def split(w,symbol=','):
    if not w:
        return []
    pieces = []
    start = 0
    for i in positions(w,symbol,symbol==','):
        pieces.append(w[start:i])
        start = i+1
    return pieces + [w[start:]]


def lookup(env,name):
    if name not in env:
        raise Unsupported(('unbound',name))
    return env[name]


class Engine(Reader):
    def __init__(self,folder):
        super().__init__(folder)
        self.traces = []
        self.used = {}
        self.events = []
        self.overrides = {}
        self.steps = 0

    def tick(self):
        self.steps += 1
        check(self.steps < 200000,'evaluation limit')

    def body(self,ref):
        tokens = self.words(ref)
        self.used[ref] = tokens
        return self.overrides.get(ref,tokens)

    def is_param(self,t):
        return isinstance(t,T) and isinstance(t.head,tuple) and t.head[1]&31 == 3

    def position(self,param):
        # A canonicalized parameter reference can carry a different spelling.
        # Bind by the nesting level, position and parameter kind in the current chart.
        row = self.row(param)
        return row[6],row[7],row[8]&255

    def expose(self,params,env):
        for param in params:
            key = self.position(param)
            if key not in env:
                raise NoMatch
            env[self.name(param)] = env[key]
        return env

    def bind(self,params,args):
        out = {}
        args = list(args)
        for p in params:
            if self.pack(p):
                out[self.position(p)] = tuple(args)
                args = []
            else:
                if not args:
                    raise NoMatch
                out[self.position(p)] = args.pop(0)
        if args:
            raise NoMatch
        return out

    def replace(self,t,env):
        if not isinstance(t,T):
            return t
        if self.is_param(t):
            return lookup(env,self.position(t.head))
        if not t.args:
            return t
        args = []
        for p in t.args:
            if isinstance(p,T) and p.head=='...':
                seq = self.replace(p.args[0],env)
                check(isinstance(seq,tuple),'expected type pack')
                args.extend(seq)
            elif p != T('empty-pack'):
                args.append(self.replace(p,env))
        return T(t.head,tuple(args))

    def base_type(self,ref,env):
        m,k = ref
        scope = (m,self.row(ref)[5]) if k&31 in (10,11) else ref
        index = self.row(scope)[4]
        check(index&31==15,('expected single base class',self.name(ref)))
        base = self.units[m].row('type.base',index>>5)[0]
        return self.norm(self.replace(self.ty(m,base),env))

    def alias(self,ref,args,outer):
        m,_ = ref
        ty = self.row(ref)[5]
        env = dict(outer)
        if ty&31==19:
            chart,ty = self.units[m].row('type.forall',ty>>5)
            env.update(self.bind(self.chart(m,chart),args))
        else:
            check(not args,'unexpected arguments on a non-template alias')
        return self.norm(self.replace(self.ty(m,ty),env))

    def nested(self,owner,name,*args):
        owner = self.norm(owner)
        if owner.head=='bool_constant' and name=='value':
            return owner.args[0]
        if isinstance(owner.head,tuple) and self.name(owner.head,True)=='std::is_same':
            same = self.norm(owner.args[0])==self.norm(owner.args[1])
            if name=='type':
                return T('bool_constant',(same,))
            if name=='value':
                return same
        scope,env = self.scope(owner)
        candidates = list(self.members(scope,8,name))
        if candidates:
            return self.alias(single(candidates,('member alias',name)),args,env)
        if any(self.members(scope,2,name)):
            return self.static(owner,name)
        return self.nested(self.base_type(scope,env),name,*args)

    def norm(self,t):
        """Instantiate aliases lazily so that unrelated subtrees remain opaque."""
        if not isinstance(t,T):
            return t
        if t.head=='typename':
            return self.nested(*t.args)
        if not isinstance(t.head,tuple):
            return t
        mod,k = t.head
        full = self.name(t.head,True)
        if full=='std::conditional_t':
            return self.norm(t.args[1] if self.norm(t.args[0]) else t.args[2])
        if full=='std::same_as':
            return self.norm(t.args[0])==self.norm(t.args[1])
        if full=='std::void_t':
            for arg in t.args:
                self.norm(arg)
            return T('void')
        if k&31==8:
            return self.alias(t.head,t.args,{})
        return t

    def deduce(self,pat,actual,env):
        if pat==actual and not self.is_param(pat):
            return 1
        if self.is_param(pat):
            name = self.position(pat.head)
            if name in env and env[name]!=actual:
                raise NoMatch
            env[name] = actual
            return 0
        if isinstance(pat,T) and (pat.head=='typename' or
                                isinstance(pat.head,tuple) and pat.head[1]&31==8):
            pat = self.norm(self.replace(pat,env))
        actual = self.norm(actual)
        if not isinstance(pat,T) or not isinstance(actual,T) or pat.head != actual.head:
            raise NoMatch
        return 1+self.deduce_many(pat.args,actual.args,env)

    def deduce_many(self,pats,vals,env):
        score = 0
        for i,p in enumerate(pats):
            if isinstance(p,T) and p.head=='...':
                check(i==len(pats)-1 and self.is_param(p.args[0]),'nontrailing expansion')
                self.deduce(p.args[0],vals[i:],env)
                return score
            if i>=len(vals):
                raise NoMatch
            score += self.deduce(p,vals[i],env)
        if len(vals)!=len(pats):
            raise NoMatch
        return score

    @cache
    def partials(self,ref):
        m,_ = ref
        definitions = []
        for i,h in self.rows(m,'decl.partial-specialization'):
            primary,args = self.units[m].row('form.spec',h[9])
            if self.ref(m,primary)==ref:
                definitions.append(((m,i<<5|11),self.args(m,args)))
        return tuple(definitions)

    def scope(self,t):
        t = self.norm(t)
        check(isinstance(t,T) and isinstance(t.head,tuple),('class required',t))
        m,d = t.head
        if d&31==6:
            return t.head,{}
        check(d&31==10,('class template',t.head))
        special = []
        for ref,pats in self.partials(t.head):
            env = {}
            try:
                self.deduce_many(pats,t.args,env)
                special.append((ref,self.expose(self.formals(ref),env)))
            except NoMatch:
                continue
        if special:
            return single(special,'partial specializations')
        check(self.row(t.head)[5]!=0,('no matching definition',self.name(t.head)))
        params = self.formals(t.head)
        return t.head,self.expose(params,self.bind(params,t.args))

    def static(self,t,name):
        ref,env = self.scope(t)
        check(any(self.members(ref,2,name)),('no static member',name))
        w = self.body(ref)
        for i,s in enumerate(w[:-1]):
            if s==name and w[i+1]=='=' and 'constexpr' in w[max(0,i-7):i]:
                stop = next(positions(w[i+2:],';'))
                return self.eval(w[i+2:i+2+stop],env,None)
        raise Unsupported(('static initializer',name))

    def field_value(self,owner,name):
        ref,env = self.scope(owner)
        field = single(self.members(ref,4,name),('field',name))
        return Value(self.norm(self.replace(self.ty(field[0],self.row(field)[3]),env)),True)

    def functions(self,owner,name):
        scope,env = self.scope(owner)
        found = list(self.members(scope,10,name))
        for method in self.members(scope,16,name):
            if not any(self.row(fn)[5]==method[1] for fn in found):
                found.append(method)
        if not found and scope[1]&31 in (10,11):
            return self.functions(self.base_type(scope,env),name)
        check(found,('method not found',self.name(scope),name))
        return owner,env,found

    def candidate(self,ref,actual,explicit,outer):
        m,d = ref
        tpl = d&31==10
        method = (m,self.row(ref)[5]) if tpl else ref
        info = self.row(method)
        table = 'type.nonstatic-member-function' if method[1]&31==16 else 'type.function'
        sig = self.units[m].row(table,info[3]>>5)
        params = tuple(self.chart(m,info[5]))
        if len(params)!=len(actual):
            raise NoMatch
        env = dict(outer)
        formals = self.formals(ref) if tpl else ()
        if explicit:
            env.update(self.bind(formals,explicit))
        score = 0
        if method[1]&31==16:
            score -= int(bool(sig[5]&256))  # prefer non-const for a mutable lvalue
        for param,arg in zip(params,actual):
            p = self.ty(m,self.row(param)[3])
            if p.head=='&':
                p = p.args[0]
                if p.head=='const':
                    p = p.args[0]
                    score -= 1
                elif not arg.lvalue:
                    raise NoMatch
            elif p.head=='const':
                p = p.args[0]
            score += self.deduce(p,arg.ty,env)*2
        self.expose(formals,env)
        return score,ref,env,self.ty(m,sig[0])

    def call(self,owner,target,explicit=(),actual=()):
        self.tick()
        if isinstance(target,tuple):
            outer,functions = {},self.choices(target)
            owner = None
        else:
            owner,outer,functions = self.functions(owner,target)
        viable = []
        for f in functions:
            try:
                viable.append(self.candidate(f,actual,explicit,outer))
            except NoMatch:
                pass
        check(viable,('no viable callable',target))
        best = max(v[0] for v in viable)
        _,ref,env,ret = single((v for v in viable if v[0]==best),('ambiguous',target))
        loc = self.location(ref)
        self.events.append((self.name(ref),loc))
        ret = self.replace(ret,env)
        if ret.head=='&':
            return Value(self.norm(ret.args[0]),True)
        if ret.head not in ('auto','decltype(auto)') and not self.is_immediate(ref):
            return Value(self.norm(ret))
        if actual:
            head = self.words(ref,6)
            end = len(head)-1-head[::-1].index(')')
            if '->' in head:
                end = head.index('->')-1
                if head[end] in ('&','const'):
                    end -= 1
            check(len(actual)==1 and head[end]==')','parameter names')
            if head[end-1].isidentifier():
                env[head[end-1]] = actual[0]
        w = self.body(ref)
        result = self.run(w,env,owner)
        if ret.head=='auto' and isinstance(result,Value):
            return Value(result.ty)
        return result

    def is_immediate(self,ref):
        return ref[1]&31==10 and 'consteval' in self.words(ref,6)

    def run(self,w,env,owner):
        check(w[0]=='{' and w[-1]=='}',('block',w[:5]))
        try:
            self.stmts(w[1:-1],env,owner)
        except Return as r:
            return r.args[0]
        raise Unsupported('no return')

    @staticmethod
    def end(w,i=0):
        if w[i]=='{':
            return match_end(w,i)+1
        return i+next(positions(w[i:],';'))+1

    def stmts(self,w,env,owner):
        while w:
            self.tick()
            if w[0]=='{':
                j = match_end(w,0)
                self.stmts(w[1:j],env,owner)
                w = w[j+1:]
                continue
            if w[0] in ('if','for'):
                i = w.index('(')
                j = match_end(w,i)
                condition = w[i+1:j]
                end = self.end(w,j+1)
                then = w[j+1:end]
                if w[0]=='if':
                    other = ()
                    if end<len(w) and w[end]=='else':
                        stop = self.end(w,end+1)
                        other = w[end+1:stop]
                        end = stop
                    self.stmts(then if self.eval(condition,env,owner) else other,env,owner)
                else:
                    init,test,inc = split(condition,';')
                    self.simple(init,env,owner)
                    while self.eval(test,env,owner):
                        self.stmts(then,env,owner)
                        self.simple(inc,env,owner)
                w = w[end:]
                continue
            end = self.end(w)
            self.simple(w[:end-1],env,owner)
            w = w[end:]

    def simple(self,w,env,owner):
        if w[0]=='return':
            raise Return(self.eval(w[1:],env,owner))
        if w[0]=='static_assert':
            test = split(w[2:-1])[0]
            if not self.eval(test,env,owner):
                raise Invalid('static_assert('+' '.join(test)+')')
            return
        if w[0]=='++':
            env[w[1]] += 1
            return
        check('=' in w,('statement',w[:10]))
        j = w.index('=')
        val = self.eval(w[j+1:],env,owner)
        if j>1 and w[j-2]=='&':
            check(isinstance(val,Value) and val.lvalue,'lvalue reference')
        env[w[j-1]] = val

    def eval(self,w,env,owner):
        self.tick()
        check(w,'empty expression')
        def ev(seq):
            return self.eval(seq,env,owner)
        if len(w)==1:
            v = w[0]
            if v.isdecimal():
                return int(v)
            if v in ('false','true'):
                return v=='true'
            if v in env:
                return env[v]
            check(owner is not None,('missing value',v))
            return self.field_value(owner,v)
        if w[:2]==('[',']') and w[-2:]==('(',')'):
            return self.run(w[2:-2],dict(env),owner)
        if w[0]=='{' and match_end(w,0)==len(w)-1:
            init = w[1:-1]
            if init[-1:]==('...',):
                name = single({x for x in init if isinstance(env.get(x),tuple)},'expanded expression')
                return [self.eval(init[:-1],{**env,name:item},owner) for item in env[name]]
            return [ev(v) for v in split(init)]
        if w[0]=='requires' and w[1]=='{':
            check(w[3]=='::' and w[5:]==(';','}'),'requires-expression')
            scope,_ = self.scope(ev(w[2:3]))
            return any(self.members(scope,2,w[4]))
        for op in ('?','==','!=','-'):
            i = next(positions(w,op),None)
            if i is not None:
                lhs = ev(w[:i])
                if op=='?':
                    colon = w.index(':',i+1)
                    return ev(w[i+1:colon] if lhs else w[colon+1:])
                rhs = ev(w[i+1:])
                if op=='==':
                    return lhs==rhs
                if op=='!=':
                    return lhs!=rhs
                return lhs-rhs
        if w[:2]==('sizeof','...'):
            return len(ev(w[3:-1]))
        if len(w)>2 and w[1]=='<' and '>' not in w:
            return ev(w[:1]) < ev(w[2:])
        if w[-1]==']':
            i = list(positions(w,'['))[-1]
            value,key = ev(w[:i]),ev(w[i+1:-1])
            if isinstance(value,Value):
                return self.call(value.ty,'operator[]',actual=(key,))
            return value[key]
        if w[-2]=='.':
            value = ev(w[:-2])
            if isinstance(value,Record):
                ref,_ = self.scope(value.ty)
                fields = list(self.members(ref,4))
                if len(fields)==1 and self.name(fields[0])==w[-1]:
                    return value.data
                return self.static(value.ty,w[-1])
            if isinstance(value,tuple) and w[-1] in ('first','second'):
                return value[int(w[-1]=='second')]
            raise Unsupported(('member expression',w))
        if len(w)==3 and w[1]=='::' and w[0] in env:
            return self.static(ev(w[:1]),w[2])
        j = 2 if w[1]=='::' else 0
        name = w[j]
        explicit = ()
        stop = j+1
        if stop<len(w) and w[stop]=='<':
            close = match_end(w,stop)
            args = []
            for arg in split(w[stop+1:close]):
                if arg[-1]=='...':
                    args.extend(ev(arg[:-1]))
                else:
                    args.append(ev(arg))
            explicit = tuple(args)
            stop = close+1
        if stop==len(w) or w[stop]=='{':
            if w[:3]==('std','::','pair'):
                return tuple(ev(x) for x in split(w[stop+1:-1]))
            check(name.ref and name.ref[1]&31 in (8,10),'type constructor '+str(name))
            t = T(name.ref,explicit)
            if stop==len(w):
                return t
            check(w[stop:]==('{','}'),'nonempty constructor')
            return Value(t)
        check(w[stop]=='(' and match_end(w,stop)==len(w)-1,('call expression',w))
        actual = tuple(ev(part) for part in split(w[stop+1:-1]))
        if w[:3]==('std','::','get'):
            seq, = actual
            index, = explicit
            check(seq.lvalue and self.name(seq.ty.head,True)=='std::tuple','get of non-tuple')
            check(0 <= index < len(seq.ty.args),'get index outside tuple')
            return Value(self.norm(seq.ty.args[index]),True)
        return self.call(owner,name.ref or name,explicit,actual)

    def literal_arg(self,mod,suffix,text):
        """Run the literal operator against an existing structural constant from IFC.
        No guessing a constructor or materializing new structural values from source text.
        """
        target = self.literal_operator(mod,suffix)
        param, = self.formals(target)
        kind = self.ty(mod,self.row(param)[3]).head
        data = text.encode()+b'\0'
        for value in self.constants:
            if value.ty.head==kind and value.data==data:
                return self.call(None,target,(value,))
        raise Unsupported(('structural constant not present',text))

    @cache
    def literal_operator(self,mod,suffix):
        f = self.units[mod]
        return single(((mod,i<<5|10) for i,_,h in f.declarations(
            'decl.template',{'operator""'+suffix})),('literal operator',suffix))

    def gather(self,mods):
        self.constants = set()
        for m in mods:
            for i,_ in self.rows(m,'expr.product-type-value'):
                value = self.expr(m,i<<6|42)
                if isinstance(value,Record):
                    self.constants.add(value)

    def subscript(self,object_type,key):
        self.steps = 0
        start = len(self.events)
        result = self.call(object_type,'operator[]',actual=(key,))
        check(isinstance(result,Value),'typed result')
        self.traces.append(dict(events=self.events[start:],steps=self.steps,
                                result=self.name(result.ty.head,True) if isinstance(result.ty.head,tuple)
                                else result.ty.head,lvalue=result.lvalue))
        return result
