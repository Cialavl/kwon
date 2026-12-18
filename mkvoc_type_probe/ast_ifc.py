"""Bridge actual C++ AST nodes to existing IFC type deduction and invalidation."""
from ifc_eval import Value
from cpp_ast import Node, ParseError
from cross_module import ModuleEngine, ModuleSession, Consumer
from ifc_cpp import check, single, Unsupported, T
from ifc_overlay import string_parts


def clean(parser,text,path):
    try:
        return parser.parse(text,path).require_clean()
    except ParseError as ex:
        raise Unsupported(str(ex)) from ex


def callee(node):
    check(node.kind=='CallExpression',('expected call',node.kind))
    fn = node.one('baseExpression')
    return fn.one('memberId') if fn.kind=='MemberExpression' else fn


def args(node):
    return node.by_role('expressionList')


def identifier(node):
    check(node.kind=='IdExpression',('expected name',node.kind))
    # Skip whitespace and comments between qualified name components.
    names = [n.name for n in node.walk('SimpleNestedNameSpecifier') if n.name]
    name = node.one('unqualifiedId')
    check(name.kind=='NameId' and name.name,'expected a non-template identifier')
    return '::'.join([*reversed(names),name.name])


class AstEngine(ModuleEngine):
    def __init__(self,folder,parser):
        super().__init__(folder)
        self.parser = parser

    def expression(self,node,env,library,namespace):
        if not isinstance(node,Node):
            # The untouched control templates still come from serialized IFC words.
            return super().expression(node,env,library,namespace)
        try:
            return self._expression(node,env,library,namespace)
        except ParseError as exc:
            raise Unsupported(str(exc)) from exc

    def _expression(self,node,env,library,namespace):
        def ev(n):
            return self.expression(n,env,library,namespace)
        if node.kind=='NestedExpression':
            return ev(node.one('expression'))
        if node.kind=='IdExpression':
            name = identifier(node)
            check(name in env,('unresolved parameter',name))
            return env[name]
        if node.kind in ('StringLiteralExpression','UserDefinedStringLiteralExpression'):
            text,suffix = string_parts(node.text)
            return self.fresh_arg(library,suffix,text).ty if suffix else text
        if node.kind=='IntLiteralExpression' and node.text.isdecimal():
            return T('int')
        if node.kind=='FloatLiteralExpression':
            return T('float' if node.text.lower().endswith('f') else 'double')
        if node.kind=='CallExpression':
            fn = node.one('baseExpression')
            actual = []
            for child in args(node):
                if child.kind=='PackExpansionExpression':
                    expr = child.one('expression')
                    pack = single({n.name for n in expr.walk('NameId') if isinstance(env.get(n.name),tuple)},
                                  'pack in expression')
                    for item in env[pack]:
                        actual.append(self.expression(expr,{**env,pack:item},library,namespace))
                else:
                    actual.append(ev(child))
            if fn.kind=='MemberExpression':
                owner = ev(fn.one('baseExpression'))
                return self.member_call(owner,identifier(fn.one('memberId')),actual)
            name = identifier(fn)
            if name=='std::move':
                return single(actual,'move by value')
            if name in env and not actual:
                return env[name]
            if '::' in name:
                check(name.startswith(namespace+'::'),'foreign function')
                name = name.split('::')[-1]
            ref = self.factory_ref(library,name)
            check(self.name(ref,True)==namespace+'::'+name,'factory namespace')
            return self.projection(ref,{},actual)
        raise Unsupported(('unsupported AST for type deduction',node.kind,node.line))


class AstBody:
    def __init__(self,engine,ref,source):
        self.parser,self.path = engine.parser,engine.units[ref[0]].source
        self.name,self.line = engine.name(ref),int(engine.location(ref).rsplit(':',1)[-1])
        self.outside,self.original = self.read(source)
        self.body = self.original

    def read(self,text):
        tree = clean(self.parser,text,self.path)
        try:
            func = tree.function(self.name,self.line)
            block = func.one('functionBody')
            check(func.parent.kind=='TemplateDeclaration','no template declaration')
            return (text[:block.start],text[block.end:]),func.return_value()
        except ParseError as exc:
            raise Unsupported(str(exc)) from exc

    def parse(self,source):
        outside,expr = self.read(source)
        check(outside==self.outside,'template signature or surrounding code changed')
        return expr

    @staticmethod
    def expression(body):
        return body


class AstConsumer(Consumer):
    @classmethod
    def read(cls,g,site,source,layout,field):
        m = site.module
        f = g.units[m]
        tree = clean(g.parser,source,f.source)
        fn = single((n for n in tree.root.walk('FunctionDefinition')
                     if n.line<=site.source_line<=tree.location(n.end)['line']),'containing function')
        expr = fn.return_value()
        check(expr.line==site.source_line and identifier(callee(expr))==g.name(site.ref),
              'source call differs from IFC')
        outer = tree.function(layout)
        def stored(function):
            decl = single((d for _,_,d in f.declarations('decl.function',{function.name})
                           if f.row('src.line',d[1])[1]==function.line),'IFC function')
            return g.ty(m,f.row('type.function',decl[3]>>5)[0])
        fld = single((d for _,d in g.rows(m,'decl.field') if f.string(d[0])==field),'IFC field')
        field_line = f.row('src.line',fld[1])[1]
        dtype = single((n for n in tree.root.walk('DecltypeSpecifier') if n.line==field_line
                        and n.parent.kind=='SimpleDeclaration'
                        and n.parent.one('initDeclaratorList').one('declarator').text==field),'decltype field')
        check(g.equivalent(stored(fn),g.stored_call(site)),'inconsistent call result')
        return cls(m,fn.name,layout,field,outer.return_value(),dtype.one('expression'),
                   stored(fn),stored(outer),g.ty(m,fld[3]))

    def downstream(self,g,new,library,namespace):
        layout = g.expression(self.layout_expr,{self.local:new},library,namespace)
        call = single((n for n in self.root_expr.walk('CallExpression')
                       if identifier(callee(n)).split('::')[-1]==self.layout),'layout reference')
        root = g.expression(self.root_expr,{identifier(callee(call)):layout},library,namespace)
        return layout,root


def module_session(engine,library,namespace,module,source,name,controls,callers):
    return ModuleSession(engine,library,namespace,module,source,name,controls,callers,
                         buffer_class=AstBody,consumer_class=AstConsumer)


class Editor:
    """Re-type a changed call argument list and the parent function in an interface."""
    def __init__(self,engine,source,module,library,namespace,changed,parent,alias,receiver):
        self.g,self.module,self.library,self.namespace = engine,module,library,namespace
        self.sequence = (changed,parent)
        self.receiver,self.alias = receiver,alias
        self.f = engine.units[module]
        self.source = source
        self.tree = self.parse(source)
        self.calls = {}
        for _,z in engine.rows(module,'expr.call'):
            if not self.f.location((0,z[0])).startswith(self.f.source+':'):
                continue
            ty = z[2]
            if ty&31==6:
                ty = self.f.row('type.pointer',ty>>5)[0]
            if ty&31==4:
                line = self.f.row('src.line',z[0])[1]
                self.calls.setdefault((line,z[1]),[]).append(ty)
        self.before = {name:self.tree.function(name).return_value() for name in self.sequence}
        self.baseline = {name:self.typed(node) for name,node in self.before.items()}
        alias_node = single((n for n in self.tree.root.walk('AliasDeclaration') if n.name==alias),alias)
        decltype = single(alias_node.walk('DecltypeNestedNameSpecifier'),'nested decltype')
        target = single(decltype.walk('CallExpression'),'alias factory')
        check(identifier(callee(target))==parent,'unexpected alias source')
        self.nested_name = self.alias_use(self.tree).text
        record = single((r for _,r in engine.rows(module,'decl.alias') if self.f.string(r[0])==alias),alias)
        self.view = engine.ty(module,record[5])
        self.current = None

    def alias_use(self,tree):
        alias = single((n for n in tree.root.walk('AliasDeclaration') if n.name==self.alias),self.alias)
        return alias.one('typeId').one('typeSpecifierList').one('unqualifiedId')

    def definition(self,line,column):
        """Resolve the nested alias use, not the new alias being declared."""
        check(self.current is not None,'no valid current view')
        use = self.alias_use(self.current_tree)
        check(use in self.current_tree.at(line,column),'not the nested alias use')
        owner = self.g.norm(self.replayed[self.sequence[-1]])
        scope,env = self.g.scope(owner)
        decl = single(self.g.members(scope,8,use.text),'direct member type alias')
        check(self.g.equivalent(self.g.alias(decl,(),env),self.current),'different alias type')
        return dict(source=self.f.source,use=use.record(),qualified=self.g.name(decl,True),
                    module=decl[0],location=self.g.location(decl))

    def parse(self,source):
        return clean(self.g.parser,source,self.f.source)

    def typed(self,expr):
        ident = callee(expr)
        loc = expr.tree.location(ident.start)
        key = loc['line'],loc['utf8']
        return self.g.ty(self.module,single(self.calls.get(key,()),('IFC call',key)))

    @staticmethod
    def outside(call):
        return (call.tree.text[:call.one('baseExpression').end],call.tree.text[call.end:])

    def project(self,source):
        self.current = None
        self.replayed = {}
        tree = self.parse(source)
        for i,name in enumerate(self.sequence):
            old = self.before[name]
            new = tree.function(name).return_value()
            check(new.kind=='CallExpression' and new.one('baseExpression').kind=='MemberExpression',
                  'expected a member factory')
            if i==0:
                check(self.outside(old)==self.outside(new),'edit outside selected call arguments')
            cached = {arg.text:self.typed(arg) for arg in args(old)}
            obj = self.typed(old.one('baseExpression').one('baseExpression'))
            inputs = []
            for arg in args(new):
                if arg.kind=='CallExpression' and callee(arg).text in self.replayed and not args(arg):
                    inputs.append(self.replayed[callee(arg).text])
                elif arg.text in cached:
                    inputs.append(cached[arg.text])
                else:
                    inputs.append(self.g.expression(arg,{},self.library,self.namespace))
            self.replayed[name] = self.g.member_call(obj,identifier(callee(new)),inputs)
        self.current = self.g.nested(self.replayed[self.sequence[-1]],self.nested_name)
        self.current_tree = tree
        return self.current

    def query(self,text):
        check(self.current is not None,'no valid current view')
        tree = clean(self.g.parser,'auto query(){ return '+text+'; }','query.cpp')
        n = tree.function('query').return_value()
        keys = []
        while n.kind=='SubscriptExpression':
            keys.append(n.one('indexExpression'))
            n = n.one('baseExpression')
        check(keys and identifier(n)==self.receiver,'unexpected receiver')
        result = self.current
        self.g.events.clear()
        self.g.traces.clear()
        for key in reversed(keys):
            argument = self.g.expression(key,{},self.library,self.namespace)
            v = self.g.subscript(result,Value(argument))
            result = v.ty
        return self.g.pretty(result)+('&' if v.lvalue else '')
