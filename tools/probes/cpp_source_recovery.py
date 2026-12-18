"""Recover physical project declarations in TUs that are missing dependencies.

Never manufacture types for missing libraries. A lexical match must have a
visible declaration and a compatible scope. Keep recovery evidence separate.
"""
from collections import defaultdict
from dataclasses import dataclass
from bisect import bisect_right
from functools import lru_cache
from pathlib import Path
import re
from cpp23_tokens import tokenize,KEYWORDS
from cpp_include_paths import revision

BUILTIN=set('auto bool char char8_t char16_t char32_t double float int long short signed unsigned void wchar_t'.split())
QUAL=set('const volatile static constexpr inline extern typename mutable register thread_local'.split())
TAGS={'class','struct','union','enum'}
BOUNDARY={'{','}',';',':','(',',','['}
ACCESS={'private','public','protected','virtual','final'}
DIRECTIVE=re.compile(r'(?m)^[ \t]*#[ \t]*(define|undef)[ \t]+([^\W\d]\w*)')

@dataclass(frozen=True,slots=True)
class Entry:
    kind:str
    owner:tuple
    path:Path
    line:int
    col:int
    type:str=''
    args:tuple=()
    body:bool=False
    signature:tuple=()
    qualifiers:tuple=()
    explicit:bool=False
    templated:bool=False
    def target(self):return self.path,self.line,self.col

def valid(w):
    return w not in KEYWORDS and w.isidentifier()

def bare(t):
    parts=re.findall(r'[^\W\d]\w*',t.partition('<')[0])
    return next((p for p in reversed(parts) if p not in QUAL and p not in TAGS),'')

def coords(text,starts,offset):
    line=bisect_right(starts,offset)-1
    col=len(text[starts[line]:offset].encode('utf-16-le'))//2
    return line,col



# Identify a class declared in a project macro followed by an out-of-class
# member body. Only follow transparent forwarding macros with simple arguments.
MACRO_HEAD=re.compile(r'(?m)^[ \t]*#[ \t]*define[ \t]+(\w+)\(([^()\n]*)\)([^\n]*)')
BASE_RE=re.compile(r'\b(?:class|struct)\s+([^;{}]+?)\s*:\s*public\s+((?:::)?\w+(?:::\w+)*)\s*\{')
def class_macros(text):
    for match in MACRO_HEAD.finditer(re.sub(r'\\\r?\n',' ',text)):
        body=match[3].strip()
        formal=[re.sub(r'/\*.*?\*/','',x).strip() for x in match[2].split(',')]
        bases=BASE_RE.search(body)
        if bases and re.search(r'::\s*\w+\s*\(\s*\)\s*$',body):
            # The generated type must be the qualifier of the final definition.
            tail=re.sub(r'\s','',body)
            name=re.sub(r'\s','',bases[1])
            if not re.search(re.escape(name)+r'::\w+\(\)$',tail):continue
            target=bases[2].lstrip(':')
            yield match[1],('',(formal.index(target) if target in formal else target,))
        else:
            proxy=re.fullmatch(r'(\w+)\s*\(([^()]*)\)',body)
            if not proxy:continue
            values=[x.strip() for x in proxy[2].split(',')]
            yield match[1],(proxy[1],tuple(formal.index(x) if x in formal else x for x in values))

class Source:
    def __init__(self,path,text):
        self.path=path
        self.text=text
        self.starts=[0]+[m.end() for m in re.finditer('\n',text)]
        self.entries=defaultdict(list)
        self.class_macros=list(class_macros(text))
        self.bases={}
        self.imports=set()
        self.macros=defaultdict(list)
        for m in DIRECTIVE.finditer(text):
            line,col=coords(text,self.starts,m.start(2))
            self.macros[m[2]].append((line,col,m[1]=='define'))
        tokens=[]
        directive=False
        first=True
        for t in tokenize(text,pp=True):
            if t.category=='newline':
                first=True
                directive=False
            else:
                if first and t.value=='#':directive=True
                if not directive:tokens.append(t)
                first=False
        self.tokens=tokens
        self.w=w=[t.value for t in tokens]+['']*4
        self.n=len(tokens)
        self.pairs=pairs={}
        opened=defaultdict(list)
        for i,item in enumerate(w):
            if item in ('(','[','{'):opened[item].append(i)
            elif item in (')',']','}'):
                stack=opened[{')':'(',']':'[','}':'{'}[item]]
                if stack:
                    other=stack.pop()
                    pairs[i]=other
                    pairs[other]=i
        self.scopes={}
        self.surface(0,self.n,(),False)

    def where(self,i):return coords(self.text,self.starts,self.tokens[i].start)

    def add(self,i,kind,owner,typ='',args=(),body=False,signature=(),qualifiers=(),explicit=False,templated=False):
        if valid(self.w[i]):
            self.entries[self.w[i]].append(Entry(kind,owner,self.path,*self.where(i),typ,args,body,signature,qualifiers,explicit,templated))

    def spans(self,opening):
        end=self.pairs.get(opening)
        if not end or end<=opening+1:return
        i=start=opening+1
        depth=0
        while i<end:
            x=self.w[i]
            if x in ('(','{','[') and i in self.pairs:i=self.pairs[i]
            elif x=='<':depth+=1
            elif x in ('>','>>'):depth=max(0,depth-len(x))
            elif x==',' and not depth:
                yield start,i
                start=i+1
            i+=1
        yield start,end

    def signature(self,opening):
        parts=[]
        for a,b in self.spans(opening):
            tokens=self.w[a:b]
            if '=' in tokens:tokens=tokens[:tokens.index('=')]
            if not tokens:continue
            if tokens==['void']:return ()
            # Drop only declarator names, never the last component of a type.
            if valid(tokens[-1]) and len(tokens)>1 and tokens[-2]!='::' and any(
                    valid(x) or x in BUILTIN for x in tokens[:-1]):
                tokens.pop()
            parts.append(' '.join(tokens))
        return tuple(parts)

    def after_template(self,i):
        if self.w[i]!='<':return i
        depth=1
        for j in range(i+1,min(self.n,i+180)):
            x=self.w[j]
            if x in (';','{','}'):break
            if x=='<':depth+=1
            if x in ('>','>>'):depth-=len(x)
            if not depth:return j+1
        return i

    def before_template(self,end):
        if end<1 or self.w[end-1] not in ('>','>>'):return end
        depth=0
        for i in range(end-1,max(-1,end-180),-1):
            x=self.w[i]
            if x in (';','{','}'):break
            if x in ('>','>>'):depth+=len(x)
            elif x=='<':
                depth-=1
                if depth==0:return i
        return end

    def arity(self,opening):
        if opening not in self.pairs:return ()
        end=self.pairs[opening]
        if end==opening+1 or end==opening+2 and self.w[opening+1]=='void':return (0,0)
        i=opening+1
        total=1
        optional=0
        depth=0
        assigned=False
        while i<end:
            token=self.w[i]
            if token in ('(','[','{') and i in self.pairs:i=self.pairs[i]
            elif token=='<':depth+=1
            elif token in ('>','>>'):depth=max(0,depth-len(token))
            elif token=='...' and not depth:return (total-1-optional,10**6)
            elif token=='=' and not depth and not assigned:optional+=1;assigned=True
            elif token==',' and not depth:total+=1;assigned=False
            i+=1
        return (total-optional,total)

    def surface(self,start,end,owner,record,depth=0):
        if depth>60:return
        w,p=self.w,self.pairs
        i=base=start
        while i<end:
            word=w[i]
            if word in ('private','public','protected') and w[i+1]==':':
                i+=2;base=i;continue
            if word=='using' and w[i+1]=='namespace':
                j=i+2
                while j<end and w[j]!=';':j+=1
                if j<end:
                    ns=tuple(x for x in w[i+2:j] if valid(x))
                    if ns and w[i+2]!='::' and any(e.kind=='namespace' and e.owner==owner for e in self.entries.get(ns[0],())):
                        ns=owner+ns
                    self.imports.add(ns)
                i=j+1;base=i;continue
            if word=='using' and valid(w[i+1]) and w[i+2]=='=':
                j=i+3
                while j<end and w[j]!=';':j+=1
                typ=''.join(w[i+3:j])
                self.add(i+1,'type',owner,typ)
                i=j+1;base=i;continue
            if word=='namespace':
                j=i+1
                names=[]
                while j<end and (valid(w[j]) or w[j]=='::'):
                    if valid(w[j]):
                        self.add(j,'namespace',owner+tuple(names))
                        names.append(w[j])
                    j+=1
                if w[j]=='{' and j in p:
                    ns=owner+tuple(names)
                    self.scopes[j]=ns
                    self.surface(j+1,p[j],ns,False,depth+1)
                    i=p[j]+1;base=i;continue
            if word in TAGS and not (i and w[i-1] in ('<',',','enum')):
                j=i+1
                if word=='enum' and w[j] in ('class','struct'):j+=1
                names=[]
                while j<end and j<i+42 and w[j] not in ('{',';',':','=',',','>'):
                    if valid(w[j]) and w[j] not in ACCESS:names.append(j)
                    if w[j]=='(' and j in p:j=p[j]
                    j+=1
                parent=j
                if w[j]==':':
                    while j<end and j<i+100 and w[j] not in (';','{'):j+=1
                if w[j]=='{' and j in p and (names or word=='enum'):
                    child=owner
                    if names:
                        name=names[-1]
                        self.add(name,'type',owner,body=True)
                        child=owner+(w[name],)
                        if parent<j:
                            self.bases[child]=tuple(x for x in w[parent+1:j] if valid(x) and x not in ACCESS)
                    self.scopes[j]=child
                    if word=='enum':
                        k=j+1
                        while k<p[j]:
                            if w[k-1] in ('{',',') and valid(w[k]):
                                self.add(k,'enum',child,'scoped' if w[i+1] in ('class','struct') else 'unscoped')
                            if w[k] in ('(','[','{') and k in p:k=p[k]
                            k+=1
                    else:self.surface(j+1,p[j],child,True,depth+1)
                    i=p[j]+1;base=i;continue
                if names and len(names)==1 and w[j]==';':self.add(names[0],'type',owner)
            if word=='(' and i in p:
                j=p[i]+1
                while w[j] in ('const','noexcept','override','final','&','&&','volatile'):j+=1
                if (i>base and valid(w[i-1]) and w[j] in (';','{','=','->',':')
                        and (i>base+1 or record) and '=' not in w[max(base,i-5):i]):
                    k=i-1
                    chain=[]
                    specialized=0
                    while k>=base+2 and w[k-1]=='::':
                        start_name=self.before_template(k-1)-1
                        if start_name<base or not valid(w[start_name]):break
                        specialized+=int(start_name!=k-2)
                        k=start_name
                        chain.append(w[k])
                    dest=owner+tuple(reversed(chain))
                    # Constructor initializer lists are calls, not declarations.
                    suffix=p[i]+1
                    if w[k-1] not in (':',',','operator','~','::') and (k>base or record or chain):
                        stop=k
                        while stop>base and w[stop-1] in ('*','&','&&','const','volatile'):stop-=1
                        stop=self.before_template(stop)
                        ret=w[stop-1] if stop>base else ''
                        templated=w[base:k].count('template')>specialized
                        quals=tuple(t for t in w[suffix:j] if t in ('const','volatile','&','&&'))
                        self.add(i-1,'method' if record or chain else 'function',dest,ret,
                                 self.arity(i),w[j] in ('{',':'),self.signature(i),quals,'explicit' in w[base:k],templated)
                        if w[j] in ('{',':'):
                            start_body=j
                            while start_body<end and w[start_body] not in ('{',';'):start_body+=1
                            if w[start_body]=='{':
                                self.scopes[start_body]=dest
                i=p[i]+1;continue
            if word=='{' and i in p:
                i=p[i]+1;base=i;continue
            if word==';':
                if i>base+1 and 'typedef' in w[base:i] and valid(w[i-1]):
                    self.add(i-1,'type',owner,' '.join(w[base+w[base:i].index('typedef')+1:i-1]))
                elif (not record and i>base+2 and w[base] in QUAL and '=' in w[base:i] and
                      w[base] not in ('typename','extern')):
                    equals=base+w[base:i].index('=')
                    if equals>base+2 and valid(w[equals-1]) and '(' not in w[base:equals]:
                        self.add(equals-1,'variable',owner,' '.join(w[base:equals-1]))
                elif record and i>base+1 and not any(x in w[base:i] for x in ('(','friend','using','typedef','template')):
                    a=base
                    while a<i and w[a] in QUAL:a+=1
                    while a+2<i and w[a+1]=='::':a+=2
                    t=''.join(w[a:self.after_template(a+1)])
                    for j in range(a+1,i):
                        if valid(w[j]) and w[j+1] in (';',',','=','['):self.add(j,'field',owner,t)
                        if w[j]=='=':break
                base=i+1
            i+=1

    def local_bindings(self):
        w,p=self.w,self.pairs
        byname=defaultdict(list)
        scope=[]
        braces=[]
        controls=[]
        params=[]
        last_type={}
        links={}
        owners={}
        declarations=set()
        template_parameters={}
        for i in range(self.n):
            word=w[i]
            if word=='template' and w[i+1]=='<':
                end=self.after_template(i+1)
                finish=end
                while finish<self.n and w[finish] not in (';','{','}'):
                    if w[finish] in ('(','[') and finish in p:finish=p[finish]
                    finish+=1
                if w[finish]=='{':finish=p.get(finish,finish)
                depth=0
                for j in range(i+2,end-1):
                    if w[j]=='<':depth+=1
                    elif w[j] in ('>','>>'):depth-=len(w[j])
                    elif not depth and w[j] in ('class','typename') and w[j-1] in ('<',','):
                        index=j+1+(w[j+1]=='...')
                        if valid(w[index]):template_parameters[index]=finish
            if i in template_parameters:
                byname[word].append((template_parameters[i],i,word))
                declarations.add(i)
                continue
            if word=='{':
                braces.append(i)
                if i in self.scopes:scope.append((i,self.scopes[i]))
            elif word=='}':
                if braces:braces.pop()
                if scope and p.get(i)==scope[-1][0]:scope.pop()
            elif word=='(' and i in p:
                after=p[i]+1
                while w[after] in ('const','noexcept','override','final','&','&&','mutable','constexpr','volatile'):
                    if w[after]=='noexcept' and w[after+1]=='(' and after+1 in p:after=p[after+1]
                    after+=1
                while valid(w[after]) and w[after].isupper():after+=1
                if w[after]=='->' and (w[i-1]==']' or valid(w[i-1])):
                    # A trailing return type finishes at the function body.
                    while after<self.n and w[after] not in (';','{','}',')','=',','):after+=1
                elif w[after]==':' and valid(w[i-1]):
                    # Constructor initializers live inside the parameter scope.
                    while w[after] in (':',',') and valid(w[after+1]):
                        init=after+2
                        while w[init]=='::' and valid(w[init+1]):init+=2
                        init=self.after_template(init)
                        if w[init] not in ('{','(') or init not in p:break
                        after=p[init]+1
                if w[after]=='{' and after in p:params.append((p[i],p[after]))
                elif i and w[i-1] in ('for','if','while','switch'):
                    tail=after
                    # The semicolons in a nested for-header do not terminate
                    # the controlled statement of an unbraced outer loop.
                    while w[tail] in ('for','if','while','switch') and w[tail+1]=='(' and tail+1 in p:
                        tail=p[tail+1]+1
                    if w[tail]=='{' and tail in p:tail=p[tail]
                    else:
                        while tail<self.n and w[tail]!=';':tail+=1
                    params.append((p[i],tail))
            if params and i>params[-1][0]:params.pop()
            if scope and (valid(word) or word=='this'):owners[i]=scope[-1][1]
            if not valid(word):continue
            prev=w[i-1] if i else ''
            if prev in ('.','->','::') or w[i+1]=='::':continue
            j=i-1
            while j>=0 and w[j] in ('&','*','&&','const','volatile'):j-=1
            typ=''
            if j>=0 and w[j] in ('>','>>'):j=self.before_template(j+1)-1
            if j>=0 and (valid(w[j]) or w[j] in BUILTIN):
                a=j
                while a>=2 and w[a-1]=='::' and valid(w[a-2]):a-=2
                while a>0 and w[a-1] in QUAL|BUILTIN:a-=1
                if a==0 or w[a-1] in BOUNDARY or w[a-1]==')':
                    # A comma-separated argument such as foo(a, alpha*f(0), c(0))
                    # does not start another typed declaration.
                    known=byname.get(w[a])
                    bound=byname.get(word)
                    binary=(known and known[-1][0]>i) or (bound and bound[-1][0]>i and
                            j+1<i and w[j+1] in ('*','&','&&') and valid(w[j]))
                    in_arguments=(a>0 and w[a-1] in (',','(') and not params)
                    if not (in_arguments and binary):
                        typ=''.join(w[j:i]).strip('*&')
            frame=braces[-1] if braces else -1
            if not typ and prev==',' and not params and frame in last_type:
                k,prior=last_type[frame]
                if i==k+2 or (w[k+1] in ('(','{','[') and p.get(k+1)==i-2):
                    typ=prior
                elif i-k<150 and w[k+1]=='=':
                    cursor=k+2
                    while cursor<i-1 and w[cursor] not in (';',',','}',']',')'):
                        if w[cursor] in ('(','{','[') and cursor in p:cursor=p[cursor]
                        cursor+=1
                    if cursor==i-1:typ=prior
            if typ and w[i+1] in ('=',',',';',')','(',':','{','[') and (params or braces):
                limit=params[-1][1] if params else p.get(frame,self.n)
                if typ=='auto' and w[i+1]=='=' and valid(w[i+2]) and w[i+3] in ('{','('):typ=w[i+2]
                byname[word].append((limit,i,typ))
                if not params:last_type[frame]=(i,typ)
                declarations.add(i)
                continue
            entries=byname[word]
            while entries and entries[-1][0]<=i:entries.pop()
            if entries:links[i]=entries[-1][1:]
        return links,owners,declarations

@lru_cache(maxsize=350)
def header(path,stamp):
    try:
        s=Source(path,path.read_text(encoding='utf-8-sig',errors='replace'))
        return s.entries,s.macros,s.bases,s.imports,s.class_macros
    except OSError:return {},{},{},set(),()

def pick(entries):
    if len(entries)==1:return entries[0]
    if not entries:return
    if all(e.kind=='namespace' and e.owner==entries[0].owner for e in entries):
        return entries[0]
    if all(e.kind in ('method','function') and e.owner==entries[0].owner and
            e.templated==entries[0].templated and
            (e.signature,e.qualifiers)==(entries[0].signature,entries[0].qualifiers) for e in entries):
        bodies=[e for e in entries if e.body]
        if len(bodies)==1:return bodies[0]
    if all(e.kind=='type' and e.owner==entries[0].owner for e in entries):
        bodies=[e for e in entries if e.body or e.type]
        if len(bodies)==1:return bodies[0]

class Recovery:
    """One immutable lexical scope graph for the current document and visible headers."""
    def __init__(self,doc,text,overlays):
        self.doc=doc
        self.source=s=Source(doc.path,text)
        self.locals,self.owners,self.decls=s.local_bindings()
        self.lookup={s.where(i):i for i in range(s.n) if valid(s.w[i])}
        self.names=defaultdict(list)
        self.bases=defaultdict(set)
        self.imports=set()
        self.macros=defaultdict(list)
        self.definitions=set()
        self.conversions={}
        self.unscoped=set()
        templates=defaultdict(set)
        for p in [doc.path]+sorted({Path(p) for p,_ in doc.inputs}):
            if p==doc.path or p in overlays:
                src=s if p==doc.path else Source(p,overlays[p])
                entries,macros,bases,imports,patterns=src.entries,src.macros,src.bases,src.imports,src.class_macros
            else:entries,macros,bases,imports,patterns=header(p,revision(p))
            for name,rule in patterns:templates[name].add(rule)
            for key,items in entries.items():
                self.names[key].extend(items)
                for e in items:
                    if e.kind=='enum' and e.type=='unscoped' and e.owner:self.unscoped.add(e.owner[-1])
                if p==doc.path:self.definitions.update((e.line,e.col) for e in items)
            for key,items in macros.items():
                for line,col,defined in items:
                    if defined:self.macros[key].append((p,line,col))
            for k,v in bases.items():self.bases[k[-1]].update(v)
            self.imports.update(imports)
        # A macro-generated method sees the declared base class in its body.
        self.generated={}
        for name_ix in range(s.n):
            name=s.w[name_ix]
            if name not in templates or s.w[name_ix+1]!='(':continue
            i=s.pairs.get(name_ix+1,-1)+1
            if not i or s.w[i]!='{':continue
            args=[''.join(s.w[a:b]) for a,b in s.spans(name_ix+1)]
            seen=set()
            while name in templates and len(templates[name])==1 and name not in seen:
                seen.add(name)
                name,params=next(iter(templates[name]))
                args=[arg if isinstance(arg,str) else args[arg] if arg<len(args) else '' for arg in params]
                if name:continue
                if not re.fullmatch(r'(?:::)?\w+(?:::\w+)*',args[0]):break
                base=bare(args[0])
                # A fixture is often a type alias to a parameterized base.
                if not any(e.kind=='type' for e in self.names.get(base,())):break
                for index in range(i+1,s.pairs.get(i,i)):
                    if valid(s.w[index]):self.generated[index]=base
                break

    def inherited(self,entries,typ):
        seen=set()
        heads={typ} if typ else set()
        while heads:
            found=[e for e in entries if e.owner and (e.owner[-1] in heads or
                   e.kind=='enum' and len(e.owner)>1 and e.owner[-2] in heads)]
            if found:return found
            seen.update(heads)
            next_owners=set()
            for name in heads:
                next_owners.update(self.bases.get(name,()))
                for alias in self.names.get(name,()):
                    if alias.kind=='type' and alias.type:next_owners.add(bare(alias.type))
            heads=next_owners-seen
        return []

    def receiver(self,i,depth=0):
        s=self.source
        w=s.w
        if i<0 or i>=s.n or depth>8:return ''
        if w[i]==']' and i in s.pairs:
            return self.receiver(s.pairs[i]-1,depth+1)
        if w[i]==')' and i in s.pairs:
            head=s.pairs[i]-1
            if head>=0 and valid(w[head]):
                candidates=[x for x in self.names.get(w[head],()) if x.kind in ('function','method','type')]
                if w[head-1] in ('.','->'):
                    candidates=self.inherited(candidates,self.receiver(head-2,depth+1))
                elif w[head-1]=='::' and head>=2:
                    candidates=self.inherited(candidates,w[head-2])
                count=s.arity(head+1)
                if count:candidates=[e for e in candidates if not e.args or e.args[0]<=count[1]<=e.args[1]]
                types={w[head] if x.kind=='type' else bare(x.type) for x in candidates}
                if len(types)==1:return next(iter(types))
            return ''
        if i in self.locals:
            _,t=self.locals[i]
            if '<' in t and w[i+1]=='[':t=t.partition('<')[2].partition('>')[0]
            return bare(t)
        if w[i]=='this':
            scope=self.owners.get(i,())
            return scope[-1] if scope else ''
        scope=self.owners.get(i,())
        if scope or i in self.generated:
            head=self.generated.get(i) or scope[-1]
            field=pick(self.inherited([e for e in self.names.get(w[i],()) if e.kind=='field'],head))
            if field:return bare(field.type)
        return bare(self.doc.types.get((*s.where(i),w[i]),''))

    def argument(self,a,b):
        w=self.source.w
        x=w[a]
        if x in ('-','+') and b==a+2 and w[a+1].isdigit():return 'int'
        if '|' in w[a:b] and all(x in ('|','::') or x.isdigit() or valid(x) for x in w[a:b]):
            operands=[w[j] for j in range(a,b) if w[j+1] in ('|',',',')')]
            if operands and all(x.isdigit() or any(e.kind=='enum' and e.type=='unscoped'
                for e in self.names.get(x,())) for x in operands):return 'int'
        if x=='(' and self.source.pairs.get(a)==a+2 and w[a+1] in BUILTIN:return w[a+1]
        if x in ('true','false'):return 'bool'
        if x.startswith('"'):return 'const char *'
        if b==a+1 and re.fullmatch(r'[0-9]+',x):return 'int'
        if re.fullmatch(r'\d*\.\d+[fF]?',x):return 'float' if x[-1] in 'fF' else 'double'
        if b==a+1 or all(t=='::' or valid(t) for t in w[a:b]):
            if b==a+1 and a in self.locals:return bare(self.locals[a][1])
            if b==a+1:
                known=self.receiver(a)
                if known and known!='int':return known
            e=pick([e for e in self.names.get(w[b-1],()) if e.kind=='enum' and e.owner and
                    (b==a+1 or w[b-3] in e.owner)])
            if e:return e.owner[-1]
        return ''

    def accepts(self,expected,actual):
        key=(expected,actual)
        if key in self.conversions:return self.conversions[key]
        seen=set()
        while expected and expected not in seen:
            seen.add(expected)
            items=self.names.get(expected,())
            for e in items:
                if (e.kind=='method' and e.owner and e.owner[-1]==expected and not e.explicit and
                    e.signature and e.args[0]<=1 and bare(e.signature[0])==actual and '*' not in e.signature[0]):
                    self.conversions[key]=True
                    return True
            aliases={bare(e.type) for e in items if e.kind=='type' and e.type}
            if len(aliases)!=1:break
            expected=next(iter(aliases))
            if expected==actual:
                self.conversions[key]=True
                return True
        self.conversions[key]=False
        return False

    def overloads(self,entries,i,opening,member):
        s=self.source
        count=s.arity(opening)
        entries=[e for e in entries if e.kind in ('function','method','type','field')]
        if count:
            # Defaults belong to the signature even when omitted at the definition.
            def identity(e):return e.owner,e.signature,e.qualifiers,e.templated
            viable={identity(e) for e in entries if e.args and e.args[0]<=count[1]<=e.args[1]}
            entries=[e for e in entries if not e.args or identity(e) in viable]
        if opening>i+1:
            entries=[e for e in entries if e.templated or e.kind=='type']
        if len(entries)<2:return entries
        if member and i-2 in self.locals:
            j,_=self.locals[i-2]
            a=j-1
            while a>0 and s.w[a-1] not in (';',',','(','{','}',')'):a-=1
            const='const' in s.w[a:j]
            if const:entries=[e for e in entries if 'const' in e.qualifiers]
            else:
                mutable={(e.owner,e.signature) for e in entries if 'const' not in e.qualifiers}
                entries=[e for e in entries if 'const' not in e.qualifiers or (e.owner,e.signature) not in mutable]
        if len(entries)<2:return entries
        args=[self.argument(a,b) for a,b in s.spans(opening)]
        def rank(e):
            points=0
            for want,got in zip(e.signature,args):
                if not got:continue
                typ=bare(want)
                if want==got:points+=5
                elif '*' not in want and typ==got:points+=4
                elif got=='const char *' and typ in BUILTIN-{'bool','auto'} and '*' not in want:return -1
                elif '*' not in want and self.accepts(typ,got):points+=2
                elif typ=='int' and got in self.unscoped:points+=1
            return points
        best=max(map(rank,entries))
        return [e for e in entries if rank(e)==best] if best>=0 else []

    def resolve(self,key):
        line,col,name=key
        s=self.source
        w=s.w
        i=self.lookup.get((line,col))
        if i is None or i in self.decls or (line,col) in self.definitions:return
        def available(path,idx):
            return line in self.doc.disabled or idx not in self.doc.excluded.get(path,())
        if i in self.locals:
            j,typ=self.locals[i]
            if w[j]==name and available(s.path,s.where(j)[0]):
                return (s.path,*s.where(j)),typ,'scope'
        prev=w[i-1] if i else ''
        member=prev in ('.','->')
        qual=prev=='::' and i>=2 and valid(w[i-2])
        current=self.owners.get(i,())
        if not member and not qual and name in self.macros:
            macros=[m for m in self.macros[name] if available(*m[:2])]
            if len(macros)==1 and (macros[0][0]!=s.path or macros[0][1]<line):
                return macros[0],'','macro'
        entries=self.names.get(name)
        if not entries:return
        entries=[e for e in entries if (e.path!=s.path or (e.line,e.col)<(line,col))
                 and available(e.path,e.line)]
        if not entries:return
        if member or qual:
            typ=self.receiver(i-2) if member else w[i-2]
            entries=self.inherited(entries,typ)
        else:
            if w[i+1]=='::':entries=[e for e in entries if e.kind in ('namespace','type')]
            if current and name==current[-1] and any(e.kind=='type' and e.owner==current[:-1] for e in entries):
                entries=[e for e in entries if e.kind=='type' and e.owner==current[:-1]]
            if not entries:return
            choices=self.inherited(entries,self.generated.get(i))
            if current and not choices:
                choices=[e for e in entries if e.owner==current]
                if not choices and current[-1] in self.bases:
                    choices=self.inherited(entries,current[-1])
            if not choices:
                choices=[e for e in entries if not e.owner or e.owner in self.imports or
                         current[:len(e.owner)]==e.owner or e.kind=='enum' and e.owner[:-1] in self.imports]
            entries=choices
        if not entries:return
        opening=s.after_template(i+1)
        if opening>i+1 and any(e.kind=='type' for e in entries):
            entries=[e for e in entries if e.kind=='type']
        elif w[opening]=='(':
            entries=self.overloads(entries,i,opening,member)
        elif not member and (valid(w[i+1]) or w[i+1] in ('&','*','<')):
            entries=[e for e in entries if e.kind=='type']
        elif not member and any(e.kind=='type' for e in entries):
            entries=[e for e in entries if e.kind=='type']
        item=pick(entries)
        if not item:return
        if item.kind=='namespace' and w[i+1]!='::' and not (prev=='namespace' or qual):return
        typ=name if item.kind=='type' else item.owner[-1] if item.kind=='enum' and item.owner else item.type
        return item.target(),typ,'member' if member else 'qualified' if qual else 'visible'
