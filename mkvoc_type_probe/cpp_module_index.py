"""Load only the indexed syntax trees reachable from open module consumers."""
from functools import lru_cache
import json
from pathlib import Path

from cpp_ast import ParseError,Tree
from cpp_clang_build import FORMAT,contents,stamp,storage
from cpp_environment import Environment
from cpp_navigation import file_modules,path_key
from cpp_symbols import Unit
from cpp_live_workspace import LocalModules
from cpp_build_context import revision


INTERFACE_EXTENSIONS = frozenset(('.ixx','.cppm','.mpp','.ccm','.cxxm'))


class SourceCatalog:
    """Interface discovery for build manifests without a Clang index."""
    def __init__(self,files,parser):
        self.files = tuple(p for p in files if p.suffix.lower() in INTERFACE_EXTENSIONS)
        self.parser = parser
        self.providers = None
        self.watched = {}
        self.load = lru_cache(maxsize=320)(self._load)
        self.inventory={p:revision(p) for p in self.files}

    def inventory_changed(self):
        return any(revision(p)!=v for p,v in self.inventory.items())

    def _load(self,path,revision):
        return Unit(self.parser.parse(path.read_text(encoding='utf-8-sig'),path),path)

    def discover(self):
        providers = {}
        self.exports = {}
        self.transitive = {}
        for path in self.files:
            try:
                records = file_modules(path,stamp(path))
                for name,role,_ in records:
                    if role=='interface' or (role=='implementation' and ':' in name):
                        providers[name] = path if name not in providers else None
                        lines = path.read_text(encoding='utf-8-sig').split('\n')
                        self.exports[name] = [child for child,op,at in records if op=='import' and
                                              lines[at['range']['start']['line']].lstrip().startswith('export')]
            except (OSError,UnicodeError):
                continue
        self.providers = providers

    def exposes(self,name,wanted):
        if self.providers is None:
            self.discover()
        if name not in self.transitive:
            seen = set()
            pending = [name]
            while pending:
                item = pending.pop()
                if item in seen:
                    continue
                seen.add(item)
                if self.providers.get(item):
                    pending.extend(self.exports.get(item,()))
            self.transitive[name] = seen
        return wanted in self.transitive[name]

    def bind(self,opened):
        self.watched = {}
        if not opened:
            return {}
        if self.providers is None:
            self.discover()
        providers = dict(self.providers)
        for unit in opened.values():
            for name,p in tuple(providers.items()):
                if p==Path(unit.path) and name!=unit.module:
                    del providers[name]
            if unit.module and any(decl and n.attrs.get('exportLoc') for _,n,decl in unit.module_sites):
                providers[unit.module] = Path(unit.path)
        pending = list(opened.values())
        result = {}
        seen = set()
        while pending:
            u = pending.pop()
            names = set(u.imports)
            if u.module and ':' not in u.module:
                names.add(u.module)
            for name in sorted(names):
                if name in seen:
                    continue
                seen.add(name)
                path = providers.get(name)
                if not path or path_key(path) in opened:
                    continue
                try:
                    self.watched[path] = stamp(path)
                    unit = self.load(path,self.watched[path])
                except (OSError,UnicodeError,ParseError):
                    continue
                result[path_key(path)] = unit
                pending.append(unit)
        return result

    def changed(self):
        try:
            if all(stamp(p)==old for p,old in self.watched.items()):
                return False
        except OSError:
            pass
        self.providers = None
        return True


class Catalog:
    def __init__(self,db,manifest):
        self.directory = manifest.parent
        record = json.loads(manifest.read_bytes())
        if record['version']!=FORMAT or tuple(record['config'])!=stamp(db):
            raise ValueError('Stale compilation database')
        graph = json.loads((self.directory/record['graph']).read_bytes())
        self.nodes = graph['nodes']
        self.roots = {path_key(self.nodes[i]['file']):i for i in graph['roots']}
        self.root_ids = set(self.roots.values())
        self.contexts = graph['contexts']
        self.watched = {}
        self.providers = {}
        self.members = {}
        for i in self.roots.values():
            row = self.nodes[i]
            name = row['module']
            if name:
                self.members.setdefault(name.partition(':')[0],[]).append(Path(row['file']))
                if (row['interface'] or ':' in name) and name not in graph['duplicateModules']:
                    self.providers[name] = i
        self.order = [i for level in graph['levels'] for group in level for i in group
                      if i in self.root_ids]
        self.load = lru_cache(maxsize=128)(self._load)

    def _load(self,i,current,parser):
        row = self.nodes[i]
        path = Path(row['file'])
        text = path.read_text(encoding='utf-8-sig')
        config = self.contexts[row['profile']]
        profile = Environment(**{**config,'includes':tuple(map(Path,config['includes']))})
        unit = None
        if current==tuple(row['stamp']):
            try:
                raw = json.loads((self.directory/row['syntax']).read_bytes())
                if raw['digest']==contents(text.encode('utf8')):
                    unit = Unit(Tree(str(path),text,raw),path)
            except (KeyError,ValueError,TypeError,IndexError,OSError):
                pass
        if unit is None:
            unit = Unit(parser.parse(text,path,profile),path)
        unit.compile_profile=profile
        return unit

    def bind(self,opened,parser):
        # Resolve direct imports against the live AST. An unsaved import can
        # add a dependency that wasn't present when the graph was published.
        todo = [(self.roots[k],u) for k,u in opened.items()
                if k in self.roots and (u.module or u.imports)]
        self.watched = {}
        loaded,includes = {},{}
        while todo:
            i,unit = todo.pop()
            if i in loaded:
                continue
            row = self.nodes[i]
            k = path_key(row['file'])
            if unit is None:
                unit = opened.get(k)
                if unit is None:
                    try:
                        path = Path(row['file'])
                        self.watched[path] = stamp(path)
                        unit = self.load(i,self.watched[path],parser)
                    except (OSError,UnicodeError,ParseError):
                        continue
            loaded[i] = unit
            if i not in self.root_ids:
                continue
            names = set(unit.imports)
            if unit.module:
                unit.module_members = self.members.get(unit.module.partition(':')[0],())
                if not row['interface'] and ':' not in unit.module:
                    names.add(unit.module)
            todo.extend((self.providers[name],None) for name in names if name in self.providers)
            # Include visibility is local to this translation unit. Even
            # re-exported modules must not expose their private headers.
            header_units = set()
            for spelling,j in row.get('headerUnits',{}).items():
                if spelling in unit.imports:
                    header_units.add(j)
            includes[i] = []
            pending,seen = [i],{i}
            while pending:
                parent = pending.pop()
                for j,kind in self.nodes[parent]['edges']:
                    if kind=='include' and j not in seen and 'syntax' in self.nodes[j]:
                        if parent in header_units:
                            header_units.add(j)
                        seen.add(j)
                        pending.append(j)
                        if j in header_units or Path(self.nodes[j]['file']) in unit.tree.headers:
                            includes[i].append(j)
                            todo.append((j,None))
        # Install providers in SCC order. The index rebinds once after the
        # complete set is available, so cycles never wait on each other.
        result = {}
        for i in self.order:
            if i not in includes:
                continue
            unit = loaded[i]
            unit.included = tuple(loaded[j] for j in includes[i] if j in loaded)
            result[path_key(unit.path)] = unit
        return result


def indexed_modules(compiler,opened,parser,catalogs):
    databases = set()
    for u in opened.values():
        if u.module or u.imports:
            db = compiler.find(Path(u.path))
            if db:
                databases.add(db)
    result = {}
    for db in set(catalogs)-databases:
        del catalogs[db]
    for db in sorted(databases):
        try:
            manifest = storage(db)/'manifest.json'
            generation = stamp(manifest),stamp(db)
            if db not in catalogs or generation!=catalogs[db][0]:
                catalogs[db] = generation,Catalog(db,manifest)
            index = catalogs[db][1]
            result.update(index.bind(opened,parser))
        except (OSError,KeyError,IndexError,ValueError,TypeError):
            catalogs.pop(db,None)
            continue
    return {k:u for k,u in result.items() if k not in opened}


def catalogs_changed(catalogs):
    for db,(generation,index) in catalogs.items():
        try:
            if generation!=(stamp(storage(db)/'manifest.json'),stamp(db)):
                return True
            if any(stamp(p)!=previous for p,previous in index.watched.items()):
                return True
        except OSError:
            return True
    return False
