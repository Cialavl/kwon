"""Resolve source positions against the local, immutable MSVC IFC snapshot."""
from collections import defaultdict
from functools import cache, lru_cache
from pathlib import Path
import re

from ast_demo import BASE, cross_session, editor
from ast_ifc import AstEngine
from cpp_ast import ParseError
from cpp_symbols import Unit, child, qualified
from cross_probe import PROVIDER, RECEIVERS
from editor_probe import MOD
from ifc_cpp import Invalid, Unsupported, check, single, T
from ifc_eval import NoMatch, Value
from cpp_flow import Flow, Local, Template, Closure, EnumArgument, raw, function_params, specifier, declarator

UNKNOWN = (Invalid,Unsupported,NoMatch,ParseError,KeyError,IndexError,ValueError,RecursionError)


@lru_cache(maxsize=64)
def source_lines(path,stamp):
    return path.read_bytes().removeprefix(b'\xef\xbb\xbf').splitlines()


def source_file(unit,row):
    file,line = unit.row('src.line',row[1])
    return Path(unit.string(unit.row('name.source-file',file>>3)[0])),line


def original(unit):
    for i in range(unit.count('name.source-file')):
        path = Path(unit.string(unit.row('name.source-file',i)[0]))
        if path.name==unit.source:
            return path
    raise ValueError('IFC source path is missing for '+unit.source)


class Bindings:
    def __init__(self,index,parser,folder=BASE/'ifc'):
        self.index = index
        self.g = AstEngine(folder,parser) if folder else None
        self.index.interface_exports = self.interface_exports
        self.initial = {}
        self.ed = None
        self.session = None
        self.updates = {}
        self.stale = set()
        self.subscript = lru_cache(maxsize=512)(self._subscript)

    def _subscript(self,owner,key):
        self.g.events.clear()
        self.g.traces.clear()
        return self.g.subscript(owner,Value(key)).ty

    def update(self,u,previous=None):
        if previous and previous.module in self.initial:
            self.subscript.cache_clear()
            self.stale.add(previous.module)
            self.updates.pop(previous.module,None)
        m = u.module
        if m not in self.initial:
            return
        self.subscript.cache_clear()
        self.updates.pop(m,None)
        self.stale.add(m)
        if self.initial[m]==u.tree.text:
            self.stale.discard(m)
            return
        # Only reuse the existing overlay for its registered source snapshots.
        # An unsupported edit must not resurrect a type from an older revision.
        if m==MOD:
            try:
                if self.ed is None:
                    self.ed = editor(self.g)
                self.ed.project(u.tree.text)
                self.updates[m] = self.ed
            except UNKNOWN:
                return
        if m==PROVIDER:
            try:
                if self.session is None:
                    self.session,_ = cross_session(self.g)
                if self.session.edit(u.tree.text):
                    self.updates[m] = self.session
            except UNKNOWN:
                return

    @cache
    def interface_exports(self,name):
        key = name.replace(':','-')
        if not self.g or key=='std' or key not in self.g.units:
            return ()
        f = self.g.units[key]
        return tuple(f.string(mod)+(':'+f.string(part) if part else '')
                     for _,(mod,part) in self.g.rows(key,'module.exported'))

    def imports(self,names,unit=None):
        if self.g is None:
            return []
        modules = (name.replace(':','-') for name in self.index.reachable(names,unit))
        return sorted(m for m in modules if m!='std' and m in self.g.units)

    @cache
    def functions(self,m):
        f = self.g.units[m]
        result = defaultdict(list)
        # MSVC also stores the function described by a template as a
        # decl.function. Keep the template reference for deduction and emit
        # one navigation target per declaration, not two copies of it.
        templates = {r[5]:(m,i<<5|10) for i,r in self.g.rows(m,'decl.template')
                     if r[5]&31==15 and r[0] and not r[0]&7}
        for i,r in self.g.rows(m,'decl.function'):
            if not r[1] or not r[0] or r[0]&7 or not f.location(r).startswith(f.source+':'):
                continue
            key = i<<5|15
            ref = templates.get(key,(m,key))
            result[self.g.name(ref,True)].append(ref)
        return result

    def call_paths(self,u,base,name):
        """Candidate namespace paths grouped by lexical lookup level."""
        scope = u.scopes[name]
        prefix = child(base,'nestedNameSpecifier')
        if prefix:
            if prefix.kind not in ('SimpleNestedNameSpecifier','GlobalNestedNameSpecifier'):
                return
            parts = qualified(prefix.text)
            if prefix.text.startswith('::'):
                yield [parts]
                return
            parts = self.index.expand_alias(u,scope,name.start,parts)
            for i in range(len(scope.path),-1,-1):
                yield [scope.path[:i]+parts]
            return
        seen = set()
        while scope:
            paths = [scope.path]
            for begin,path,one in scope.imports:
                if begin<=name.start and (one is None or one==name.name):
                    paths.append(self.index.expand_alias(u,scope,name.start,path))
            if scope.kind in ('namespace','global'):
                for unit in self.index.visible(u):
                    if unit is not u:
                        for owner,offset,path in unit.exported_using.get((scope.path,name.name),()):
                            paths.append(self.index.expand_alias(unit,owner,offset,path))
            group = [path for path in dict.fromkeys(paths) if path not in seen]
            if group:
                yield group
            seen.update(paths)
            # A single namespace A::B node covers both A::B and A.
            if scope.parent:
                for i in range(len(scope.path)-1,len(scope.parent.path),-1):
                    path = scope.path[:i]
                    if path not in seen:
                        yield [path]
                        seen.add(path)
            scope = scope.parent

    def imported_paths(self,u,base,name,modules):
        """Search the visible namespaces, including their using-directives."""
        seen = set()
        for group in self.call_paths(u,base,name):
            paths = [path for path in group if path not in seen]
            while paths:
                yield paths
                seen.update(paths)
                paths = sorted({target for path in paths for m in modules if m!='std'
                                for target in self.namespace_imports(m).get(path,())
                                if target not in seen})

    def imported_call(self,u,base):
        name = child(base,'unqualifiedId')
        if not name or name.kind not in ('NameId','SimpleTemplateId') or name not in u.scopes:
            return []
        modules = [m for m in self.imports(tuple(u.imports),u)
                   if m not in self.stale and m not in self.initial]
        for paths in self.imported_paths(u,base,name,modules):
            keys = ['::'.join((*path,name.name)) for path in paths]
            matches = [ref for m in modules for key in keys
                       for ref in self.functions(m).get(key,())
                       if name.kind=='NameId' or ref[1]&31==10]
            if matches:
                return matches
        return []

    def location(self,ref):
        f = self.g.units[ref[0]]
        row = self.g.row(ref)
        path,line = source_file(f,row)
        check(line>0,'IFC declaration has no physical source position')
        # IFC columns are UTF-8 byte offsets. A client needs the source line
        # or an ASCII prefix before using this as a UTF-16 column.
        return dict(path=str(path),line=line-1,byte=row[2],name=self.g.name(ref),
                    full=self.g.name(ref,True),module=ref[0])

    def declaration(self,sym):
        m = sym.unit.module
        check(m in self.initial,'unmatched source')
        g = self.g
        ed = self.updates.get(m)
        if m==MOD and ed:
            if sym.name==ed.alias and sym.kind=='alias':
                return ed.current
            if sym.kind=='function' and sym.name in ed.replayed:
                return ed.replayed[sym.name]
        check(m not in self.stale,'changed source')
        if m in RECEIVERS and PROVIDER in self.stale:
            session = self.updates.get(PROVIDER)
            check(session,'incomplete template edit')
            site = single((site for site in session.dependents if site.module==m),'consumer')
            result,c = session.cache[site],session.consumers[site]
            if sym.kind=='function' and sym.name==c.layout:
                return result.layout
            if sym.kind=='function' and sym.name==c.local:
                return result.result
            if sym.kind=='field' and sym.name==c.field:
                return result.root
        f = g.units[m]
        pos = sym.unit.tree.location(sym.start)
        table = {'field':'decl.field','alias':'decl.alias','function':'decl.function'}[sym.kind]
        rows = (r for _,r in g.rows(m,table) if r[1] and r[2]==pos['utf8']
                and f.location(r)==f.source+':'+str(pos['line']))
        row = single(rows,'IFC declaration position')
        if sym.kind=='function':
            check(row[3]&31==10,'function type')
            return g.ty(m,f.row('type.function',row[3]>>5)[0])
        return g.ty(m,row[5] if sym.kind=='alias' else row[3])

    def literal_module(self,names,suffix,unit=None):
        return self._literal_module(tuple(self.imports(names,unit)),suffix)

    @cache
    def _literal_module(self,modules,suffix):
        return single((m for m in modules
                       if any(self.g.units[m].declarations('decl.template',{'operator""'+suffix}))),
                      'visible literal operator')

    @cache
    def imported_namespaces(self,m):
        return frozenset(self.g.name((m,i<<5|6),True) for i,row in self.g.rows(m,'decl.scope')
                         if row[0] and not row[0]&7 and row[3]==1)

    @cache
    def namespace_sites(self,m):
        # A nested namespace has one IFC row per component, but all the rows
        # may share the first identifier's position. Recover the actual token.
        result = defaultdict(list)
        for i,row in self.g.rows(m,'decl.scope'):
            if not row[0] or row[0]&7 or row[3]&63!=1 or not row[1]:
                continue
            hit = self.location((m,i<<5|6))
            path = Path(hit['path'])
            if not path.is_absolute() or not path.is_file() or hit['line']<0:
                continue
            rows = source_lines(path,path.stat().st_mtime_ns)
            if hit['line']>=len(rows):
                continue
            raw = rows[hit['line']]
            start = hit['byte']
            prefix = re.match(rb'(?:\w+\s*::\s*)*'+re.escape(hit['name'].encode())+rb'\b',raw[start:])
            if prefix and re.search(rb'\bnamespace\s*$',raw[:start]):
                result[hit['full']].append(dict(hit,byte=start+prefix.end()-len(hit['name'].encode())))
        return result

    def namespace_target(self,u,start,word):
        if not self.g or not word or not u.imports:
            return []
        text = u.tree.text
        left = re.search(r'((?:\b\w+\s*::\s*)+)$',text[:start])
        owner = re.sub(r'\s+','',left[1]) if left else ''
        full = owner+word
        tail = re.match(r'\s*::\s*(\w+)',text[start+len(word):])
        if not tail and not re.search(r'\busing\s+namespace\s+(?:\w+\s*::\s*)*$',text[:start]):
            return []
        mods = self.imports(tuple(u.imports),u)
        targets = [(m,h) for m in mods if m not in self.stale
                   for h in self.namespace_sites(m).get(full,())]
        if len(targets)>1 and tail:
            # Prefer the partition that exports the next qualified component.
            key = full+'::'+tail[1]
            targets = [(m,h) for m,h in targets if key in self.namespace_sites(m)
                       or key in self.imported_types(m) or key in self.functions(m)]
            # The merged namespace IFC row may point to a later nested
            # namespace. Prefer the physical reopening containing the type.
            if targets and not owner:
                m,hit = targets[0]
                refs = self.imported_types(m).get(key,())
                if len(refs)==1:
                    decl = self.location(refs[0])
                    if decl['path']==hit['path'] and decl['line']<hit['line']:
                        path = Path(hit['path'])
                        rows = source_lines(path,path.stat().st_mtime_ns)
                        pattern = re.compile(rb'^\s*(?:export\s+)?namespace\s+('+re.escape(word.encode())+rb')\s*\{')
                        for n in reversed(range(decl['line'])):
                            match = pattern.match(rows[n])
                            if match:
                                return [dict(hit,line=n,byte=match.start(1))]
        return [h for m,h in targets[:1]]


    @cache
    def imported_types(self,m):
        by_name = defaultdict(list)
        for i,row in self.g.rows(m,'decl.template'):
            if row[5]&31==6 and row[0] and not row[0]&7 and row[1]:
                ref = (m,i<<5|10)
                by_name[self.g.name(ref,True)].append(ref)
        for i,row in self.g.rows(m,'decl.scope'):
            # Ignore forward declarations and namespaces. Require a definition.
            if row[5] and row[0] and not row[0]&7 and row[3]!=1:
                ref = (m,i<<5|6)
                by_name[self.g.name(ref,True)].append(ref)
        # decl.enum has a string identifier and a separate enclosing scope.
        for i,row in self.g.rows(m,'decl.enum'):
            if row[0] and row[1]:
                ref = (m,i<<5|7)
                by_name[self.g.name(ref,True)].append(ref)
        for i,row in self.g.rows(m,'decl.alias'):
            if row[0] and row[1]:
                ref = (m,i<<5|8)
                try:
                    if not source_file(self.g.units[m],row)[1]:
                        continue
                    by_name[self.g.name(ref,True)].append(ref)
                except UNKNOWN:
                    continue
        return by_name

    @cache
    def namespace_imports(self,m):
        # Consult only local, hash-matched interface sources. The names in a
        # using-directive belong to the enclosing namespace, not to every user.
        f = self.g.units[m]
        if not f.count('dir.using'):
            return {}
        path = original(f)
        if not path.is_file():
            return {}
        data = path.read_bytes()
        if not self.g.source_matches(m,data):
            return {}
        tree = self.g.parser.parse(data.decode('utf-8-sig'),path)
        if tree.diagnostics:
            return {}
        unit = Unit(tree,path)
        result = defaultdict(set)
        for scope in set(unit.scopes.values()):
            if scope.kind=='namespace':
                for _,target,only in scope.imports:
                    if only is None:
                        result[scope.path].add(target)
        return result

    def imported_type(self,u,name):
        check(self.g and name.name,'imported type name')
        mods = self.imports(tuple(u.imports),u)
        if 'std' in u.imports and 'std' in self.g.units:
            mods = [*mods,'std']
        base = name if name.kind=='SimpleNestedNameSpecifier' else name.parent
        for paths in self.imported_paths(u,base,name,mods):
            refs = [ref for m in mods for path in paths
                    if m!='std' or path[:1]==('std',)
                    for ref in self.imported_types(m).get('::'.join((*path,name.name)),())
                    if ref[1]&31!=7 or not self.index.interface(u,m.replace('-',':'))
                    if (ref[1]&31==10)==(name.kind=='SimpleTemplateId')]
            if refs:
                return single(refs,'unique imported type')
        raise Unsupported('unknown type '+name.name)

    def enum_site(self,u,scope,member=None):
        """Resolve E or the named enumerator in [ns::]E::value."""
        if not scope or scope.kind!='SimpleNestedNameSpecifier' or not scope.name:
            return None
        prefix = child(scope,'nestedNameSpecifier')
        if prefix and prefix.kind not in ('SimpleNestedNameSpecifier','GlobalNestedNameSpecifier'):
            return None
        path = qualified(prefix.text) if prefix else ()
        local = self.index.lookup(u,u.scopes[scope],scope.start,scope.name,path,
                                  bool(prefix and prefix.text.startswith('::')))
        if local:
            if len(local)!=1 or local[0].kind!='enum':
                return None
            sym = local[0]
            if not member:
                return sym.location(),sym.signature()
            for n in sym.node.by_role('enumeratorList'):
                if n.name==member and n.start in sym.unit.declarations:
                    return sym.unit.declarations[n.start].location(),sym.full+'::'+member
            return None
        if not self.g:
            return None
        try:
            ref = self.imported_type(u,scope)
        except UNKNOWN:
            return None
        if ref[1]&31!=7:
            return None
        full = self.g.name(ref,True)
        if not member:
            return self.location(ref),'enum '+full
        f = self.g.units[ref[0]]
        start,count = self.g.row(ref)[5:7]
        if start+count>f.count('decl.enumerator'):
            return None
        for i in range(start,start+count):
            row = f.row('decl.enumerator',i)
            if row[1] and f.string(row[0])==member:
                source,line = source_file(f,row)
                return dict(path=str(source),line=line-1,byte=row[2],name=member,
                            full=full+'::'+member,module=ref[0]),full+'::'+member

    def imported_specialization(self,ref,args):
        if ref[1]&31==8:
            return self.g.alias(ref,args,{})
        if ref[1]&31!=10:
            return T(ref,args)
        params = self.g.formals(ref)
        filled = list(args)
        for param in params[len(args):]:
            if self.g.pack(param):
                continue
            check(self.g.row(param)[5],'missing required template argument')
            try:
                filled.append(self.g.default(param))
            except UNKNOWN:
                # Preserve the declared default as opaque. Only results that
                # do not need its definition are usable for further lookup.
                filled.append(T('?default'))
        return T(ref,tuple(filled))

    def declared_result(self,ty,name,arguments):
        """Find a shared object type for const/ref overloads, without choosing one."""
        scope,env = self.g.scope(ty)
        matches = []
        def compatible(param,arg):
            param = raw(self.g.replace(self.g.ty(param[0],self.g.row(param)[3]),env))
            if param==raw(arg):
                return True
            if raw(arg)!=T('int') or not isinstance(param,T):
                return False
            return param.head in ('unsigned long long','unsigned int','long','long long') or (
                param.head=='typename' and param.args[1] in ('size_type','difference_type'))
        for ref in self.g.members(scope,16,name):
            if not self.g.externally_visible(ref):
                continue
            row = self.g.row(ref)
            params = tuple(self.g.chart(ref[0],row[5]))
            if row[3]&31!=11 or len(params)!=len(arguments):
                continue
            if not all(compatible(param,arg) for param,arg in zip(params,arguments)):
                continue
            sig = self.g.units[ref[0]].row('type.nonstatic-member-function',row[3]>>5)
            result = self.g.replace(self.g.ty(ref[0],sig[0]),env)
            if name=='operator->' and isinstance(result,T) and result.head=='*':
                result = T('*',(raw(result.args[0]),))
            matches.append(raw(result))
        check(matches and all(t==matches[0] for t in matches),'ambiguous method result')
        ty = matches[0]
        check(not isinstance(ty,T) or not str(ty.head).startswith(('?','auto','decltype(auto)')),
              'unknown method result')
        return ty

    def function_result(self,ref,arity):
        m = ref[0]
        row = self.g.row(ref)
        check(row[3]&31==10,'function signature')
        sig = self.g.units[m].row('type.function',row[3]>>5)
        check(len(tuple(self.g.chart(m,row[5])))==arity,'IFC function arity')
        ty = self.g.ty(m,sig[0])
        check(ty.head not in ('auto','decltype(auto)'),'undeduced function')
        return ty

    def symbol_type(self,sym):
        return Flow(self).symbol(sym,{})

    def expression(self,u,node):
        return Flow(self).expr(u,node,{})

    def nested(self,u,node):
        return Flow(self).nested(u,node,{})

    def matching_methods(self,u,member,refs,flow,outer):
        # Narrow only a unique exact by-type match among ordinary methods.
        # Keep every declaration if templates or unknown arguments are involved.
        call = member.parent
        if (not call or call.kind!='CallExpression' or member.role!='baseExpression'
                or len(refs)<2 or any(r[1]&31!=16 for r in refs)):
            return refs
        try:
            args = [raw(flow.expr(u,n,{})) for n in call.by_role('expressionList')]
            exact = []
            for r in refs:
                types = [raw(self.g.replace(self.g.ty(r[0],self.g.row(param)[3]),outer))
                         for param in self.g.chart(r[0],self.g.row(r)[5])]
                if types==args:
                    exact.append(r)
            return exact if len(exact)==1 else refs
        except UNKNOWN:
            return refs

    def member_scopes(self,ty):
        """Yield the declaring type and substitution environment, derived first."""
        seen = set()
        while len(seen)<64:
            scope,outer = self.g.scope(ty)
            if scope in seen:
                break
            seen.add(scope)
            yield ty,scope,outer
            try:
                m,k = scope
                decl = (m,self.g.row(scope)[5]) if k&31 in (10,11) else scope
                index = self.g.row(decl)[4]
                if index&31!=15 or self.g.units[m].row('type.base',index>>5)[1]&3!=3:
                    break
                ty = self.g.base_type(scope,outer)
            except UNKNOWN:
                break

    def member_owner(self,ty,name):
        for owner,scope,_ in self.member_scopes(ty):
            if any(any(self.g.members(scope,tag,name)) for tag in (4,16,10)):
                return owner,scope
        return ty,self.g.scope(ty)[0]

    def declared_receiver(self,flow,u,receiver):
        # A library argument can be opaque even though the sole method's
        # declared result is a known class. Use this only for navigation.
        expr = receiver
        if expr.kind=='IdExpression':
            symbol = single(self.index.resolve(u,expr.one('unqualifiedId')),'variable')
            check(symbol.kind=='variable' and symbol.initializer,'initializer')
            spec = specifier(symbol.node)
            check(spec and spec.kind in ('AutoTypeSpecifier','DecltypeAutoSpecifier'),'placeholder')
            expr = symbol.initializer.one('expression')
        check(expr.kind=='CallExpression','member call')
        fn = expr.one('baseExpression')
        check(fn.kind=='MemberExpression','object method')
        base = fn.one('baseExpression')
        owner = flow.receiver(u,base,{})
        check(isinstance(owner,Local),'source receiver')
        name = fn.one('memberId').one('unqualifiedId').name
        method = single(flow.fields(owner,base).get(name,()),'unique method')
        check(method.kind=='function','method')
        params = function_params(method.node)
        count = len(expr.by_role('expressionList'))
        check(count<=len(params) and all('=' in p.text for p in params[count:]),'arity')
        decl = method.node
        ty = flow.spec(method.unit,specifier(decl),flow.class_env(owner,method))
        result = raw(flow.pointers(ty,declarator(decl)))
        if receiver.parent.attrs.get('accessLoc')=='->':
            check(isinstance(result,T) and result.head=='*','pointer expected')
            result = raw(result.args[0])
        return result

    def member_info(self,u,receiver,only=None):
        flow = Flow(self)
        try:
            ty = flow.receiver(u,receiver,{})
        except UNKNOWN:
            try:
                ty = self.declared_receiver(Flow(self),u,receiver)
            except UNKNOWN:
                check(only and receiver.kind=='IdExpression','member name')
                sym = single(self.index.resolve(u,receiver.one('unqualifiedId')),'receiver variable')
                spec = specifier(sym.node)
                tag = child(spec,'unqualifiedId')
                check(tag and tag.kind=='SimpleTemplateId' and spec.text.startswith('std::'),
                      'dependent library specialization')
                ref = self.imported_type(sym.unit,tag)
                check(ref[0]=='std' and ref[1]&31==10,'library template')
                refs = [r for k in (4,16,10) for r in self.g.members(ref,k,only)
                        if self.g.externally_visible(r)]
                check(refs,'no library declarations')
                return {only:('method' if refs[0][1]&31!=4 else 'field',
                              [self.location(r) for r in refs],self.g.name(refs[0],True))}
        result = {}
        if isinstance(ty,Local):
            target = child(child(receiver.parent,'memberId'),'unqualifiedId')
            for name,syms in flow.fields(ty,receiver).items():
                if only and only!=name:
                    continue
                if target and target.name==name and all(s.kind=='function' for s in syms):
                    try:
                        selected = flow.rules.navigation(u,target,syms,(ty,receiver))
                        # A lambda converted to a type-erased callable is not
                        # modeled by the overload ranker. Retain the known
                        # declaration for navigation, not for type deduction.
                        if not selected and len(syms)==1 and receiver.parent.parent:
                            args = receiver.parent.parent.by_role('expressionList')
                            params = function_params(syms[0].node)
                            if len(args)<=len(params) and any(
                                    arg.kind=='LambdaExpression' and
                                    re.search(r'\bstd\s*::\s*(?:move_only_)?function\s*<',param.text)
                                    for arg,param in zip(args,params)):
                                selected = syms
                        syms = selected
                    except UNKNOWN:
                        pass
                if syms:
                    result[name] = (syms[0].kind,[s.location() for s in syms],
                                    '\n'.join(s.signature() for s in syms[:5]))
            return result
        check(self.g and isinstance(ty,T),'class member receiver')
        grouped = {}
        for _,scope,outer in self.member_scopes(ty):
            current = defaultdict(list)
            for tag in (4,16,10):
                for ref in self.g.members(scope,tag,only):
                    name = self.g.name(ref)
                    if re.fullmatch(r'[^\W\d]\w*',name):
                        group = current[name]
                        if self.g.externally_visible(ref):
                            group.append(ref)
            for name,refs in current.items():
                grouped.setdefault(name,(refs,outer))
            if only in grouped:
                break
        for name,(refs,outer) in grouped.items():
            if not refs:
                continue
            locations = {}
            target = child(child(receiver.parent,'memberId'),'unqualifiedId')
            if target and target.name==name:
                refs = self.matching_methods(u,receiver.parent,refs,flow,outer)
            for ref in refs:
                loc = self.location(ref)
                locations[loc['path'],loc['line'],loc['byte']] = loc
            kind = 'field' if refs[0][1]&31==4 else 'method'
            result[name] = kind,list(locations.values()),self.g.name(refs[0],True)
        return result

    def display(self,ty):
        # Limit the hover size by text volume so narrow, deeply nested types
        # stay readable and sibling arguments don't disappear at a fixed depth.
        remaining = 1600
        def render(t):
            nonlocal remaining
            if remaining<=0:
                return '…'
            if isinstance(t,Closure):
                return '<lambda>'
            if isinstance(t,Template):
                return t.targets[0].full.replace('@anonymous::','')
            if isinstance(t,EnumArgument):
                return t.symbol.full.replace('@anonymous::','')
            if isinstance(t,(T,Local)):
                if isinstance(t,Local):
                    head = (render(t.owner)+'::'+t.head.name if t.owner else
                            t.head.full.replace('@anonymous::',''))
                elif isinstance(t.head,tuple):
                    head = self.g.name(t.head,True)
                else:
                    head = str(t.head)
                remaining -= len(head)
                if not t.args:
                    return head
                if head in ('*','&','&&'):
                    return render(t.args[0])+head
                if head=='const':
                    return 'const '+render(t.args[0])
                pieces = []
                for arg in t.args:
                    if arg==T('?default'):
                        break
                    if remaining<=0:
                        pieces.append('…')
                        break
                    pieces.append(render(arg))
                    remaining -= 2
                return head+'<'+','.join(pieces)+'>'
            if isinstance(t,str):
                return 'const char[]'
            text = self.g.pretty(t) if self.g else str(t)
            remaining -= len(text)
            return text
        return render(ty)
