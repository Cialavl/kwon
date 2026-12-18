"""Small source overlay on the IFC interpreter. Only the return types of supported
factory bodies are projected. This is not a compiler or a well-formedness check.
"""
from dataclasses import dataclass
from functools import cache
import json
import re

from ifc_cpp import Record, T, check, single, Unsupported
from ifc_eval import Engine, Value, match_end, positions, split


class OverlayEngine(Engine):
    def __init__(self,folder):
        super().__init__(folder)
        self.projected = {}
        self.deferred = set()

    def simple(self,w,env,owner):
        # Allow assignment to an array element during constexpr construction.
        if len(w)>5 and w[1]=='[' and w[4]=='=' and w[3]==']':
            target = env[w[0]]
            check(isinstance(target,bytearray),'expected character array')
            i = self.eval(w[2:3],env,owner)
            check(0<=i<len(target),'out of range in constructor')
            target[i] = self.eval(w[5:],env,owner)
            return
        return super().simple(w,env,owner)

    @cache
    def string_plan(self,cls):
        # Supported deduction guide: C(const char (&)[N]) -> C<N>.
        m,key = cls
        guide = single((self.ref(m,pair[1]) for _,pair in self.rows(m,'trait.deduction-guides')
                        if pair[0]==key),'deduction guide')
        h = self.words(guide,6)
        name = self.name(cls)
        size = self.name(single(self.formals(cls),'array extent'))
        check(h == (name,'(','const','char','(','&',')','[',h[8],']',')','->',name,'<',h[8],'>'),
              ('unsupported guide',h))
        field = single(self.members(cls,4),'single structural field')
        f = self.units[m]
        index = self.row(field)[3]
        check(index&31==12,'expected array')
        elem,extent = f.row('type.array',index>>5)
        check(self.ty(m,elem)==T('char') and self.expr(m,extent)==T(single(self.formals(cls),'extent')),
              'array extent and guide disagree')
        w = self.body(cls)
        start = single((i for i,s in enumerate(w) if s==name and
                        w[i+1:i+6]==('(','const','char','(','&') and
                        w[i+7:i+13]==(')','[',size,']',')','{')), 'string constructor')
        stop = match_end(w,start+12)
        check(w[start-1]=='constexpr','nonconstant constructor')
        self.projected[guide] = ' '.join(h)
        self.projected[cls] = ' '.join(w[start-1:stop+1])
        return size,self.name(field),w[start+6],w[start+13:stop]

    def fresh_arg(self,mod,suffix,text):
        # Always build the argument from UTF-8 bytes. Never query the old constant pool.
        op = self.literal_operator(mod,suffix)
        param = single(self.formals(op),'literal parameter')
        cls = self.ty(mod,self.row(param)[3]).head
        n,field,src,body = self.string_plan(cls)
        data = text.encode('utf-8')+b'\0'
        env = {n:len(data),field:bytearray(len(data)),src:data}
        self.steps = 0
        self.stmts(body,env,None)
        record = Record(T(cls,(len(data),)),bytes(env[field]))
        return self.call(None,op,(record,))

    def default(self,param):
        mod,_ = param
        index = self.row(param)[5]
        check(index>0,('missing template argument',self.name(param)))
        f = self.units[mod]
        d = f.row('expr.decl',index-1)[3]
        check(d&31==13,'template default declaration')
        e = f.row('decl.default-arg',d>>5)[4]
        result = self.expr(mod,e)
        check(result!=T('empty-pack') and not str(result.head).startswith('?'),'unevaluated default')
        return result

    def type_expr(self,w,env):
        if w==('void','(',')'):
            return T('void()')
        if len(w)>=3 and w[1]=='::':
            w = w[2:]
        symbol = w[0]
        if len(w)==1:
            if symbol in env:
                return env[symbol]
            if symbol=='void':
                return T('void')
            check(symbol.ref is not None,('unknown type',symbol))
            return T(symbol.ref)
        check(w[1]=='<' and match_end(w,1)==len(w)-1,('template-id',w))
        args = []
        for part in split(w[2:-1]):
            if part[-1]=='...':
                pack = single({s for s in part if isinstance(env.get(s),tuple)},'pack expansion')
                args.extend(self.type_expr(part[:-1],{**env,pack:item}) for item in env[pack])
            else:
                args.append(self.type_expr(part,env))
        ref = env[symbol].head if symbol in env else symbol.ref
        check(ref and ref[1]&31 in (8,10),('template head',symbol))
        return self.norm(T(ref,tuple(args)))

    @staticmethod
    def argument_type(value):
        while isinstance(value,T) and value.head in ('const','&','&&') and value.args:
            value = value.args[0]
        return value

    def bind_call(self,fn,outer,actual,explicit=()):
        m = fn[0]
        templated = fn[1]&31==10
        method = self.row((m,self.row(fn)[5]) if templated else fn)
        check(method[3]&31 in (10,11),'function signature')
        sig = 'type.function' if method[3]&31==10 else 'type.nonstatic-member-function'
        result = self.ty(m,self.units[m].row(sig,method[3]>>5)[0])
        slots = tuple(self.chart(m,method[5]))
        params = [self.argument_type(self.ty(m,self.row(p)[3])) for p in slots]
        if len(actual)<len(params):
            while len(params)>len(actual) and self.row(slots[len(params)-1])[5]:
                params.pop()
        bound = dict(outer)
        formals = self.formals(fn) if templated else ()
        check(len(explicit)<=len(formals),'explicit template arity')
        for param,arg in zip(formals,explicit):
            bound[self.position(param)] = arg
        types = []
        for i,value in enumerate(actual):
            value = self.argument_type(value)
            if isinstance(value,str):
                check(i<len(params),'string argument')
                p = params[i]
                if isinstance(p.head,tuple) and self.name(p.head,True) in (
                        'std::basic_string','std::basic_string_view') and p.args[:1]==(T('char'),):
                    value = p
                else:
                    value = T('*',(T('const',(T('char'),)),))
            numeric = (T('int'),T('float'),T('double'))
            if i<len(params) and params[i] in numeric and value in numeric:
                value = params[i]
            types.append(value)
        self.deduce_many(params,tuple(types),bound)
        for p in formals:
            if self.position(p) not in bound:
                bound[self.position(p)] = self.default(p)
            if self.row(p)[4]:
                self.deferred.add('template parameter constraint at '+self.location(fn))
        self.expose(formals,bound)
        return result,bound

    def projection(self,fn,outer,actual,explicit=(),chain=()):
        # Declared results are available without interpreting the body.
        # Only deduced returns need to inspect construction expressions.
        check(fn not in chain,'recursive factory')
        result,bound = self.bind_call(fn,outer,actual,explicit)
        if result!=T('auto'):
            check(result!=T('decltype(auto)') and not str(result.head).startswith('?'),
                  'unknown declared result')
            return self.norm(self.replace(result,bound))
        w = self.body(fn)
        self.projected[fn] = ' '.join(w)
        for stmt in split(w[1:-1],';'):
            if not stmt:
                continue
            if stmt[0]=='using' and stmt[2]=='=':
                bound[stmt[1]] = self.type_expr(stmt[3:],bound)
            elif stmt[0]=='static_assert':
                self.deferred.add(' '.join(stmt))
            elif stmt[0]=='return':
                # The supported factories construct a named result with braces
                # or direct initialization. Do not treat arbitrary calls as types.
                # The IFC token for >> is also used to close two template-ids.
                # Split it only within the type part of a factory return.
                j = stmt.index('{') if '{' in stmt else stmt.index('(')
                head = tuple(t for word in stmt[:j] for t in (('>','>') if word=='>>' else (word,)))
                stmt = head+stmt[j:]
                j = len(head)
                check(stmt[j-1]=='>','expected a constructed template specialization')
                check(match_end(stmt,j)==len(stmt)-1,'return shape')
                target = getattr(stmt[1],'ref',None)
                if target and target[1]&31==10 and self.row(target)[5]&31==15:
                    check(stmt[2]=='<' and match_end(stmt,2)==j-1 and stmt[j:]==('(',')'),
                          'expected an explicit zero-argument factory call')
                    supplied = tuple(self.type_expr(part,bound) for part in split(stmt[3:j-1]))
                    return self.projection(target,{},(),supplied,chain+(fn,))
                return self.type_expr(stmt[1:j],bound)
            else:
                raise Unsupported(('statement in factory',stmt[:5]))
        raise Unsupported('missing return')

    @cache
    def factory_ref(self,mod,name):
        f = self.units[mod]
        return single(((mod,i<<5|10) for i,_,h in f.declarations('decl.template',{name})
                       if h[5]&31==15),('unambiguous factory',name))

    def free_call(self,mod,words):
        check(words[1]=='(' and match_end(words,1)==len(words)-1,'expected direct call')
        actual = []
        for arg in split(words[2:-1]):
            check(len(arg)==1,'expected literal')
            string,suffix = string_parts(arg[0])
            actual.append(self.fresh_arg(mod,suffix,string).ty if suffix else string)
        return self.projection(self.factory_ref(mod,words[0]),{},actual)

    def member_call(self,receiver,member,arguments,explicit=()):
        _,env,choices = self.functions(receiver,member)
        ref = single((c for c in choices if self.externally_visible(c)),member)
        if ref[1]&31==16:
            declared,bound = self.bind_call(ref,env,arguments,explicit)
            result = self.replace(declared,bound)
            check(result!=T('auto'),'undeduced member result')
            return self.norm(result)
        return self.projection(ref,env,arguments,explicit)


STRING = re.compile(r'("(?:\\.|[^"\\])*")(\w*)')
TOKEN = re.compile(r'//[^\n]*|/\*[\s\S]*?\*/|"(?:\\.|[^"\\])*"\w*|::|\.\.\.|\w+|[^\s]')


def string_parts(word):
    match = STRING.fullmatch(word)
    check(match is not None,'expected string literal')
    return json.loads(match[1]),match[2]


class SourceWord(str):
    def __new__(cls,text,line,col):
        word = super().__new__(cls,text)
        word.where = (line,col)
        return word


def tokenize(text):
    words = []
    for lineno,line in enumerate(text.splitlines(),1):
        for match in TOKEN.finditer(line):
            if not match[0].startswith(('//','/*')):
                # Source columns in this UTF-8 IFC are byte offsets.
                words.append(SourceWord(match[0],lineno,len(line[:match.start()].encode('utf-8'))))
    return tuple(words)


@dataclass
class Call:
    receiver: tuple
    member: str
    args: list
    outside: tuple


def function_group(tokens,name):
    # Scope limited to inline auto f() { return receiver.member(args...); }.
    a = single((i for i,s in enumerate(tokens) if s==name and i>0 and tokens[i-1]=='auto'
                and tokens[i+1:i+5]==('(',')','{','return')),name)
    end = match_end(tokens,a+3)
    check(tokens[end-1]==';','return statement')
    body = tokens[a+5:end-1]
    pos = list(positions(body,'.'))[-1]
    check(body[pos+2]=='(' and match_end(body,pos+2)==len(body)-1,'member call')
    outside = tokens[:a+5+pos+3] + tokens[end-2:]
    return Call(body[:pos],body[pos+1],split(body[pos+3:-1]),outside)


def outer_token(words):
    dots = list(positions(words,'.'))
    return words[dots[-1]+1] if dots else words[0]


class Session:
    def __init__(self,engine,source,mod,builder,changed,parent,alias,receiver):
        self.g,self.mod,self.builder = engine,mod,builder
        self.changed,self.parent,self.alias,self.receiver = changed,parent,alias,receiver
        self.original = tokenize(source)
        self.calls = {}
        f = engine.units[mod]
        for i,row in engine.rows(mod,'expr.call'):
            file,line = f.row('src.line',row[0])
            if not f.location((0,row[0])).startswith(f.source+':'):
                continue
            idx = row[2]
            if idx&31==6:
                idx = f.row('type.pointer',idx>>5)[0]
            if idx&31==4:
                self.calls.setdefault((line,row[1]),[]).append((i,idx))
        self.original_groups = {name:function_group(self.original,name) for name in (changed,parent)}
        self.baseline = {}
        for name,group in self.original_groups.items():
            self.baseline[name] = self.typed(group.member)
        alias_record = single((r for _,r in engine.rows(mod,'decl.alias')
                               if f.string(r[0])==alias),alias)
        self.view = engine.ty(mod,alias_record[5])
        self.replayed = {}

    def typed(self,word):
        _,idx = single(self.calls.get(word.where,()),('unchanged IFC call',word,word.where))
        return self.g.ty(self.mod,idx)

    def project(self,source):
        words = tokenize(source)
        self.replayed = {}
        for name in (self.changed,self.parent):
            old = self.original_groups[name]
            new = function_group(words,name)
            check(old.receiver==new.receiver and old.member==new.member,'receiver changed')
            if name==self.changed:
                check(old.outside==new.outside,'edit outside selected argument list')
            if name==self.parent:
                check(old.args==new.args,'second edit in parent')
            receiver = self.typed(outer_token(old.receiver))
            reused = {part:self.typed(outer_token(part)) for part in old.args}
            actual = []
            for part in new.args:
                if part[1:]==('(',')') and part[0] in self.replayed:
                    actual.append(self.replayed[part[0]])
                elif part in reused:
                    actual.append(reused[part])
                else:
                    actual.append(self.g.free_call(self.builder,part))
            self.replayed[name] = self.g.member_call(receiver,new.member,actual)
        return self.g.nested(self.replayed[self.parent],self.alias)

    def query(self,view,expression):
        self.g.events.clear()
        self.g.traces.clear()
        w = tokenize(expression)
        check(w[0]==self.receiver and len(w)>1 and (len(w)-1)%3==0,'receiver expression')
        current = Value(view,True)
        for i in range(1,len(w),3):
            check(w[i]=='[' and w[i+2]==']','expected a literal subscript')
            text,suffix = string_parts(w[i+1])
            key = self.g.fresh_arg(self.builder,suffix,text)
            current = self.g.subscript(current.ty,key)
        return self.g.pretty(current.ty)+('&' if current.lvalue else '')
