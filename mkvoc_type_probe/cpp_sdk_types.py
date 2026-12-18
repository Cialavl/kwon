"""Find declarations in a dependent receiver's class, preserving overloads and specializations."""
from collections import defaultdict
from functools import lru_cache
from pathlib import Path
import re

from cpp_clang_api import runtime
from cpp_header_tokens import locations,spelling

RECORDS = {'CLASS_DECL','STRUCT_DECL','UNION_DECL','CLASS_TEMPLATE','CLASS_TEMPLATE_PARTIAL_SPECIALIZATION'}
PARAMS = {'TEMPLATE_TYPE_PARAMETER','TEMPLATE_NON_TYPE_PARAMETER','TEMPLATE_TEMPLATE_PARAMETER'}
ALIASES = {'TYPE_ALIAS_DECL','TYPEDEF_DECL'}
FUNCS = {'CXX_METHOD','FUNCTION_TEMPLATE','FUNCTION_DECL'}


@lru_cache(maxsize=300)
def text(path):
    return path.read_text(encoding='utf-8-sig',errors='replace').split('\n')


def token(path,line,col):
    line = text(path)[line]
    before = line.encode('utf-16-le')[:2*col].decode('utf-16-le')
    return line[len(before):],len(before.encode())+1


def physical(loc,word):
    if not loc.file or not loc.line or not loc.column:
        return
    point = Path(str(loc.file)),loc.line,loc.column
    hit = written(*point,word)
    if hit:
        return hit
    original = spelling(loc)
    if original and original!=point:
        return written(*original,word)


def written(p,line,col,word):
    row = text(p)[line-1].encode()
    i = col-1
    if i and re.match(rb'\w',row[i-1:i]):
        return
    if re.match(re.escape(word.encode())+rb'\b',row[i:]):
        return p,line-1,len(row[:i].decode().encode('utf-16-le'))//2


def defined(d):
    return d.get_definition() or d


def name_of(expr):
    if expr.spelling:
        return expr.spelling
    end = expr.extent.end
    if not end.file:
        return ''
    loc = spelling(end)
    path,line,col = loc or (Path(str(end.file)),end.line,end.column)
    row = text(path)[line-1].encode()[:col-1]
    word = re.search(rb'([a-zA-Z_]\w*)\s*$',row)
    return word[1].decode() if word else ''


def call_arity(expr):
    loc = spelling(expr.extent.end)
    if loc:
        p,l,c = loc
        row = text(p)[l-1].encode()[c-1:]
        arg = rb'\w+(?:(?:\.|->|::)\w+\(\))*(?:\s*[+-]\s*\w+)?'
        match = re.match(rb'\s*\(\s*('+arg+rb'(?:\s*,\s*'+arg+rb')*)?\s*\)',row)
        if match:
            return 1+match[1].count(b',') if match[1] else 0


def accepts(decl,n):
    if decl.kind.name!='CXX_METHOD' or n is None or decl.type.is_function_variadic():
        return True
    args = list(decl.get_arguments())
    if any('...' in a.type.spelling for a in args):
        return True
    if len(args)<n:
        return False
    return all(any(t.spelling=='=' for t in arg.get_tokens()) for arg in args[n:])


def compatible_specialization(owner,partial):
    """Reject distinct concrete type arguments, including implied defaults."""
    spec = partial.type
    size = min(owner.get_num_template_arguments(),spec.get_num_template_arguments())
    for i in range(size):
        arg = owner.get_template_argument_type(i).get_canonical()
        pattern = spec.get_template_argument_type(i).get_canonical()
        # A template parameter, a pack, and a non-type argument are not
        # evidence of mismatch. Compare fully resolved record identities.
        if arg.kind.name=='RECORD' and pattern.kind.name=='RECORD':
            left,right = arg.get_declaration(),pattern.get_declaration()
            if left.kind.name in ('CLASS_DECL','STRUCT_DECL') and right.kind.name in ('CLASS_DECL','STRUCT_DECL'):
                if '<' not in arg.spelling+pattern.spelling and left.canonical!=right.canonical:
                    return False
    return True


class Types:
    def __init__(self,tu):
        self.tu = tu
        self.partials = defaultdict(list)
        self.nested = defaultdict(list)
        self.explicit = defaultdict(list)
        self.extended = False
        self.records = {}
        self.typedefs = defaultdict(list)
        self.members = {}
        self.derived = defaultdict(list)
        self.traits = defaultdict(list)
        self.scan(tu.cursor)

    def specializations(self,d,children,nested=False):
        _,ci,_ = runtime()
        tpl = ci.conf.lib.clang_getSpecializedCursorTemplate(d)
        if tpl:
            if d.kind.name=='CLASS_TEMPLATE_PARTIAL_SPECIALIZATION':
                if nested:
                    self.nested[tpl.get_usr()].append(d)
            else:
                self.explicit[tpl.get_usr()].append(d)
        for item in children:
            if item._kind_id in (ci.CursorKind.CLASS_TEMPLATE.value,ci.CursorKind.STRUCT_DECL.value,
                                 ci.CursorKind.CLASS_DECL.value,ci.CursorKind.CLASS_TEMPLATE_PARTIAL_SPECIALIZATION.value):
                if item.spelling and item.is_definition():
                    self.specializations(item,list(item.get_children()),True)

    def scan(self,parent,prefix=''):
        _,ci,_ = runtime()
        for d in parent.get_children():
            if d._kind_id in (ci.CursorKind.NAMESPACE.value,ci.CursorKind.LINKAGE_SPEC.value,
                              ci.CursorKind.UNEXPOSED_DECL.value):
                if d._kind_id==ci.CursorKind.UNEXPOSED_DECL.value and d.spelling and d.location.file:
                    self.traits[prefix+d.spelling].append(d)
                self.scan(d,prefix+(d.spelling+'::' if d._kind_id==ci.CursorKind.NAMESPACE.value else ''))
            elif d._kind_id==ci.CursorKind.CLASS_TEMPLATE_PARTIAL_SPECIALIZATION.value:
                base = ci.conf.lib.clang_getSpecializedCursorTemplate(d)
                if base and d.is_definition():
                    self.partials[base.get_usr()].append(d)
                    self.specializations(d,list(d.get_children()))
            elif d._kind_id in (ci.CursorKind.CLASS_TEMPLATE.value,ci.CursorKind.STRUCT_DECL.value,ci.CursorKind.CLASS_DECL.value):
                if d.spelling and d.is_definition():
                    self.records[prefix+d.spelling] = d
                    children = list(d.get_children())
                    self.specializations(d,children)
                    for base in children:
                        if base._kind_id==ci.CursorKind.CXX_BASE_SPECIFIER.value:
                            tpl = base.type.get_declaration()
                            if tpl.kind.name in RECORDS:
                                self.derived[tpl.spelling].append(base.type)
            elif d._kind_id==ci.CursorKind.TYPEDEF_DECL.value and d.location.file:
                self.typedefs[d.spelling].append(d)

    def fields(self,d):
        if d not in self.members:
            members = defaultdict(list)
            for item in d.get_children():
                try:
                    kind = item.kind.name
                except ValueError:
                    continue
                if kind in PARAMS:
                    members['<parameters>'].append(item)
                elif kind=='CXX_BASE_SPECIFIER':
                    members['<bases>'].append(item)
                elif kind in ('UNION_DECL','ENUM_DECL','STRUCT_DECL') and (not item.spelling or item.spelling.startswith('(unnamed ') or item.is_anonymous()):
                    for part in item.get_children():
                        if part.spelling and part.kind.is_declaration():
                            members[part.spelling].append(part)
                elif item.spelling and item.kind.is_declaration():
                    members[item.spelling].append(item)
            self.members[d] = members
        return self.members[d]

    def lookup(self,t,word,env,depth=0):
        if depth>24:
            return
        while t.kind.name in ('LVALUEREFERENCE','RVALUEREFERENCE','POINTER'):
            t = t.get_pointee()
        key = re.sub(r'^(?:(?:const|volatile|typename)\s+)+','',t.spelling)
        if key in env:
            arg,outer = env[key]
            yield from self.lookup(arg,word,outer,depth+1)
            return
        # conditional_t<B,const R,R> preserves the member owner even
        # before the non-type template argument B has been evaluated.
        canonical = t.get_canonical().spelling
        if t.spelling.startswith(('_Select<','std::_Select<')) and '::template _Apply<' in t.spelling:
            # The two types of the SDK's lazy conditional are both viable
            # until its boolean template argument is known.
            for i in range(t.get_num_template_arguments()):
                arg = t.get_template_argument_type(i)
                if arg.kind.name!='INVALID':
                    yield from self.lookup(arg,word,env,depth+1)
            return
        if canonical.startswith('std::conditional<') and canonical.endswith('>::type'):
            if key.startswith(('conditional_t<','std::conditional_t<')) and t.get_num_template_arguments()==3:
                for i in (1,2):
                    yield from self.lookup(t.get_template_argument_type(i),word,env,depth+1)
                return
            for i in range(t.get_num_template_arguments()):
                arg = t.get_template_argument_type(i)
                if arg.kind.name=='INVALID':
                    continue
                name = arg.get_canonical().spelling.removeprefix('const ')
                if canonical.endswith((', const '+name+', '+name+'>::type',
                                       ', '+name+', const '+name+'>::type')):
                    yield from self.lookup(arg,word,env,depth+1)
                    return
        d = t.get_declaration()
        if d.kind.name=='TYPE_ALIAS_TEMPLATE_DECL' and d.spelling not in ('conditional_t','_Apply'):
            alias = next((x for x in d.get_children() if x.kind.name=='TYPE_ALIAS_DECL'),None)
            if alias:
                mapping = dict(env)
                for i,param in enumerate(self.fields(d)['<parameters>']):
                    if param.spelling and i<t.get_num_template_arguments():
                        arg = t.get_template_argument_type(i)
                        if arg.kind.name!='INVALID':
                            mapping[param.spelling] = arg,env
                yield from self.lookup(alias.underlying_typedef_type,word,mapping,depth+1)
                return
        if d.kind.name in ALIASES:
            yield from self.lookup(d.underlying_typedef_type,word,env,depth+1)
            return
        if d.kind.name not in RECORDS:
            canon = t.get_canonical()
            if canon.get_declaration().kind.name in RECORDS:
                yield from self.lookup(canon,word,env,depth+1)
            else:
                # A nested type in a dependent specialization has no declaration
                # cursor. Look up the alias within the fully qualified owner.
                name = canon.spelling.removeprefix('const ')
                owner,sep,child = name.rpartition('::')
                if sep and child.isidentifier() and owner.endswith('>'):
                    record = self.records.get(owner.split('<',1)[0])
                    if record:
                        for member in self.fields(record).get(child,()):
                            if member.kind.name in ALIASES:
                                yield from self.lookup(member.underlying_typedef_type,word,env,depth+1)
            return
        if d.kind.name=='CLASS_TEMPLATE' and not d.is_definition() and not d.get_definition():
            original = t.get_canonical()
            if original.spelling!=t.spelling and original.get_declaration().kind.name in RECORDS:
                yield from self.lookup(original,word,env,depth+1)
                return
        root = defined(d)
        # A forward-declared primary can be defined only by partial
        # specializations. A similarly named explicit empty case is not it.
        if not root.is_definition() and '<' in canonical and not (
                self.extended and (self.partials.get(root.get_usr()) or self.nested.get(root.get_usr()))):
            root = self.records.get(canonical.removeprefix('const ').split('<',1)[0],root)
        variants = [root]
        if root.kind.name=='CLASS_TEMPLATE':
            variants += [decl for decl in self.partials.get(root.get_usr(),())
                         if compatible_specialization(t,decl)]
            if self.extended:
                variants += [decl for decl in self.nested.get(root.get_usr(),())
                             if compatible_specialization(t,decl)]
                if not any(self.fields(v).get(word) for v in variants):
                    variants += [decl for decl in self.explicit.get(root.get_usr(),())
                                 if compatible_specialization(t,decl)]
        for record in variants:
            members = self.fields(record)
            mapping = dict(env)
            if record==root:
                for i,param in enumerate(members['<parameters>']):
                    if param.spelling and i<t.get_num_template_arguments():
                        arg = t.get_template_argument_type(i)
                        if arg.kind.name!='INVALID':
                            mapping[param.spelling] = arg,env
            if word in members:
                for decl in members[word]:
                    yield decl,mapping
            else:
                for base in members['<bases>']:
                    yield from self.lookup(base.type,word,mapping,depth+1)

    def inherited_arguments(self,receiver,word):
        # For a CRTP-style base parameter, inspect actual written derivations
        # of this template. Unrelated classes with the same member never enter.
        if receiver.kind.name!='POINTER':
            return
        pointee = receiver.get_pointee()
        owner = pointee.get_declaration()
        if owner.kind.name in ('CLASS_DECL','STRUCT_DECL'):
            qualified = pointee.get_canonical().spelling.removeprefix('const ').split('<',1)[0]
            owner = self.records.get(qualified,owner)
        if owner.kind.name!='CLASS_TEMPLATE':
            return
        fields = self.fields(owner)
        for base in fields['<bases>']:
            for i,param in enumerate(fields['<parameters>']):
                if not param.spelling or param.spelling!=base.type.spelling:
                    continue
                for spec in self.derived[owner.spelling]:
                    original = spec.get_declaration()
                    _,ci,_ = runtime()
                    primary = ci.conf.lib.clang_getSpecializedCursorTemplate(original) or original
                    if primary.canonical!=owner.canonical or spec.get_num_template_arguments()<=i:
                        continue
                    arg = spec.get_template_argument_type(i)
                    if arg.kind.name!='INVALID':
                        yield from self.lookup(arg,word,{})

    def constrained_owner(self,first):
        # Recognize a directly asserted closed trait, e.g. is_grid<T> with
        # a false primary and a single true partial for grid<Args...>.
        param = first.referenced
        if first.kind.name!='TYPE_REF' or not param or param.kind.name not in ALIASES|PARAMS:
            return
        owner = param.semantic_parent
        if not owner or owner.kind.name not in RECORDS:
            return
        _,ci,_ = runtime()
        for assertion in owner.get_children():
            if assertion.kind.name!='STATIC_ASSERT':
                continue
            cond = next(assertion.get_children(),None)
            if not cond or cond.kind.name!='DECL_REF_EXPR':
                continue
            args = list(cond.get_children())
            if len(args)!=2 or args[0].kind.name!='OVERLOADED_DECL_REF' or args[1].referenced!=param:
                continue
            ref = args[0]
            if ci.conf.lib.clang_getNumOverloadedDecls(ref)!=1:
                continue
            primary = ci.conf.lib.clang_getOverloadedDecl(ref,0)
            prefix = ''
            scope = primary.semantic_parent
            while scope and scope.kind.name=='NAMESPACE':
                prefix = scope.spelling+'::'+prefix
                scope = scope.semantic_parent
            defs = self.traits.get(prefix+ref.spelling,())
            if len(defs)!=2 or primary not in defs:
                continue
            other = next(d for d in defs if d!=primary)
            def written(decl):
                return ''.join(t.spelling for t in decl.get_tokens() if t.kind.name!='COMMENT')
            stem = 'constexprbool'+ref.spelling
            if not written(primary).endswith(stem+'=false'):
                continue
            match = re.search(re.escape(stem)+r'<(\w+)<[^<>]+>>=true$',written(other))
            if match:
                return self.records.get(prefix+match[1])

    def closed_constraint(self,param):
        if param.kind.name not in PARAMS|ALIASES or not param.semantic_parent:
            return
        _,ci,_ = runtime()
        api = ci.conf.lib

        def predicates(node):
            if node.kind.name=='BINARY_OPERATOR' and node.spelling=='&&':
                for item in node.get_children():
                    yield from predicates(item)
            elif node.kind.name=='DECL_REF_EXPR':
                yield node

        def conditions(owner):
            for node in owner.get_children():
                if node.kind.name=='COMPOUND_STMT' and owner.kind.name in FUNCS:
                    for statement in node.get_children():
                        if statement.kind.name=='DECL_STMT':
                            yield from conditions(statement)
                elif node.kind.name=='STATIC_ASSERT':
                    first = next(node.get_children(),None)
                    if first:
                        for cond in predicates(first):
                            yield cond,param
            if owner.kind.name not in PARAMS:
                return
            for node in owner.get_children():
                if node.kind.name!='TEMPLATE_REF' or not node.referenced or node.referenced.kind.name!='CONCEPT_DECL':
                    continue
                args = list(node.referenced.get_children())
                if len(args)==2 and args[0].kind.name=='TEMPLATE_TYPE_PARAMETER':
                    for cond in predicates(args[1]):
                        yield cond,args[0]

        def written(d):
            return ''.join(t.spelling for t in d.get_tokens() if t.kind.name!='COMMENT')

        for owner in (param,param.semantic_parent):
            for cond,argument in conditions(owner):
                args = list(cond.get_children())
                if len(args) not in (2,3) or args[0].kind.name!='OVERLOADED_DECL_REF' or args[1].referenced!=argument:
                    continue
                ref = args[0]
                if api.clang_getNumOverloadedDecls(ref)!=1:
                    continue
                decl = api.clang_getOverloadedDecl(ref,0)
                scope = decl.semantic_parent
                prefix = ''
                while scope and scope.kind.name=='NAMESPACE':
                    prefix = scope.spelling+'::'+prefix
                    scope = scope.semantic_parent
                traits = {written(d) for d in self.traits.get(prefix+ref.spelling,())}
                stem = 'constexprbool'+ref.spelling
                if len(args)==2:
                    if len(traits)==2 and any(t.endswith(stem+'=false') for t in traits):
                        for trait in traits:
                            match = re.search(re.escape(stem)+r'<(\w+)<[^<>]+>>=true$',trait)
                            if match:
                                return self.records.get(prefix+match[1])
                    # A single forwarding definition may strip cv/ref before
                    # testing whether T is an instantiation of template C.
                    if len(traits)!=1:
                        continue
                    alias = re.fullmatch(r'template<(?:class|typename)(\w+)>'+re.escape(stem)
                                         +r'=(\w+)<remove_cv(?:ref)?_t<\1>,(\w+)>',next(iter(traits)))
                    if not alias:
                        continue
                    stem = 'constexprbool'+alias[2]
                    traits = {written(d) for d in self.traits.get(prefix+alias[2],())}
                    candidate = self.records.get(prefix+alias[3])
                else:
                    candidate = args[2].referenced
                if not candidate or candidate.kind.name!='CLASS_TEMPLATE' or len(traits)!=2:
                    continue
                if any(t.endswith(stem+'=false') for t in traits) and any(
                        re.search(re.escape(stem)+r'<(\w+)<\w+\.\.\.>,\1>=true$',t) for t in traits):
                    return defined(candidate)

    def types(self,expr,depth=0):
        if depth>9:
            return
        kind = expr.kind.name
        t = expr.type
        if t.kind.name not in ('INVALID','DEPENDENT','AUTO') and t.spelling not in ('<bound member function type>','<dependent type>'):
            yield t,{}
            return
        ref = expr.referenced
        if ref and ref.kind.name=='VAR_DECL' and t.kind.name=='AUTO':
            children = list(ref.get_children())
            if children:
                yield from self.types(children[-1],depth+1)
            return
        first = next(expr.get_children(),None)
        if not first:
            return
        if self.extended and kind in ('MEMBER_REF_EXPR','DECL_REF_EXPR'):
            overload = next((x for x in expr.get_children() if x.kind.name=='OVERLOADED_DECL_REF'),None)
            if overload:
                _,ci,_ = runtime()
                api = ci.conf.lib
                for i in range(api.clang_getNumOverloadedDecls(overload)):
                    fn = api.clang_getOverloadedDecl(overload,i)
                    if fn.kind.name in FUNCS and accepts(fn,call_arity(expr)):
                        yield fn.result_type,{}
        if kind=='ARRAY_SUBSCRIPT_EXPR':
            for container,env in self.types(first,depth+1):
                if container.kind.name=='POINTER':
                    yield container.get_pointee(),env
                else:
                    for item,inner in self.lookup(container,'operator[]',env):
                        yield item.result_type,inner
        elif kind in ('UNEXPOSED_EXPR','PAREN_EXPR','CALL_EXPR','UNARY_OPERATOR'):
            yield from self.types(first,depth+1)
        elif kind in ('MEMBER_REF_EXPR','DECL_REF_EXPR'):
            if ref and ref.kind.name in FUNCS:
                yield ref.result_type,{}
                return
            name = name_of(expr)
            if name:
                for base,env in self.types(first,depth+1):
                    for item,inner in self.lookup(base,name,env):
                        yield (item.result_type if item.kind.name in FUNCS else item.type),inner

    def object_const(self,expr,depth=0):
        if depth>6:
            return
        t = expr.type
        if t.kind.name=='POINTER':
            t = t.get_pointee()
        if t.kind.name=='AUTO' and expr.referenced and expr.referenced.kind.name=='VAR_DECL':
            declared = expr.referenced.type
            if declared.kind.name in ('LVALUEREFERENCE','RVALUEREFERENCE'):
                if declared.get_pointee().is_const_qualified():
                    return True
                children = list(expr.referenced.get_children())
                if children:
                    return self.object_const(children[-1],depth+1)
            elif declared.kind.name=='AUTO':
                return declared.is_const_qualified()
        if t.kind.name not in ('INVALID','DEPENDENT','AUTO') and t.spelling!='<dependent type>':
            return t.is_const_qualified() or t.get_canonical().is_const_qualified()
        if expr.kind.name!='MEMBER_REF_EXPR':
            return
        parent = next(expr.get_children(),None)
        name = name_of(expr)
        if not parent or not name:
            return
        # A non-mutable data member of a const object inherits its cv
        # qualifiers. Pointer and reference members do not propagate this.
        fields = [field for base,env in self.types(parent) for field,_ in self.lookup(base,name,env)]
        if not fields or any(f.kind.name!='FIELD_DECL' or f.is_mutable_field()
                             or f.type.kind.name in ('POINTER','LVALUEREFERENCE','RVALUEREFERENCE')
                             or f.type.is_const_qualified() for f in fields):
            return
        return self.object_const(parent,depth+1)

    def overloads(self,cur,first,members):
        count = call_arity(cur)
        if count is None:
            return members
        viable = [(member,ctx) for member,ctx in members if accepts(member,count)]
        if not viable:
            return members
        if count or cur.kind.name!='MEMBER_REF_EXPR' or first.kind.name=='TYPE_REF':
            return viable
        # A const/non-const pair with the same receiver and no parameters
        # differs only by the implicit object argument. Retain other overloads.
        const = self.object_const(first)
        if const is None:
            return viable
        pairs = defaultdict(set)
        for m,_ in viable:
            if m.kind.name=='CXX_METHOD' and not m.is_static_method() and not list(m.get_arguments()):
                pairs[m.semantic_parent].add(m.is_const_method())
        return [(m,ctx) for m,ctx in viable if m.kind.name!='CXX_METHOD' or
                len(pairs[m.semantic_parent])<2 or list(m.get_arguments()) or m.is_const_method()==const]

    def parameter_types(self,param):
        owner = param.semantic_parent
        if not owner or owner.kind.name!='CLASS_TEMPLATE':
            return
        params = self.fields(owner)['<parameters>']
        if param not in params:
            return
        i = params.index(param)
        _,ci,_ = runtime()
        for spec in self.derived[owner.spelling]:
            original = spec.get_declaration()
            primary = ci.conf.lib.clang_getSpecializedCursorTemplate(original) or original
            if primary.canonical==owner.canonical and spec.get_num_template_arguments()>i:
                arg = spec.get_template_argument_type(i)
                if arg.kind.name!='INVALID':
                    yield arg

    def default_members(self,expr,word):
        # A dependent function parameter may hide the injected class name
        # behind an identity alias. Substitute only a written, single type
        # default. Deduced or explicitly bound types have higher priority.
        decl = expr.referenced
        if not decl or decl.kind.name not in ('TEMPLATE_TYPE_PARAMETER','PARM_DECL'):
            return
        owner = decl.semantic_parent
        if not owner or owner.kind.name!='FUNCTION_TEMPLATE':
            return
        env = {}
        for param in owner.get_children():
            if param.kind.name!='TEMPLATE_TYPE_PARAMETER' or not param.spelling:
                continue
            nodes = list(param.get_children())
            if len(nodes)!=1 or nodes[0].kind.name!='TYPE_REF':
                continue
            rhs = [tok.spelling for tok in param.get_tokens()]
            if len(rhs)<3 or rhs[-2]!='=' or not rhs[-1].isidentifier():
                continue
            env[param.spelling] = nodes[0].type,dict(env)
        if env:
            yield from self.lookup(expr.type,word,env)

    def infer(self,cur,word,path,line,column):
        """Fallback only. Concrete body observations take precedence."""
        if cur.kind.name not in ('MEMBER_REF_EXPR','DECL_REF_EXPR'):
            return set()
        self.extended = True
        try:
            hits = self.resolve(cur,word)
            if hits:
                return hits
            # CIndex places dependent member type names inside the enclosing
            # expression. Use the exact written qualifier of this token.
            for first in cur.get_children():
                if first.kind.name!='TYPE_REF' or not first.referenced:
                    continue
                end = spelling(first.extent.end)
                if not end or end[:2]!=(path,line+1) or end[2]>=column:
                    continue
                between = text(path)[line].encode()[end[2]-1:column-1]
                if not re.fullmatch(rb'\s*::\s*(?:template\s+)?',between):
                    continue
                param = first.referenced
                owner = self.closed_constraint(param)
                if owner:
                    for item in self.fields(owner).get(word,()):
                        point = physical(item.location,word)
                        if point:
                            hits.add(point)
                for base in (first.type,*self.parameter_types(param)):
                    for member,_ in self.lookup(base,word,{}):
                        point = physical(member.location,word)
                        if point:
                            hits.add(point)
                if not hits:
                    for member,_ in self.default_members(first,word):
                        point = physical(member.location,word)
                        if point:
                            hits.add(point)
            if not hits and cur.kind.name=='MEMBER_REF_EXPR' and name_of(cur)==word:
                obj = next(cur.get_children(),None)
                if obj and obj.kind.name=='DECL_REF_EXPR':
                    for member,_ in self.default_members(obj,word):
                        point = physical(member.location,word)
                        if point:
                            hits.add(point)
            return hits
        finally:
            self.extended = False

    def resolve(self,cur,word):
        hits = set()
        if cur.kind.name not in ('MEMBER_REF_EXPR','DECL_REF_EXPR'):
            return hits
        if name_of(cur)!=word:
            return hits
        first = next((x for x in cur.get_children() if x.kind.name!='NAMESPACE_REF'),None)
        qualified = False
        if first and cur.kind.name=='MEMBER_REF_EXPR':
            # In p->Base::f(), looking up f in the derived class can return
            # the very override containing the call. Respect explicit scope.
            qualifiers = [x for x in cur.get_children() if x.kind.name=='TYPE_REF' and
                          x.extent.end.file and re.match(rb'\s*::',text(Path(str(x.extent.end.file)))[
                              x.extent.end.line-1].encode()[x.extent.end.column-1:])]
            if qualifiers and qualifiers[-1].referenced and qualifiers[-1].referenced.kind.name in ALIASES|RECORDS:
                first = qualifiers[-1]
                qualified = True
        if first and first.kind.name=='TEMPLATE_REF' and first.referenced and first.referenced.kind.name=='CLASS_TEMPLATE':
            owner = defined(first.referenced)
            # In A<T,U>::member an unspecialized, entirely dependent
            # template-id names the primary template. No concrete argument
            # selects the float/pointer/etc. partials. Actual instantiated
            # bindings take precedence at publication time.
            rest = list(cur.get_children())
            args = rest[rest.index(first)+1:]
            generic = args and all(a.kind.name=='TYPE_REF' and a.referenced and
                                   a.referenced.kind.name=='TEMPLATE_TYPE_PARAMETER' for a in args)
            variants = [owner]
            if not generic or not self.fields(owner).get(word):
                variants.extend(self.partials.get(owner.get_usr(),()))
            for d in variants:
                for member in self.fields(d).get(word,()):
                    for loc in locations(member):
                        point = physical(loc,word)
                        if point:
                            hits.add(point)
                            break
        if first:
            if first.kind.name=='TYPE_REF' and not hits:
                owner = self.constrained_owner(first)
                if owner:
                    for member in self.fields(owner).get(word,()):
                        pt = physical(member.location,word)
                        if pt:
                            hits.add(pt)
            for base,env in self.types(first):
                members = list(self.lookup(base,word,env))
                if not members and first.kind.name=='CXX_THIS_EXPR' and not qualified:
                    members = list(self.inherited_arguments(base,word))
                if not members and base.kind.name!='POINTER':
                    for op,inner in self.lookup(base,'operator->',env):
                        if op.kind.name in FUNCS:
                            params = self.fields(op)['<parameters>']
                            mapping = dict(inner)
                            for param in params:
                                # Some smart pointers make operator-> a
                                # constrained template with a default type.
                                refs = [c for c in param.get_children() if c.kind.name=='TYPE_REF']
                                if len(refs)==1 and '=' in (t.spelling for t in param.get_tokens()):
                                    mapping[param.spelling] = refs[0].type,inner
                            members.extend(self.lookup(op.result_type,word,mapping))
                if len(members)>1:
                    members = self.overloads(cur,first,members)
                for member,_ in members:
                    for loc in locations(member):
                        pt = physical(loc,word)
                        if pt:
                            hits.add(pt)
                            break
        return hits
