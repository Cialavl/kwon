"""Identifier references use definition identities, including module interfaces."""
from functools import lru_cache
import json
import os
from pathlib import Path
import re

from cpp23_syntax import LEX
from cpp_ast import ParseError
from cpp_functions import same_signature, signature
from cpp_symbols import Unit, ancestry, at_utf16, child, span


def path_key(path):
    return str(Path(path).absolute()).casefold()


MODULE_LINE = re.compile(r'(?m)^[ \t]*(?:(export)\s+)?(module|import)[ \t]+'
                         r'((?:\w+\.)*\w+(?::[\w.]+)?|:\w+(?:\.\w+)*)[ \t]*;')


@lru_cache(maxsize=2048)
def file_modules(path,stamp):
    source = path.read_text(encoding='utf-8-sig')
    candidates = list(MODULE_LINE.finditer(source))
    if not candidates:
        return ()
    # Exclude comments and raw strings. An open editor's AST always wins.
    end = candidates[-1].end()
    starts = set()
    for token in LEX.finditer(source):
        if token.start()>=end:
            break
        if token[0] in ('import','module'):
            starts.add(token.start())
    rows = []
    primary = ''
    for m in candidates:
        if m.start(2) not in starts:
            continue
        role = 'import' if m[2]=='import' else ('interface' if m[1] else 'implementation')
        target = dict(path=str(path),range=dict(start=position(source,m.start(3)),
                                                end=position(source,m.end(3))))
        name = m[3]
        if role!='import':
            primary = name.partition(':')[0]
        elif name.startswith(':'):
            if not primary:
                continue
            name = primary+name
        rows.append((name,role,target))
    return tuple(rows)


def disk_modules(project,interfaces=False):
    for path in project.module_files:
        if interfaces and path.suffix not in ('.cppm','.ixx'):
            continue
        if path_key(path) in project.index.units:
            continue
        try:
            for name,role,hit in file_modules(path,path.stat().st_mtime_ns):
                if role!='implementation':
                    yield name,role=='interface',hit
        except (OSError,UnicodeError):
            continue


def names(project,source=None):
    scope=project.index.local_scopes.get(source)
    options = {u.module for u in project.index.units.values() if u.module and
               project.index.local_scopes.get(u)==scope}
    if project.local_modules and scope in project.local_modules.directories:
        options.update(k for k,v in project.local_modules.directories[scope].names.items() if v)
    if project.bind.g:
        options.update(k for k in project.bind.g.units if '-' not in k)
    options.update(name for name,decl,_ in disk_modules(project,True) if decl)
    return sorted(options)


def position(text,offset):
    prefix = text[text.rfind('\n',0,offset)+1:offset]
    return dict(line=text.count('\n',0,offset),character=len(prefix.encode('utf-16-le'))//2)


@lru_cache(maxsize=512)
def interface_location(path,name,stamp):
    # Check the actual declaration. For instance a module named x.y may
    # have a file name that is unrelated to y.
    source = path.read_text(encoding='utf-8-sig')
    expected = re.findall(r'\w+|[.:]',name)
    tokens = (m for m in LEX.finditer(source) if not m[0].startswith(('//','/*')))
    for token in tokens:
        if token[0]!='module':
            continue
        first = next(tokens,None)
        if first is None or first[0]!=expected[0]:
            continue
        last = first
        for part in expected[1:]:
            last = next(tokens,None)
            if last is None or last[0]!=part:
                break
        else:
            end = next(tokens,None)
            if end and end[0]==';':
                return dict(path=str(path),range=dict(start=position(source,first.start()),
                                                       end=position(source,last.end())))


def module_range(node):
    name = child(node,'importName') or child(node,'moduleName')
    if name and node.kind=='ModuleDeclaration':
        partition=re.match(r'\s*:\s*[\w.]+',node.tree.text[name.end:node.end])
        if partition:return name.start,name.end+partition.end()
    return (name.start,name.end) if name else (node.start,node.end)


def introduced_name(index,u,start,word):
    """A named using-declaration is a valid destination for opaque imports."""
    scope = u.scope_at(start)
    visible = list(index.visible(u))
    while scope:
        result = []
        for unit in visible:
            sites = unit.using_sites.get((scope.path,word),())
            unnamed = scope.path+('@anonymous',)
            if unit is u and scope.path in u.unnamed:
                sites = [*sites,*unit.using_sites.get((unnamed,word),())]
            for owner,n,exported in sites:
                if unit is u:
                    if n.end>start or owner is not scope and owner.kind not in ('namespace','class'):
                        continue
                elif not exported or owner.kind not in ('namespace','global','class'):
                    continue
                target = child(n,'unqualifiedId')
                if target and target.name==word:
                    hits = index.resolve(unit,target)
                    if len(hits)==1 and hits[0].start!=target.start:
                        return [hits[0].location()]
                    result.append(dict(path=unit.path,range=span(unit.tree,target.start,target.start+len(word))))
        if result:
            return result
        scope = scope.parent
    return []


def macro_parameter(u,start,word):
    """A macro parameter belongs only to its own replacement list."""
    text = u.tree.text
    line = text.rfind('\n',0,start)+1
    while line and text.endswith(('\\\n','\\\r\n'),0,line):
        line = text.rfind('\n',0,line-1)+1
    if not text.startswith('#',line) and not text.startswith((' ','\t'),line):
        return []
    head = re.match(r'[ \t]*#[ \t]*define[ \t]+\w+\(([^)]*)\)',text[line:start])
    if head:
        for param in re.finditer(r'\w+|\.\.\.',head[1]):
            if param[0]==word or word=='__VA_ARGS__' and param[0]=='...':
                pos = line+head.start(1)+param.start()
                hit = dict(path=u.path,range=span(u.tree,pos,pos+len(param[0])))
                if param[0]=='...':
                    hit['expansion'] = '...'
                return [hit]
    return []


def modules(u):
    for n in u.tree.root.walk('ModuleDeclaration'):
        if u.module and child(n,'moduleName'):
            yield u.module,n,True
    for n in u.tree.root.walk('ModuleImportDeclaration'):
        name = child(n,'importName')
        if name:
            key = re.sub(r'\s+','',name.text)
            if key.startswith(':'):
                key = u.module.partition(':')[0]+key
            yield key,n,False


def module_at(u,offset):
    for name,n,declaration in u.module_sites:
        if n.start<=offset<n.end:
            return name,n,declaration


def definition(project,name,source=None):
    from ifc_bindings import UNKNOWN,original
    found = []
    scopes = project.index.local_scopes
    choices=getattr(source,'module_candidates',{}).get(name,())
    if choices:
        for p in choices:
            try:
                opened=project.index.units.get(path_key(p))
                if opened:
                    found.extend(dict(path=opened.path,range=span(opened.tree,*module_range(n)))
                                 for key,n,decl in opened.module_sites if key==name and decl)
                else:
                    hit=interface_location(p,name,p.stat().st_mtime_ns)
                    if hit:found.append(hit)
            except (OSError,UnicodeError):continue
        return found
    for unit in project.index.units.values():
        if source is not None and scopes.get(source)!=scopes.get(unit):
            continue
        for key,node,decl in unit.module_sites:
            if key==name and decl and 'export' in node.text.split('module',1)[0]:
                found.append(dict(path=unit.path,range=span(unit.tree,*module_range(node))))
    if found:
        return found
    graph = project.bind.g
    if graph:
        interface = graph.units.get(name.replace(':','-'))
        if interface:
            try:
                file = original(interface)
                if path_key(file) in project.index.units:
                    return []  # the editor may have renamed the interface
                result = interface_location(file,name,file.stat().st_mtime_ns)
                return [result] if result else []
            except (OSError,UnicodeError,*UNKNOWN):
                pass
    return [hit for module,decl,hit in disk_modules(project,True) if decl and module==name]


def identity(hit):
    path = path_key(hit['path'])
    if 'range' in hit:
        start = hit['range']['start']
        return path,start['line'],start['character']
    return path,hit['line'],hit['byte']


def module_owner(name):
    return name.partition(':')[0]


def global_cpp(symbol):
    return any(n.kind=='LinkageSpecification' and re.match(r'extern\s*"C\+\+"',n.text)
               for n in ancestry(symbol.node))


@lru_cache(maxsize=64)
def listed_sources(manifest,stamp):
    """Literal project-local source paths only. Never evaluate CMake."""
    root = manifest.parent.resolve()
    files = {}
    for line in manifest.read_text(encoding='utf-8-sig').splitlines():
        line = line.partition('#')[0]
        for match in re.finditer(r'(?:^|[\s(;])(?:"([^"]+)"|([^\s();"\x23]+))(?=$|[\s);])',line):
            text = match[1] or match[2]
            if not text.lower().endswith(('.cpp','.cc','.cxx','.ixx','.cppm')):
                continue
            relative = Path(text)
            if relative.anchor or '$' in text or '..' in relative.parts:
                continue
            candidate = (root/relative).resolve()
            if candidate.is_relative_to(root):
                files[candidate] = None
    return tuple(files)


@lru_cache(maxsize=1)
def source_roots():
    # Only the local extension's configuration can supply these paths.
    config = Path(__file__).with_name('source_roots.json')
    roots = json.loads(config.read_text(encoding='utf-8'))
    home = os.environ.get('USERPROFILE') or str(Path.home())
    return tuple((Path(sdk).resolve(),Path(src.replace('%USERPROFILE%', home)).resolve()) for sdk,src in roots.items())


def matching_interface(unit,units):
    """An installed interface can have a source checkout outside the workspace."""
    path = Path(unit.path)
    if path.suffix.lower() not in ('.cppm','.ixx','.ccm','.cxxm','.mpp'):
        return None
    try:
        path = path.resolve()
        for sdk,root in source_roots():
            if not path.is_relative_to(sdk):
                continue
            other = (root/path.relative_to(sdk)).resolve()
            if other==path or not other.is_relative_to(root):
                continue
            current = units.get(path_key(other))
            text = current.tree.text if current else other.read_text(encoding='utf-8-sig')
            if text.replace('\r\n','\n')==unit.tree.text.replace('\r\n','\n'):
                return other
    except (OSError,ValueError,UnicodeError):
        pass
    return None


def module_neighbors(path):
    # A partition and its implementation often live in different source
    # directories. Only use a project list that also owns the requesting file.
    try:
        resolved = path.resolve()
        for parent in resolved.parents:
            manifest = parent/'CMakeLists.txt'
            if not manifest.is_file():
                continue
            files = listed_sources(manifest,manifest.stat().st_mtime_ns)
            if resolved in files:
                yield from files
                break
        yield from (p for p in resolved.parent.iterdir()
                    if p.suffix.lower() in ('.cpp','.cc','.cxx','.ixx','.cppm'))
    except (OSError,UnicodeError):
        return


@lru_cache(maxsize=1024)
def source_names(path,stamp):
    return frozenset(re.findall(r'[^\W\d]\w*',path.read_text(encoding='utf-8-sig')))


class FunctionLinks:
    """Load closed counterparts on demand, without changing ordinary name lookup."""
    def __init__(self,project):
        self.project = project
        self.read = lru_cache(maxsize=8)(self._read)

    def _read(self,path,stamp):
        text = path.read_text(encoding='utf-8-sig')
        return Unit(self.project.parser.parse(text,path),path)

    def exposes(self,names,target,unit=None):
        if not target:
            return False
        if target in self.project.index.reachable(names,unit):
            return True
        catalog = getattr(self.project,'source_catalog',None)
        return bool(catalog and any(catalog.exposes(name,target) for name in names
                                    if not self.project.index.interface(unit,name)))

    def siblings(self,path):
        targets = getattr(self.project,'targets',{})
        if path not in targets:
            return ()
        return (other for other,target in targets.items() if target==targets[path] and
                other.suffix.lower() in ('.cpp','.cc','.cxx'))

    def imports(self,unit):
        names = tuple(unit.imports)
        if unit.module and any(decl and not n.attrs.get('exportLoc') for _,n,decl in unit.module_sites):
            names += (unit.module,)
        return names

    def on_disk(self,source,seen,external,identifier,*,counterpart=False):
        # Prefer siblings. A module can also have several differently named
        # implementation files in the project's source list.
        path = Path(source.path)
        for ext in ('.cpp','.cc','.cxx','.ixx','.cppm','.h','.hpp'):
            other = path.with_suffix(ext)
            key = path_key(other)
            if key in seen:
                continue
            seen.add(key)
            try:
                yield self.read(other,other.stat().st_mtime_ns)
            except (OSError,UnicodeError,ParseError):
                continue
        # Non-module counterparts outside the same basename are only eligible
        # when they belong to the same known build target (see matches below).
        if counterpart and not source.module and not getattr(self.project,'targets',{}).get(path):
            return
        files = self.search_files(source,path)
        for other in files:
            key = path_key(other)
            if key in seen:
                continue
            seen.add(key)
            try:
                stamp = other.stat().st_mtime_ns
                if identifier.isidentifier() and identifier not in source_names(other,stamp):
                    continue
                records = file_modules(other,stamp)
                if not source.module and any(role!='import' for _,role,_ in records):
                    continue
                if not source.module or any(
                        (role!='import' and module_owner(name)==module_owner(source.module))
                        or (external and ((role in ('import','implementation') and self.exposes((name,),source.module))
                                          or (role!='import' and self.exposes(source.imports,name,source))))
                        for name,role,_ in records):
                    yield self.read(other,stamp)
            except (OSError,UnicodeError,ParseError):
                continue

    def search_files(self,source,path):
        if not source.module:
            yield from self.siblings(path) or module_neighbors(path)
            return
        # A consumer's index can omit every implementation of an external
        # library. Search the project that actually owns the interface.
        if path in self.project.module_files:
            yield from self.project.module_files
            return
        members = getattr(source,'module_members',())
        yield from members
        checkout = matching_interface(source,self.project.index.units)
        # A declaration returned by clangd may be in a closed dependency.
        # Consult its own build target even if only the SDK copy is open.
        local = getattr(self.project,'local_modules',None)
        if local and (checkout or not members):
            interface = checkout or path
            target,_ = local.context(interface)
            if target.authoritative and interface in target.files:
                yield from target.files
        if checkout:
            yield from module_neighbors(checkout)
        if path.is_file():
            yield from module_neighbors(path)

    def implementations(self,hits):
        """Resolve call -> declaration -> body, also for a closed IFC target."""
        results = {}
        for hit in hits:
            path = Path(hit['path'])
            if path.suffix.lower() not in ('.cppm','.ixx','.ccm','.cxxm','.mpp',
                                           '.cpp','.cc','.cxx','.h','.hpp','.hxx','.hh','.inl'):
                continue
            try:
                unit = self.project.index.units.get(path_key(path))
                if unit is None:
                    unit = self.read(path,path.stat().st_mtime_ns)
                if 'range' in hit:
                    loc = hit['range']['start']
                    offset = at_utf16(unit.tree,loc['line'],loc['character'])
                else:
                    line = hit['line']
                    start = unit.tree.starts[line]
                    row = unit.tree.text[start:].partition('\n')[0]
                    prefix = row.encode('utf-8')[:hit['byte']].decode('utf-8')
                    offset = start+len(prefix)
                symbol = unit.declarations.get(offset)
                if not symbol or symbol.kind!='function' or hit.get('name',symbol.name)!=symbol.name:
                    continue
                found = ([symbol.location()] if symbol.node.kind=='FunctionDefinition'
                         else self.counterparts(symbol))
                for result in found:
                    results[identity(result)] = result
            except (OSError,ValueError,UnicodeError,IndexError,ParseError):
                continue
        return list(results.values())

    def navigate(self,symbol):
        hits = self.counterparts(symbol)
        if hits:
            return hits
        if symbol.scope.kind=='class' and symbol.scope.path[-1:]==(symbol.name,):
            # Prefer a separate implementation, then the declaring class.
            tag = child(symbol.scope.node,'unqualifiedId')
            if tag and tag.start in symbol.unit.declarations:
                return [symbol.unit.declarations[tag.start].location()]
        return []

    def complete_class(self,symbol):
        if not symbol.unit.module or symbol.kind!='forward':
            return []
        for unit in self.on_disk(symbol.unit,set(self.project.index.units),global_cpp(symbol),symbol.name):
            group = unit.table.get(symbol.scope.path,{}).get(symbol.name,())
            definitions = [s.location() for s in group if s.kind=='class']
            if definitions:
                return definitions
        return []

    def counterparts(self,symbol):
        definition = symbol.node.kind=='FunctionDefinition'
        if (definition and symbol.scope.kind=='class') or symbol.scope.kind in ('function','block'):
            return []
        expected = signature(symbol)
        if expected is None:
            return []
        source = symbol.unit
        external = not source.module or global_cpp(symbol)
        units = self.project.index.units
        targets = getattr(self.project,'targets',{})
        group = targets.get(Path(source.path))
        local = (not source.module and any(n.kind=='StaticSpecifier' for n in
                                            symbol.node.by_role('declSpecifierList')))

        def matches(unit):
            scopes = self.project.index.local_scopes
            if unit in scopes and source in scopes and scopes[unit]!=scopes[source]:
                return []
            candidates = unit.table.get(symbol.scope.path,{}).get(symbol.name,())
            if not candidates:
                return []
            # Partitions belong to the same named module. Across unrelated
            # named modules even identical template declarations are distinct.
            different = module_owner(unit.module)!=module_owner(source.module)
            if different and not (external and (
                    self.exposes(self.imports(source),unit.module,source)
                    or self.exposes(self.imports(unit),source.module,unit))):
                return []
            if not source.module and not unit.module and Path(unit.path).with_suffix('')!=Path(source.path).with_suffix(''):
                if not group or group!=targets.get(Path(unit.path)) or local:
                    return []
                candidates = [s for s in candidates if not any(n.kind=='StaticSpecifier'
                              for n in s.node.by_role('declSpecifierList'))]
            return [s.location() for s in candidates if s.kind=='function'
                    and (not different or not unit.module or global_cpp(s))
                    and (s.node.kind=='FunctionDefinition')!=definition and same_signature(symbol,expected,s)]

        if '@anonymous' in symbol.scope.path or local:
            return matches(source)
        hits = [hit for unit in units.values() for hit in matches(unit)]
        if hits:
            return hits
        for unit in self.on_disk(source,set(units),external,symbol.name,counterpart=True):
            hits = matches(unit)
            if hits:
                return hits
        return []


def references(project,u,pos,include):
    from ifc_bindings import UNKNOWN
    mod = module_at(u,pos)
    units = project.index.units.values()
    if mod:
        name = mod[0]
        rows = list(definition(project,name,u)) if include else []
        for unit in units:
            if project.index.local_scopes.get(u)!=project.index.local_scopes.get(unit):
                continue
            for key,node,decl in unit.module_sites:
                if key==name and not decl:
                    rows.append(dict(path=unit.path,range=span(unit.tree,*module_range(node))))
        rows.extend(hit for key,decl,hit in disk_modules(project) if not decl and key==name)
        return rows
    targets,_,begin,end = project.resolve(u,pos)
    if len(targets)!=1:
        return []
    target = targets[0]
    wanted = {identity(target)}
    match = re.match(r'\w+',u.tree.text[begin:end])
    if not match:
        return []
    spelling = match[0]
    result = [target] if include else []
    owner = project.index.units.get(path_key(target['path']))
    if owner and 'range' in target:
        start = target['range']['start']
        symbol = owner.declarations.get(at_utf16(owner.tree,start['line'],start['character']))
        if symbol and symbol.kind=='function':
            for hit in project.function_links.counterparts(symbol):
                wanted.add(identity(hit))
                if include:
                    result.append(hit)
    for unit in units:
        for offset in unit.occurrences.get(spelling,()):
            if offset in unit.declarations:
                continue
            try:
                refs = project.resolve(unit,offset)[0]
            except UNKNOWN:
                continue
            if len(refs)==1 and identity(refs[0]) in wanted:
                result.append(dict(path=unit.path,range=span(unit.tree,offset,offset+len(spelling))))
    return result
