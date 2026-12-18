"""Local JSON-lines editor service. Inputs are full, versioned document snapshots."""
import json
from pathlib import Path
import re
import struct
import sys
import traceback
from time import monotonic

from ast_demo import BASE
from cpp_ast import Parser,ParseError
from cpp_flow import Flow, Local
from cpp_symbols import Index,Unit,at_utf16,child,name_start,span
from cpp_tokens import semantic_tokens
from cpp_editor import outline
import cpp_navigation
import cpp_saved_links
import cpp_inactive
import cpp_dependent_links
from cpp_clang_index import CompilerIndex
from cpp_module_index import LocalModules,SourceCatalog,catalogs_changed,indexed_modules
import cpp_headers
import cpp_header_index
import cpp_live_branches
import cpp_constructors
import cpp_source_links
import cpp_module_events
import cpp_std_traits
import cpp_std_headers
from cpp_environment import ENTRY,project_sources,project_targets,sources
from ifc_bindings import Bindings,UNKNOWN,original


LIBRARY_IFCS = BASE.parent/'mkui_type_probe'/'bmi'


def installed_library(modules):
    # Installed interface layout: <prefix>/share/<package>/modules
    prefix = modules.parents[2]
    return prefix/'lib'/modules.parent.name/'bmi'/prefix.parent.name


def library_folders():
    for sdk,_ in cpp_navigation.source_roots():
        if len(sdk.parents)>3 and sdk.parents[1].name=='share':
            yield installed_library(sdk)
    yield LIBRARY_IFCS


def revision(path):
    try:
        info = path.stat()
        return info.st_mtime_ns,info.st_size,info.st_ino
    except OSError:
        return None


def key(path):
    return str(Path(path).absolute()).casefold()


def word_at(text,pos):
    start = end = pos
    while start and (text[start-1].isalnum() or text[start-1]=='_'):
        start -= 1
    while end<len(text) and (text[end].isalnum() or text[end]=='_'):
        end += 1
    return start,end


class Project:
    def __init__(self,parser,mode='snapshot',*,library=None,immutable=False):
        # Only for offline replay of one verified snapshot. Interactive sessions
        # always keep normal file and build-metadata change detection.
        self.immutable=immutable
        self.parser = parser
        self.index = Index()
        self.function_links = cpp_navigation.FunctionLinks(self)
        self.compiler = CompilerIndex()
        self.catalogs = {}
        self.catalog_check = 0
        self.imported = set()
        self.recent = {}
        self.module_files = project_sources() if mode=='original' else ()
        self.targets = project_targets() if self.module_files else {}
        self.source_catalog = SourceCatalog(self.module_files,parser) if self.module_files else None
        self.local_modules = LocalModules(parser) if not mode else None
        self.branches = cpp_live_branches.Branches() if self.local_modules else None
        self.saved = cpp_saved_links.SavedLinks() if mode=='original' else None
        # Only the explicit fixture session may use archived source coordinates.
        # A live checkout and its SDK can move independently of that snapshot.
        snapshot = mode=='snapshot'
        self.bind = Bindings(self.index,parser,BASE/'ifc' if snapshot else None)
        self.libraries = (library,) if library else (() if snapshot else tuple(library_folders()))
        self.inventory_check = monotonic()+3
        self.library = None
        self.library_sources = {}
        self.library_inputs = None
        self.library_imports = set()
        self.base = {}
        self.versions = {}
        if snapshot:
            self.load()

    def load(self):
        entry = [file for file in sources() if file.parent==ENTRY and file.is_file()]
        for p in sorted([*BASE.glob('*src/*'),*entry]):
            if p.suffix not in ('.cpp','.ixx'):
                continue
            raw = p.read_bytes()
            tree = self.parser.parse(raw.decode('utf-8-sig'),p)
            u = Unit(tree,p)
            if p.parent!=ENTRY and u.module and u.module in self.bind.g.units and self.bind.g.source_matches(u.module,raw):
                self.bind.initial[u.module] = tree.text
            self.base[key(u.path)] = u
        self.index.units.update(self.base)
        self.index.rebind()

    def library_files(self):
        paths = {LIBRARY_IFCS/'std.ifc'}
        for folder in self.libraries:
            paths.update(folder.glob('*.ifc'))
        return {p:revision(p) for p in paths}

    def library_changed(self):
        return (self.library_inputs is not None and
                (self.library_inputs!=self.library_files() or
                 any(revision(p)!=old for p,old in self.library_sources.items())))

    def attach_library(self,imports):
        files = self.library_files()
        # A changed local import graph need not reload the SDK. A new IFC
        # still changes the inventory, even if it did not exist at open time.
        requested = {p.stem for p,state in files.items() if state and p.stem in imports}
        if (self.library_inputs==files and requested<=self.library_imports and
                all(revision(p)==old for p,old in self.library_sources.items())):
            return
        self.library_inputs = files
        self.library_imports = requested
        self.library_sources = {}
        self.library = None
        self.bind = Bindings(self.index,self.parser,None)
        for folder in self.libraries:
            include_std = 'std' in imports and files.get(LIBRARY_IFCS/'std.ifc')
            if not folder.is_dir() or not (include_std or any(
                    p.parent==folder and p.stem in imports and files[p] for p in files)):
                continue
            try:
                candidate = Bindings(self.index,self.parser,folder)
                # A package upgrade can keep the same module and filename
                # while moving every declaration. Check all partitions, not
                # just the small re-exporting primary interface.
                g = candidate.g
                mismatches = set()
                for m,f in g.units.items():
                    if m in ('std','std.compat'):
                        continue
                    path = original(f)
                    self.library_sources[path] = revision(path)
                    if not self.library_sources[path] or not g.source_matches(m,path.read_bytes()):
                        mismatches.add(m)
                if 'std' not in g.units and files.get(LIBRARY_IFCS/'std.ifc'):
                    from ifc_cpp import Reader
                    g.units.update(Reader(LIBRARY_IFCS,{'std'}).units)
            except (OSError,ValueError,struct.error):
                # A partition can still be in flight. Do not keep addresses
                # from an earlier package after a failed checksum.
                self.index.interface_exports = self.bind.interface_exports
                continue
            for m in mismatches:
                primary = m.partition('-')[0]
                for name in list(g.units):
                    if name.partition('-')[0]==primary:
                        del g.units[name]
            if not set(imports).intersection(g.units):
                self.index.interface_exports = self.bind.interface_exports
                continue
            self.bind = candidate
            self.library = folder
            self.library_imports.update(g.units)
            return

    def change(self,path,text,version):
        k = key(path)
        previous = self.index.units.get(k)
        base = self.base.get(k)
        if previous and previous.tree.text==text and k in self.versions and k not in self.imported:
            self.versions[k] = version
            return previous
        if base and base.tree.text==text:
            unit = base
        else:
            unit = self.recent.pop(k,None)
            if not unit or unit.tree.text!=text or not self.compiler.reusable(path):
                profile = None
                parent = None
                variants = ()
                if self.local_modules and Path(path).suffix.lower() in ('.cpp','.ixx','.cppm','.cc','.cxx','.mpp','.ccm','.cxxm'):
                    p = Path(path).absolute()
                    target = self.local_modules.context(p,text)[0]
                    profile = target.profiles.get(p)
                    variants = getattr(target,'variants',())
                elif self.branches:
                    parent = self.branches.parent(self,Path(path).absolute())
                from cpp_fast_bind import parse_document
                unit = Unit(parse_document(self.parser,self.local_modules,text,path,profile,parent,variants),path)
                unit.compile_profile = profile
                unit.header_variants = variants
                if parent:unit.header_parent=parent
        if self.bind and base and previous is not unit:
            self.bind.update(unit,previous)
        self.index.units[k] = unit
        self.compiler.changed(path,text)
        self.invalidate_headers(path)
        self.versions[k] = version
        self.imported.discard(k)
        self.rebind()
        return unit

    def rebind(self):
        if self.saved:
            self.saved.reset()
        for k in self.imported:
            self.index.units.pop(k,None)
            if k in self.base and k not in self.versions:
                self.index.units[k] = self.base[k]
        opened = {k:self.index.units[k] for k in self.versions}
        for u in opened.values():
            u.included = ()
            u.module_members = ()
        loaded = indexed_modules(self.compiler,opened,self.parser,self.catalogs)
        scopes = {}
        if self.source_catalog:
            loaded.update(self.source_catalog.bind(opened))
        elif self.local_modules:
            local,scopes = self.local_modules.bind(opened,self.catalogs)
            loaded.update(local)
        self.imported = set(loaded).difference(opened)
        self.index.units.update((k,loaded[k]) for k in loaded if k in self.imported)
        if self.libraries:
            imports = {name for unit in self.index.units.values() for name in unit.imports}
            if self.saved:imports.add('std')
            if imports:self.attach_library(imports)
        self.index.rebind(scopes)

    def invalidate_headers(self,path):
        for unit in self.index.units.values():
            if hasattr(unit,'include_index') and Path(path) in unit.tree.headers:
                del unit.include_index

    def close(self,path):
        self.compiler.changed(path)
        self.invalidate_headers(path)
        k = key(path)
        self.versions.pop(k,None)
        previous = self.index.units.pop(k,None)
        if previous and k not in self.base and self.compiler.reusable(path):
            # VS Code may release an invisible document between two lookups.
            # Retain the parsed buffer only, not the old visible header set.
            if hasattr(previous,'include_index'):
                del previous.include_index
            if len(self.recent)>=4:
                self.recent.pop(next(iter(self.recent)))
            self.recent[k] = previous
        if k in self.base:
            self.index.units[k] = self.base[k]
            self.bind.update(self.base[k],previous)
        self.rebind()

    def ambiguity(self,u,n):
        status = self.index.ambiguity(u,n)
        if status=='unknown' and self.bind:
            base = n.one('expressionAlternative').one('baseExpression')
            if self.bind.imported_call(u,base):
                return 'ifc candidate'
            name = child(base,'unqualifiedId')
            if name and cpp_headers.declarations(u,name.name):
                return 'header candidate'
        return status

    def member_info(self,u,receiver,only=None):
        try:
            return self.bind.member_info(u,receiver,only)
        except UNKNOWN:
            return {}

    def call_detail(self,u,node,label,hover):
        # Infer with the actual arguments, including explicit template arguments.
        # Navigation needs the declaration only and does not pay for this step.
        if not hover:
            return label
        expr = node.parent
        if expr.role=='memberId':
            expr = expr.parent
        if expr.role!='baseExpression' or expr.parent.kind!='CallExpression':
            return label
        try:
            spelling = self.bind.display(self.bind.expression(u,expr.parent))
            tail = '// '+spelling
            if '?' not in spelling and not label.endswith(tail):
                return label+'\n'+tail
        except UNKNOWN:
            pass
        return label

    def resolve(self,u,pos,hover=False):
        text = u.tree.text
        begin,end = word_at(text,pos)
        declared = u.declarations.get(begin)
        if declared and declared.kind=='function':
            # Box<T>::f is the declarator here, not a dependent type lookup.
            return self.symbol_info([declared],begin,end)
        nodes = u.node_at(min(pos,end-1) if end>begin else pos)
        site = cpp_navigation.module_at(u,pos)
        if site:
            module,decl,exported = site
            hits = cpp_navigation.definition(self,module,u)
            detail = ('module ' if exported else 'import ')+module+';'
            if hover and len(hits)==1:
                detail += '\n// '+hits[0]['path']
            return hits,detail,*cpp_navigation.module_range(decl)
        for node in nodes:
            if node.kind=='SimpleNestedNameSpecifier' and node.name and name_start(node)==begin:
                enum = self.bind.enum_site(u,node)
                if enum:
                    return [enum[0]],enum[1],begin,end
                hits = self.index.resolve(u,node)
                if hits:
                    if len(hits)>1 and not hover and self.saved and all(h.kind=='namespace' for h in hits):
                        canonical = self.saved.lookup(self,u,begin,node.name)
                        if len(canonical)==1 and not canonical[0].get('expansion'):
                            return canonical,'namespace '+node.name,begin,end
                    if all(h.kind=='namespace' for h in hits):
                        hits = hits[:1]
                    return self.symbol_info(hits,begin,end)
            if node.kind=='SimpleLambdaCapture' and node.name==text[begin:end]:
                hits = self.index.resolve(u,node)
                if hits:
                    return self.symbol_info(hits,begin,end)
            if node.kind=='UserDefinedStringLiteralExpression' and self.bind:
                sub = node.parent
                if sub.kind=='SubscriptExpression':
                    ty = self.bind.expression(u,sub)
                    return [],self.bind.display(ty)+'&',sub.start,sub.end
            template_call = (node.kind=='SimpleTemplateId' and node.parent.kind in ('IdExpression','NamedTypeSpecifier')
                             and node.start==begin and text[begin:end]==node.name)
            if (node.kind=='NameId' and node.start==begin) or template_call:
                scope = child(node.parent,'nestedNameSpecifier')
                if scope and node.parent.kind=='IdExpression' and node.kind=='NameId':
                    enum = self.bind.enum_site(u,scope,node.name)
                    if enum:
                        return [enum[0]],enum[1],begin,end
                if scope and scope.kind in ('DecltypeNestedNameSpecifier','TemplateNestedNameSpecifier'):
                    target,t = self.bind.nested(u,node)
                    return [target],target['full']+' = '+self.bind.display(t),node.start,node.end
                if scope and scope.kind=='SimpleNestedNameSpecifier' and not u.module:
                    try:
                        target,t = self.bind.nested(u,node)
                        return [target],target['full']+' = '+self.bind.display(t),node.start,node.end
                    except UNKNOWN:
                        pass
                if node.parent.role=='memberId' and node.parent.parent.kind=='MemberExpression':
                    receiver = child(node.parent.parent,'baseExpression')
                    info = self.member_info(u,receiver,node.name).get(node.name)
                    if info:
                        return info[1],self.call_detail(u,node,info[2],hover),node.start,node.end
                    break
                hits = self.index.resolve(u,node)
                if template_call and len(hits)>1:
                    hits = cpp_std_traits.select(self.index,u,node,hits)
                if node.parent.role=='baseExpression' and node.parent.parent.kind=='CallExpression':
                    try:
                        hits = Flow(self.bind).rules.adl(u,node.parent,hits,{})
                    except UNKNOWN:
                        pass
                if hits and node.parent.role=='baseExpression' and all(s.kind=='function' for s in hits):
                    try:
                        hits = Flow(self.bind).rules.navigation(u,node,hits)
                        if not hits:
                            break
                    except UNKNOWN:
                        pass
                if template_call and hits and node.parent.kind=='NamedTypeSpecifier' and all(
                        s.kind=='class' for s in hits):
                    # A single primary template remains navigable even
                    # when some arguments come from unavailable headers.
                    if len(hits)>1 or hover or hits[0].node.one('unqualifiedId').kind!='NameId':
                        ty = Flow(self.bind).spec(u,node.parent,{})
                        if isinstance(ty,Local):
                            hits = [ty.head]
                if not hits and self.bind and (node.parent.role=='baseExpression' or
                                               node.parent.kind=='UsingDeclarator'):
                    refs = self.bind.imported_call(u,node.parent)
                    if refs:
                        targets = [self.bind.location(ref) for ref in refs]
                        label = self.call_detail(u,node,targets[0]['full']+'(…)',hover)
                        return targets,label,node.start,node.start+len(node.name)
                    if not scope:
                        headers = cpp_headers.declarations(u,node.name)
                        if headers:
                            return headers,node.name+'(…)\n// '+headers[0]['path'],node.start,node.end
                if not hits and node.parent.kind in ('NamedTypeSpecifier','UsingDeclarator'):
                    try:
                        ref = self.bind.imported_type(u,node)
                        decl = self.bind.location(ref)
                        label = ('enum ' if ref[1]&31==7 else '')+decl['full']
                        return [decl],label,node.start,node.end
                    except UNKNOWN:
                        pass
                if hits:
                    locations,label,a,b = self.symbol_info(hits,node.start,node.end)
                    if self.saved and all(s.kind=='forward' for s in hits):
                        locations = self.saved.complete(self,u,hits) or locations
                    if len(hits)==1 and hits[0].kind=='function':
                        label = self.call_detail(u,node,label,hover)
                    return locations,label,a,b
                break
        if begin in u.declarations:
            return self.symbol_info([u.declarations[begin]],begin,end)
        return [],'',begin,end

    def symbol_info(self,hits,begin,end):
        # Preserve every equally viable definition for navigation.
        labels = [s.signature() for s in hits[:5]]
        if len(hits)==1 and self.bind:
            try:
                ty = self.bind.symbol_type(hits[0])
                label = self.bind.display(ty)
                if '?' not in label:
                    labels.append('// '+label)
            except UNKNOWN:
                pass
        return [s.location() for s in hits],'\n'.join(labels),begin,end

    def completion(self,u,pos):
        text = u.tree.text
        before = text[:pos]
        imported = re.search(r'(?m)^[ \t]*(?:export[ \t]+)?import[ \t]+([\w.]*)\Z',before)
        if imported:
            prefix = imported[1]
            return [dict(label=name,kind='module',detail='import '+name+';',prefix=len(prefix))
                    for name in cpp_navigation.names(self,u) if name.startswith(prefix) and name!=u.module]
        member = re.search(r'(?:\.|->)\s*(\w*)$',before)
        if member:
            start = member.start(1)
            # Complete a missing member name in a throwaway AST only. The
            # session's revision, tracked overlay and original source stay intact.
            marker = '__kwon_completion'
            suffix = text[word_at(text,pos)[1]:]
            if not suffix.lstrip().startswith((';',')',',',']','(')):
                suffix = ';'+suffix
            probe = Unit(self.parser.parse(text[:start]+marker+suffix,u.path),u.path)
            node = next((n for n in probe.node_at(start) if n.kind=='MemberExpression'),None)
            if not node:
                return []
            self.index.local_scopes[probe]=self.index.local_scopes.get(u)
            try:
                info = self.member_info(probe,child(node,'baseExpression'))
            finally:
                self.index.local_scopes.pop(probe,None)
            return [dict(label=k,kind=v[0],detail=v[2]) for k,v in info.items()
                    if k.startswith(member[1])]
        prefix = re.search(r'((?:\w+::)+)?(\w*)$',before)
        path = tuple(prefix[1][:-2].split('::')) if prefix[1] else ()
        scope = u.scope_at(max(0,pos-1))
        hits = self.index.lookup(u,scope,pos,prefix=path)
        return [dict(label=name,kind=syms[0].kind,detail=syms[0].signature())
                for name,syms in hits.items() if name.startswith(prefix[2])][:300]

    def request(self,req):
        if self.local_modules and 'workspace' in req:
            config=req['workspace']
            self.local_modules.select(tuple(config.get(k,'') for k in ('buildDirectory','configuration','target')),config.get('root',''))
        if req.get('invalidate') and self.local_modules:self.local_modules.dirty=True
        inventory_changed=False
        if self.source_catalog and (req.get('invalidate') or monotonic()>=self.inventory_check):
            self.inventory_check=monotonic()+3
            files=project_sources()
            targets=project_targets()
            if (req.get('invalidate') or files!=self.module_files or targets!=self.targets
                    or self.source_catalog.inventory_changed()):
                self.module_files,self.targets=files,targets
                self.source_catalog=SourceCatalog(files,self.parser)
                self.rebind()
                inventory_changed=True
        for p in req.get('closed',()):
            self.close(p)
        for doc in req.get('files',()):
            self.change(doc['path'],doc['text'],doc['version'])
        k = key(req['path'])
        if self.versions.get(k)!=req['version']:
            raise ValueError('stale document')
        direct = req['op'] in ('definition','implementation','poll')
        changed=inventory_changed or bool(req.get('invalidate'))
        local = self.local_modules and self.local_modules.directories
        if not self.immutable and (self.catalogs or self.source_catalog or local or (self.local_modules and self.local_modules.dirty)) and (
                (direct and local) or monotonic()>=self.catalog_check):
            self.catalog_check = monotonic()+0.5
            if (catalogs_changed(self.catalogs) or (self.source_catalog and self.source_catalog.changed())
                    or (self.local_modules and self.local_modules.changed(direct)) or self.library_changed()):
                if self.local_modules:self.local_modules.dirty=True
                self.rebind()
                changed=True
        u = self.index.units[k]
        if self.local_modules and cpp_header_index.refine_annotations(self,u):
            self.rebind()
            changed=True
        if req['op']=='poll':
            for path in self.versions:
                unit=self.index.units[path]
                if (getattr(unit,'header_task',None) and unit.header_task.done() and not hasattr(unit,'header_links')):
                    cpp_header_index.table(self,unit)
                    changed=True
            return changed
        if self.branches and req['op'] in ('definition','implementation','hover','tokens','type','buildActivity','editorAst'):
            self.branches.prepare(self,u,req)
            result=cpp_live_branches.answer(u,req)
            if result is None:result=self._dispatch(u,req)
            if req['op']=='definition':return self.branches.follow(self,u,result)
            return result
        return self._dispatch(u,req)

    def _dispatch(self,u,req):
        if req['op'] in ('grammar','grammarEntries','editorAst','expandedAst'):
            try:
                if req['op']=='grammarEntries':
                    from cpp23_grammar import grammar
                    g = grammar()
                    return [dict(label=n,description=f'{g.sections[n]} · {len(rules)}')
                            for n,rules in g.rules.items()]
                bounds = req.get('range')
                a,b = 0,len(u.tree.text)
                if bounds:
                    a,b = (at_utf16(u.tree,bounds[key]['line'],bounds[key]['character'])
                           for key in ('start','end'))
                if req['op'] in ('editorAst','expandedAst'):
                    tree = u.tree if req['op']=='editorAst' else self.parser.parse_source(u.tree.text,u.tree.path,recover=True)
                    root = min((n for n in tree.root.walk() if n.start<=a and n.end>=b),
                               key=lambda n:n.end-n.start,default=tree.root) if bounds else tree.root
                    return tree.dump(root)
                return u.tree.production(req.get('production','translation-unit'),a,b,
                                         alternative=req.get('alternative')).dump()
            except (OSError,ValueError,ParseError) as exc:
                return dict(grammarError=str(exc))
        if req['op']=='outline':
            return outline(self.index,u)
        if req['op']=='tokens':
            return semantic_tokens(self.bind,u,self)
        pos = at_utf16(u.tree,req['line'],req['character'])
        if req['op']=='definition':
            include=cpp_header_index.include_at(u,pos)
            if include is not None:return include
        if req['op']=='implementation':
            # The consumer may build only an installed interface. Use the
            # declaration resolved by Clang before retrying call-site lookup.
            if req.get('nativeDeclarations'):
                bodies = self.function_links.implementations(req['nativeDeclarations'])
                if bodies:
                    return bodies
            start,_ = word_at(u.tree.text,pos)
            symbol = u.declarations.get(start)
            if symbol and symbol.kind=='function':
                return ([] if symbol.node.kind=='FunctionDefinition'
                        else self.function_links.counterparts(symbol))
            hits = self.request(dict(op='definition',path=req['path'],version=req['version'],
                                     line=req['line'],character=req['character']))
            return self.function_links.implementations(hits or ())
        if req['op']=='complete':
            return self.completion(u,pos)
        if req['op'] in ('definition','hover','type'):
            start,end = word_at(u.tree.text,pos)
            word = u.tree.text[start:end]
            if req['op']=='definition':
                ctor=cpp_constructors.lookup(self,u,u.declarations.get(start))
                if ctor:return [ctor]
                headers = cpp_std_headers.lookup(self,u,start,word)
                if headers is not None:
                    return headers
            bound = self.compiler.resolve(self.index.units.values(),u,start,word)
            if bound:
                destinations,result_type = bound
                if req['op']=='definition':
                    return destinations
                if result_type:
                    if req['op']=='type':
                        return result_type
                    return dict(text=word+'(…)\n// '+result_type,range=span(u.tree,start,end))
            if (req['op']=='definition' and self.local_modules and not u.module and not u.imports
                    and word.isidentifier() and cpp_header_index.eligible(u)):
                # A bound token at this physical use outranks lexical name matches.
                hit=cpp_header_index.lookup(self,u,start,word)
                if hit:return [hit[0]]
            if req['op']=='type':
                for n in u.node_at(start):
                    if n.kind in ('NameId','SimpleTemplateId') and name_start(n)==start:
                        call = n.parent.parent
                        if n.parent.role=='baseExpression' and call and call.kind=='CallExpression':
                            try:
                                return self.bind.display(self.bind.expression(u,call))
                            except UNKNOWN:
                                return None
                return None
        try:
            if req['op'] in ('references','usages'):
                return cpp_navigation.references(self,u,pos,req['op']=='references')
            if req['op']=='definition':
                # A declaration pointing to itself makes VS Code fall back to
                # references. Keep ordinary resolution stable for callers/hover.
                symbol = u.declarations.get(word_at(u.tree.text,pos)[0])
                if symbol and symbol.kind in ('namespace','forward','capture'):
                    if self.saved:
                        alternate = self.saved.lookup(self,u,start,word)
                        if alternate:
                            return alternate
                    if symbol.kind=='capture':
                        return []
                    expected = 'class' if symbol.kind=='forward' else 'namespace'
                    alternatives = self.index.lookup(u,u.global_scope,len(u.tree.text),word,symbol.scope.path,True)
                    sources = [s.location() for s in alternatives if s is not symbol and s.kind==expected]
                    return sources[:1] or self.function_links.complete_class(symbol)
                if symbol and symbol.kind=='function':
                    other = self.function_links.navigate(symbol)
                    if other or not self.saved:
                        return other
                    return self.saved.lookup(self,u,start,word)
                if not symbol and self.saved and u.tree.text[max(0,start-12):start].rstrip().endswith(('.','->')):
                    # A compiler-selected specialization can have a different
                    # owner than the primary template available from the IFC.
                    bound = self.saved.lookup(self,u,start,word)
                    if len(bound)==1 and 'expansion' not in bound[0]:
                        return bound
            locations,content,a,b = self.resolve(u,pos,req['op']=='hover')
        except UNKNOWN:
            if req['op']!='definition':
                return None if req['op']=='hover' else []
            locations,a = [],word_at(u.tree.text,pos)[0]
        if req['op']=='definition':
            if not locations and u.imports and not cpp_navigation.module_at(u,start):
                stop = u.tree.text.find('\n',start)
                line = u.tree.text[u.tree.text.rfind('\n',0,start)+1:stop if stop>=0 else None]
                inactive = re.fullmatch(r'\s*(?:export\s+)?import\s+([\w.:]+)\s*;\s*(?://.*)?',line)
                if inactive and word in inactive[1].split('.'):
                    return cpp_navigation.definition(self,inactive[1],u)
            if len(locations)!=1 and self.saved and not cpp_navigation.module_at(u,start):
                link = self.saved.lookup(self,u,start,word)
                candidates = {cpp_navigation.identity(hit) for hit in locations}
                if link and (not locations or len(link)==1 and not link[0].get('expansion') or
                             all(cpp_navigation.identity(hit) in candidates for hit in link)):
                    return link
                if not locations:
                    if any(first<u.tree.location(start)['line']<last
                           for first,last in self.saved.inactive.get(u,())):
                        locations = cpp_inactive.lookup(self,u,start)
                if not locations:
                    locations = cpp_saved_links.library_alias(self,u,start,word)
            if not locations:
                locations = cpp_navigation.macro_parameter(u,start,word)
            if not locations and self.library:
                locations = self.bind.namespace_target(u,start,word)
                if not locations and 'std' in u.imports:
                    locations = cpp_saved_links.library_alias(self,u,start,word)
            if not locations and self.saved:
                locations = cpp_dependent_links.macro_argument(self,u,start,word)
            if not locations and self.saved and word.isupper():
                locations = cpp_saved_links.configured_macro(u,word)
            if not locations and word and not u.tree.text[max(0,start-12):start].rstrip().endswith(('::','.','->')):
                locations = cpp_navigation.introduced_name(self.index,u,start,word)
            if not locations and word and cpp_header_index.eligible(u):
                entry=cpp_header_index.lookup(self,u,start,word)
                if entry:return [entry[0]]
            if len(locations)!=1 and not u.module and not u.imports:
                locations = cpp_source_links.lookup(self,u,a) or locations
            if not locations and self.saved:
                locations = self.saved.fallback(self,u,start,word)
            if not locations:
                locations = cpp_dependent_links.dependent_candidates(self,u,start,word)
            if not locations and self.local_modules and getattr(u,'source_index',None):
                from cpp_source_conditions import alternatives
                locations=alternatives(self,u,start,word)
            if len(locations)!=1 and self.local_modules and u.imports:
                locations = cpp_module_events.lookup(self,u,start,word,locations) or locations
            return cpp_std_headers.declarations_only(self,u,locations) or cpp_std_headers.contract(self,u,start,word)
        if req['op']=='hover' and not content and word and cpp_header_index.eligible(u):
            entry=cpp_header_index.lookup(self,u,start,word)
            if entry:return dict(text=entry[1] or word,range=span(u.tree,start,end))
        if req['op']=='hover' and self.saved and not content:
            candidates = cpp_dependent_links.dependent_candidates(self,u,start,word)
            if candidates:
                return dict(text=word+'\n// 当前泛型 lambda 未找到实例化记录。F12 列出同文件相同 lambda 写法中已验证的候选成员。',
                            range=span(u.tree,start,end))
        if req['op']=='hover' and content:
            return dict(text=content,range=span(u.tree,a,b))


def main():
    mode = sys.argv[1] if len(sys.argv)>1 else ''
    with Parser() as parser:
        project = Project(parser,mode)
        for raw in sys.stdin.buffer:
            req = {}
            try:
                req = json.loads(raw)
                result = dict(value=project.request(req))
            except Exception as exc:
                traceback.print_exc(file=sys.stderr)
                result = dict(error=str(exc))
            result['id'] = req.get('id')
            print(json.dumps(result,ensure_ascii=False),flush=True)


if __name__=='__main__':
    main()
