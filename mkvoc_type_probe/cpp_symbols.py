"""Small C++ lexical and module index over source ASTs. Keep overload sets intact."""
from collections import defaultdict
from dataclasses import dataclass, field
import re

from cpp23_syntax import LEX


def child(node,role):
    return next((x for x in node.children if x.role==role),None) if node else None


def ancestry(node):
    while node is not None:
        yield node
        node = node.parent


def qualified(text):
    return tuple(re.findall(r'[^\W\d]\w*',text))


def qualifier_ids(prefix):
    """Return the owner components, keeping each template-id intact."""
    parts = []
    while prefix:
        if prefix.kind!='GlobalNestedNameSpecifier':
            parts.append(child(prefix,'templateId') or prefix)
        prefix = child(prefix,'nestedNameSpecifier')
    return tuple(reversed(parts))


def name_start(node):
    if node.kind=='SimpleNestedNameSpecifier' and node.name:
        # In ns::Kind:: the outer qualifier starts at ns, not at Kind.
        offset = node.text.rfind(node.name)
        if offset>=0:
            return node.start+offset
    return node.start


def at_utf16(tree,line,column):
    if line<0 or line>=len(tree.starts) or column<0:
        raise ValueError('invalid line/column')
    start = tree.starts[line]
    end = tree.starts[line+1] if line+1<len(tree.starts) else len(tree.text)
    data = tree.text[start:end].rstrip('\r\n').encode('utf-16-le')
    if 2*column>len(data):
        raise ValueError('column outside line')
    return start+len(data[:2*column].decode('utf-16-le'))


def position(tree,offset):
    p = tree.location(offset)
    return dict(line=p['line']-1,character=p['utf16'])


def span(tree,a,b):
    return dict(start=position(tree,a),end=position(tree,b))


@dataclass(eq=False)
class Scope:
    parent: object
    kind: str
    path: tuple
    node: object
    names: dict = field(default_factory=lambda:defaultdict(list))
    imports: list = field(default_factory=list)

    def qualify(self,path,node):
        owner = self
        for part in path:
            owner = Scope(owner,'namespace',owner.path+(part,),node)
        return owner


@dataclass(eq=False)
class Symbol:
    unit: object
    scope: Scope
    name: str
    kind: str
    node: object
    start: int
    end: int
    exported: bool
    initializer: object = None

    @property
    def full(self):
        return '::'.join((*self.scope.path,self.name))

    def signature(self):
        node = self.node
        body = child(node,'functionBody')
        text = node.tree.text[node.start:body.start] if body else node.text
        if self.kind in ('class','namespace','enum'):
            text = text.split('{',1)[0]
        return ' '.join(text.strip().split())[:300]

    def location(self):
        return dict(path=self.unit.path,range=span(self.unit.tree,self.start,self.end))


class Unit:
    def __init__(self,tree,path):
        self.tree,self.path = tree,str(path)
        # Symbol tables keep node identities from the initial fast parse.
        # A configured editor tree may replace its recovery nodes later.
        self.binding_tree=tree
        self.module = ''
        self.imports = {}
        self.table = defaultdict(lambda:defaultdict(list))
        self.unnamed = set()
        self.exported_using = defaultdict(list)
        self.using_sites = defaultdict(list)
        self.scopes,self.declarations,self.ambiguous = {},{},[]
        self.derived = []
        self.global_scope = Scope(None,'global',(),tree.root)
        self.visit(tree.root,self.global_scope,False)
        from cpp_navigation import modules
        self.module_sites = tuple(modules(self))
        positions = defaultdict(set)
        for node in self.scopes:
            if node.kind in ('NameId','SimpleTemplateId','SimpleNestedNameSpecifier','SimpleLambdaCapture') and node.name:
                start = name_start(node)
                if tree.text.startswith(node.name,start):
                    positions[node.name].add(start)
        self.occurrences = {name:sorted(values) for name,values in positions.items()}
        self.direct_initializers = [(sym,m[1]) for sym in self.declarations.values()
            if sym.kind=='function' and sym.scope.kind=='block' and sym.node.kind=='SimpleDeclaration'
            and (m:=re.fullmatch(r'\s*\(\s*([A-Za-z_]\w*)\s*\)\s*;',tree.text[sym.end:sym.node.end]))]

    def add(self,scope,name,kind,node,target,exported,init=None):
        if not name or not target:
            return
        if target.text==name:
            start = target.start
        else:
            token = next((t for t in LEX.finditer(target.text) if t[0]==name),None)
            if token is None:
                return
            start = target.start+token.start()
        symbol = Symbol(self,scope,name,kind,node,start,start+len(name),exported,init)
        scope.names[name].append(symbol)
        self.declarations[start] = symbol
        if scope.kind in ('global','class','namespace','enum'):
            self.table[scope.path][name].append(symbol)
        return symbol

    def declarator(self,node,scope,kind,exported,init=None):
        decl = child(init or node,'declarator')
        core = child(decl,'coreDeclarator')
        if core and core.kind=='ParameterPack':
            core = child(core,'coreDeclarator')
        while core and core.kind=='NestedDeclarator':
            core = child(child(core,'declarator'),'coreDeclarator')
        if core and core.kind=='BitfieldDeclarator':
            self.add(scope,core.name,'field',node,core,exported)
            return ()
        ident = child(core,'declaratorId')
        target = child(ident,'unqualifiedId')
        if not target or target.kind not in ('NameId','SimpleTemplateId','OperatorFunctionId','ConversionFunctionId'):
            return ()
        prefix = child(ident,'nestedNameSpecifier')
        # A<T>::B<N>::f belongs to A::B. Arguments are part of the
        # specialization pattern, never additional namespace components.
        path = tuple(n.name or n.text for n in qualifier_ids(prefix))
        if path:
            scope = scope.qualify(path,node)
        if kind not in ('parameter','template') and decl.by_role('declaratorChunkList'):
            if any(n.kind=='FunctionDeclaratorChunk' for n in decl.by_role('declaratorChunkList')):
                kind = 'function'
        ident_name = target.name if target.kind in ('NameId','SimpleTemplateId') else target.text
        self.add(scope,ident_name,kind,node,target,exported,child(init or node,'initializer'))
        return path

    def visit(self,n,s,exported):
        k = n.kind
        lexical = s
        self.scopes[n] = s
        dest = s
        while dest.kind=='template':
            dest = dest.parent
        if k=='ModuleDeclaration':
            self.module = re.sub(r'\s+','',n.text.split('module',1)[1].rstrip(';'))
            self.add(s,self.module,'module',n,child(n,'moduleName'),True)
        elif k=='ModuleImportDeclaration':
            name = re.sub(r'\s+','',n.text.split('import',1)[1].rstrip(';'))
            if name.startswith(':'):
                name = self.module.partition(':')[0]+name
            self.imports[name] = (exported,n)
        elif k=='ExportDeclaration':
            exported = True
        elif k=='NamespaceDefinition':
            # namespace a::b is two scopes. Keep a on the parent chain for
            # unqualified lookup, including out-of-line methods and lambdas.
            for part in n.by_role('nestedNamespaceSpecifierList'):
                if part.name:
                    self.add(s,part.name,'namespace',n,part,exported)
                    s = Scope(s,'namespace',s.path+(part.name,),part)
            if n.name:
                self.add(s,n.name,'namespace',n,n,exported)
            if not n.name:
                # Reopening an unnamed namespace in this translation unit
                # reuses it and its implicit using-directive.
                self.unnamed.add(s.path)
                exported = False
            s = Scope(s,'namespace',s.path+(n.name or '@anonymous',),n)
        elif k=='NamespaceAliasDefinition':
            self.add(s,n.name,'namespace alias',n,n,exported)
        elif k in ('ClassSpecifier','EnumSpecifier'):
            target = child(n,'unqualifiedId')
            if not target and n.parent.kind=='SimpleDeclaration' and any(
                    d.kind=='TypedefSpecifier' for d in n.parent.by_role('declSpecifierList')):
                decl = child(child(n.parent,'initDeclaratorList'),'declarator')
                ident = child(child(decl,'coreDeclarator'),'declaratorId')
                target = child(ident,'unqualifiedId')
            if target and target.name:
                kind = 'class' if k=='ClassSpecifier' else 'enum'
                prefix = child(n,'nestedNameSpecifier')
                if prefix:
                    path = tuple(x.name or x.text for x in qualifier_ids(prefix))
                    owner = self.global_scope if prefix.text.startswith('::') else s
                    s = dest = owner.qualify(path,n)
                self.add(dest,target.name,kind,n,target,exported)
                s = Scope(s,kind,s.path+(target.name,),n)
        elif k=='Enumerator':
            value = self.add(s,n.name,'enumerator',n,n,exported)
            if value and s.kind=='enum' and not re.match(r'enum\s+(class|struct)\b',s.node.text):
                s.parent.names[n.name].append(value)
                self.table[s.parent.path][n.name].append(value)
        elif k in ('AliasDeclaration','ConceptDefinition','TypenameTypeParameter',
                   'TemplateTypeParameter','TemplatePackTypeParameter'):
            kind = {'AliasDeclaration':'alias','ConceptDefinition':'concept'}.get(k,'type parameter')
            self.add(s if kind=='type parameter' else dest,n.name,kind,n,n,exported)
            if k in ('TemplateTypeParameter','TemplatePackTypeParameter'):
                for param in n.by_role('templateParameterList'):
                    self.visit(param,Scope(s,'template',s.path,n),False)
                return
        elif k=='TemplateDeclaration':
            s = Scope(s,'template',s.path,n)
        elif k=='UsingDirective':
            s.imports.append((n.end,qualified(n.text)[2:],None))
        elif k=='UsingDeclarator':
            path = qualified(n.text)
            if len(path)>1:
                s.imports.append((n.end,path[:-1],path[-1]))
                self.using_sites[s.path,path[-1]].append((s,n,exported))
                if exported and s.kind=='namespace':
                    self.exported_using[s.path,path[-1]].append((s,n.end,path[:-1]))
        elif k=='FunctionDefinition':
            owner = self.declarator(n,dest,'function',exported)
            if len(owner)>1:
                s = s.qualify(owner[:-1],n)
                owner = owner[-1:]
            s = Scope(s,'function',s.path+owner,n)
            exported = False
        elif k=='InitLambdaCapture':
            # The new object belongs to the lambda body. Its initializer
            # must still see the outer variable in [x = std::move(x)].
            outer = s.parent or s
            self.add(s,n.name,'capture',n,n,False,child(n,'initializer'))
            for nested in n.children:
                self.visit(nested,outer,False)
            return
        elif k in ('ParameterDeclaration','TypeExceptionDeclaration'):
            self.declarator(n,s,'template' if n.role=='templateParameterList' else 'parameter',False)
        elif k=='ConditionExpression':
            self.declarator(n,s,'variable',False)
        elif k=='StructuredBindingDeclaration':
            # The parser can also use this recovery node for a[i] = value.
            # Only a placeholder declaration introduces new bindings.
            if any(t.kind=='AutoTypeSpecifier' for t in n.by_role('declSpecifierList')):
                for item in n.by_role('bindingList'):
                    self.add(s,item.name,'binding',n,item,False,child(n,'initializer'))
        elif k=='SimpleDeclaration':
            spec = n.by_role('declSpecifierList')
            if not n.by_role('initDeclaratorList'):
                for item in spec:
                    if item.kind=='ElaboratedTypeSpecifier' and not child(item,'nestedNameSpecifier'):
                        tag = child(item,'unqualifiedId')
                        if tag:
                            owner = dest
                            if dest.kind=='class' and any(t.kind=='FriendSpecifier' for t in spec):
                                # An unqualified friend may refer to an existing
                                # nested type. Otherwise its first declaration is
                                # attached to the enclosing namespace, not the class.
                                while owner.kind not in ('namespace','global'):
                                    if any(v.kind in ('forward','class') for v in owner.names.get(tag.name,())):
                                        break
                                    owner = owner.parent
                            sym = self.add(owner,tag.name,'forward',item,tag,exported)
                            if owner is not dest and sym:
                                # A friend-only declaration is not introduced
                                # into ordinary name lookup. Keep its source
                                # position for navigation to a later definition.
                                owner.names[tag.name].remove(sym)
                                self.table[owner.path][tag.name].remove(sym)
            anonymous_typedef = (any(d.kind=='TypedefSpecifier' for d in spec) and
                                 any(d.kind in ('ClassSpecifier','EnumSpecifier') and
                                     not child(d,'unqualifiedId') for d in spec))
            for init in n.by_role('initDeclaratorList')[int(anonymous_typedef):]:
                self.declarator(n,dest,'field' if dest.kind=='class' else 'variable',exported,init)
        elif k=='AmbiguousStatement':
            self.ambiguous.append(n)
            # Do not introduce a shadow variable for a potential call T(x).
            self.visit(n.one('expressionAlternative'),s,exported)
            return
        elif k=='ParameterDeclarationClause':
            owner = next((p for p in ancestry(n.parent) if p.kind in
                          ('FunctionDefinition','SimpleDeclaration','LambdaExpression',
                           'ParameterDeclaration','RequiresExpression')),None)
            if not owner or owner.kind not in ('LambdaExpression','FunctionDefinition','RequiresExpression'):
                s = Scope(s,'prototype',s.path,n)
        elif k in ('CompoundStatement','LambdaExpression','IfStatement','SwitchStatement',
                   'ForStatement','ForRangeStatement','WhileStatement','Handler','RequiresExpression'):
            s = Scope(s,'block',s.path,n)
        self.scopes[n] = s
        for nested in n.children:
            # A leading return type precedes the declarator-id. The member
            # scope of A::f applies to parameters, trailing types and the body.
            outer = k=='FunctionDefinition' and nested.role=='declSpecifierList'
            self.visit(nested,lexical if outer else s,exported)

    def scope_at(self,pos):
        # Prefer the smallest enclosing AST node, even between tokens.
        return next((self.scopes[n] for n in self.node_at(pos)),self.global_scope)

    def node_at(self,pos):
        loc = self.tree.location(pos)
        return [n for n in self.binding_tree.at(loc['line'],loc['column']) if n in self.scopes]


class Index:
    def __init__(self):
        self.units = {}
        self.interface_exports = lambda name: ()
        self.interfaces = {}
        self.local_scopes = {}
        self.local_interfaces = {}
        self._reachable = {}

    def rebind(self,local_scopes=None):
        self._reachable.clear()
        self.local_scopes = local_scopes or {}
        self.local_interfaces = {}
        self.interfaces = {}
        for u in self.units.values():
            if not any(decl and (node.attrs.get('exportLoc') or ':' in u.module)
                       for _,node,decl in u.module_sites):
                continue
            if u in self.local_scopes:
                table = self.local_interfaces.setdefault(self.local_scopes[u],{})
                # Two providers in one directory are ambiguous regardless of tab order.
                table[u.module] = None if u.module in table else u
            else:
                self.interfaces[u.module] = u
        # Only the declaration branch of T(x); introduces a name. Re-evaluate
        # after visibility changes, removing any previous interpretation first.
        for u in self.units.values():
            # T v(x) is direct initialization if x is a visible value. Recheck
            # after every rebind because an imported alias can change lookup.
            for sym,name in u.direct_initializers:
                values=self.lookup(u,sym.scope,sym.start,name)
                sym.kind='variable' if values and all(v.kind in ('field','variable','parameter','capture')
                                                        for v in values) else 'function'
            for sym in u.derived:
                sym.scope.names[sym.name].remove(sym)
                del u.declarations[sym.start]
            u.derived.clear()
            for n in u.ambiguous:
                if self.ambiguity(u,n)!='declaration':
                    continue
                decl = n.one('declaration')
                init = child(decl,'initDeclaratorList')
                if not init or u.scopes[n].kind!='block':
                    continue
                count = len(u.declarations)
                u.declarator(decl,u.scopes[n],'variable',False,init)
                if len(u.declarations)>count:
                    u.derived.append(next(reversed(u.declarations.values())))

    def interface(self,unit,name):
        scope = self.local_scopes.get(unit)
        return self.local_interfaces.get(scope,{}).get(name,self.interfaces.get(name))

    def reachable(self,names,unit=None):
        # A chain of re-exports can alternate between source and IFC.
        # An edited interface owns its complete list of re-exports.
        key = self.local_scopes.get(unit),tuple(names)
        if key in self._reachable:
            return self._reachable[key]
        pending = list(key[1])
        seen = {}
        while pending:
            name = pending.pop()
            if name in seen:
                continue
            seen[name] = None
            interface = self.interface(unit,name)
            if interface:
                pending.extend(k for k,(exported,_) in interface.imports.items() if exported)
            else:
                pending.extend(self.interface_exports(name))
        self._reachable[key] = tuple(seen)
        return self._reachable[key]

    def visible(self,unit):
        yield unit
        yield from getattr(unit,'included',())
        names = list(unit.imports)
        if unit.module and ':' not in unit.module and self.interface(unit,unit.module) is not unit:
            names.append(unit.module)
        for name in self.reachable(names,unit):
            interface = self.interface(unit,name)
            if interface and interface is not unit:
                yield interface

    def expand_alias(self,u,s,pos,path):
        seen = set()
        while path and path[0] not in seen:
            seen.add(path[0])
            choices = self.lookup(u,s,pos,path[0])
            if not choices or any(x.kind!='namespace alias' for x in choices):
                break
            targets = {qualified(x.node.text.split('=',1)[1]) for x in choices}
            if len(targets)!=1:
                break
            path = targets.pop()+path[1:]
        return path

    def lookup(self,u,s,pos,name=None,prefix=(),absolute=False,qualifier=False):
        # Unqualified lookup stops at the first enclosing scope with a match.
        # Completion accumulates visible names, keeping the closest overload set.
        visible = list(self.visible(u))
        if prefix and not absolute:
            prefix = self.expand_alias(u,s,pos,prefix)
        result = {}
        paths = set()
        def collect(group,table,external=False,complete=False):
            for key in ([name] if name else table):
                for x in table.get(key,()):
                    if (x.exported if external else (complete or x.start<=pos)):
                        if x not in group[key]:
                            group[key].append(x)
        def named(group,path,complete=False):
            for unit in visible:
                local = unit in getattr(u,'included',()) or (u.module and unit.module and
                        u.module.partition(':')[0]==unit.module.partition(':')[0] and unit is not u)
                collect(group,unit.table.get(path,{}),unit is not u and not local,complete or local)
            while path in u.unnamed:
                path += ('@anonymous',)
                collect(group,u.table.get(path,{}),complete=complete)
        while s:
            group = defaultdict(list)
            if not prefix and not absolute:
                collect(group,s.names,complete=s.kind=='class')
            # Primary templates and their specializations share a spelling,
            # but each has an independent class scope.
            if (s.kind in ('namespace','global') or (s.kind=='class' and prefix) or
                s.kind=='function' and s.parent.path!=s.path) and (not absolute or not s.path):
                path = s.path+prefix
                if path not in paths:
                    named(group,path,s.kind=='class')
                    paths.add(path)
            if not absolute and not prefix:
                for begin,path,one in s.imports:
                    if begin>pos or (one and name and one!=name):
                        continue
                    for j in range(len(s.path),-1,-1):
                        temp = defaultdict(list)
                        named(temp,s.path[:j]+path)
                        if temp:
                            for k,items in temp.items():
                                if not one or k==one:
                                    group[k].extend(items)
                            break
            for key,items in group.items():
                if qualifier:
                    items = [x for x in items if x.kind in ('namespace','namespace alias','class',
                                                            'forward','type parameter','enum','alias')]
                if items and key not in result:
                    if any(x.kind=='class' for x in items):
                        items = [x for x in items if x.kind!='forward']
                    result[key] = list(dict.fromkeys(items))
            if name and name in result:
                break
            s = s.parent
        return result.get(name,[]) if name else result

    def resolve(self,u,n):
        if n not in u.scopes:
            return []
        if n.start in u.declarations and n.text==u.declarations[n.start].name:
            sym = u.declarations[n.start]
            # A parser without name binding can read T obj(f(x),g(x)) as
            # a prototype. Resolve a parenthesized argument in the block
            # when the apparent parameter type is not a known type.
            if sym.kind=='parameter' and sym.scope.kind=='prototype':
                decl = child(sym.node,'declarator')
                core = child(decl,'coreDeclarator')
                spec = child(sym.node,'typeSpecifierList')
                outer = sym.scope.parent
                while outer and outer.kind=='prototype':
                    outer = outer.parent
                if (outer and outer.kind=='block' and core and core.kind=='NestedDeclarator'
                        and spec and spec.kind=='NamedTypeSpecifier'):
                    callee = child(spec,'unqualifiedId')
                    types = self.resolve(u,callee) if callee else []
                    outside = self.lookup(u,outer,n.start,n.name)
                    if (not any(s.kind in ('class','alias','enum','type parameter') for s in types)
                            and len(outside)==1 and outside[0].kind in ('parameter','variable','field','binding')):
                        return outside
            return [sym]
        parent = n.parent
        if not parent or parent.kind=='MemberExpression' or parent.role=='memberId':
            return []
        ns = (child(n,'nestedNameSpecifier') if n.kind=='SimpleNestedNameSpecifier' else
              child(parent,'nestedNameSpecifier') if n.role=='unqualifiedId' else None)
        if ns and ns.kind not in ('SimpleNestedNameSpecifier','GlobalNestedNameSpecifier'):
            return []
        prefix = qualified(ns.text) if ns else ()
        if parent.role=='memInitializerList' and n.role=='unqualifiedId' and not prefix:
            # In C(int x) : x(x) the first x designates a member even if
            # a parameter shadows it. Arguments still use ordinary lookup.
            path = u.scopes[n].path
            fields = [item for unit in self.visible(u)
                      for item in unit.table.get(path,{}).get(n.name,())
                      if item.kind=='field' and not any(spec.kind=='StaticSpecifier'
                           for spec in item.node.by_role('declSpecifierList'))]
            if fields:
                return fields
        if parent.kind=='NamedTypeSpecifier' and not prefix:
            scope = u.scopes[n]
            while scope:
                if scope.kind=='class' and scope.path[-1:]==(n.name,):
                    tag = child(scope.node,'unqualifiedId')
                    if tag and tag.start in u.declarations:
                        return [u.declarations[tag.start]]
                if scope.names.get(n.name):
                    break
                scope = scope.parent
        hits = self.lookup(u,u.scopes[n],name_start(n),n.name,prefix,bool(ns and ns.text.startswith('::')),
                           qualifier=n.kind=='SimpleNestedNameSpecifier')
        if (n.kind=='SimpleNestedNameSpecifier' or parent.kind in ('NamedTypeSpecifier','DestructorId')) and hits and all(x.kind=='function' for x in hits):
            # The injected class name is the qualifier in C::f, even if
            # constructors named C are visible in the function's own scope.
            owner = hits[0].scope.path
            if owner[-1:]==(n.name,):
                return self.lookup(u,u.scopes[n],name_start(n),n.name,owner[:-1],True)
        return hits

    def ambiguity(self,u,n):
        call = n.one('expressionAlternative')
        base = child(call,'baseExpression')
        target = child(base,'unqualifiedId')
        if not target or target.kind!='NameId':
            return 'unknown'
        matches = self.resolve(u,target)
        kinds = {x.kind for x in matches}
        if kinds and kinds<=set(('class','enum','alias','type parameter')):
            return 'declaration'
        if kinds and kinds<=set(('variable','parameter','field','function','template')):
            return 'call'
        return 'unknown'
