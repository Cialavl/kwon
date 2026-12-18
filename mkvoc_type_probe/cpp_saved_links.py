"""Read source-checked supplemental definition links for saved Ninja inputs."""
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import re
from time import monotonic

from cpp_environment import SNAPSHOT,VOC
from cpp_navigation import path_key
from cpp_symbols import child,position
from ifc_bindings import original,UNKNOWN


def location(path,line,column,word):
    start = dict(line=line,character=column)
    end = dict(line=line,character=column+len(word.encode('utf-16-le'))//2)
    return dict(path=str(path),range=dict(start=start,end=end))


@lru_cache(maxsize=1)
def _external(file,revision):
    data = json.loads(file.read_bytes())
    return {Path(path):(ns,size,{(l,c,w):kind for l,c,w,kind in entries})
            for path,(ns,size,entries) in data.items()}


def external_kinds():
    # Inputs are checked in SavedLinks.load. Recheck the header stamp for
    # the side table as it can have been generated at a different time.
    file = SNAPSHOT/'voc-f12/external-kinds.json'
    try:
        return _external(file,file.stat().st_mtime_ns)
    except (OSError,TypeError,ValueError,KeyError):
        return {}


@lru_cache(maxsize=24)
def read(file,revision):
    doc = json.loads(file.read_bytes())
    paths = [(Path(p),ns,size) for p,ns,size in doc['inputs']]
    links = {}
    for line,col,word,i,at,char,*macro in doc['rows']:
        hit = (paths[i][0],at,char,macro[0] if macro else None)
        group = links.setdefault((line,col,word),[])
        if hit not in group:
            group.append(hit)
    if 'recovery_sites' in doc:
        # Do not expose tentative sites as declarations, types or references.
        return doc['digest'],paths,links,[],[],frozenset(map(tuple,doc['recovery_sites']))
    return doc['digest'],paths,links,doc.get('inactive',[]),doc.get('roles',[]),doc.get('pch')


@lru_cache(maxsize=1)
def definition_table(file,revision):
    result = {}
    for src,line,col,name,dest,row,char,usr,profiles in json.loads(file.read_bytes()):
        if not usr or not name.isidentifier():
            continue
        key = Path(src[0]),line,col,name
        result[key] = (tuple(src[1:]),Path(dest[0]),tuple(dest[1:]),row,char,profiles)
    return result


def visible_definitions(project,inputs,profile):
    """Upgrade only exact, current forward declarations to matching bodies."""
    file = SNAPSHOT/'voc-f12/type-definitions.json'
    try:
        table = definition_table(file,file.stat().st_mtime_ns)
    except (OSError,TypeError,ValueError,KeyError,IndexError):
        return {}
    stamps = {p:(ns,size) for p,ns,size in inputs}
    result = {}
    for key,(old,target,stamp,line,col,profiles) in table.items():
        if stamps.get(key[0])!=old or (profile not in profiles and target not in stamps):
            continue
        if not target.is_absolute() or target.drive.startswith('\\\\'):
            continue
        try:
            st = target.stat()
            if (st.st_mtime_ns,st.st_size)!=stamp:
                continue
            k = path_key(target)
            if k in project.versions and target not in stamps:
                current = project.index.units[k].tree.text.replace('\r\n','\n')
                if current!=target.read_text(encoding='utf-8-sig'):
                    continue
            result[key] = target,line,col
        except (OSError,UnicodeError):
            continue
    return result


class SavedLinks:
    def __init__(self):
        self.tables = {}
        self.supplement = {}
        self.inactive = {}
        self.roles = {}
        self.definitions = {}

    def reset(self):
        self.tables.clear()
        self.supplement.clear()
        self.inactive.clear()
        self.roles.clear()
        self.definitions.clear()

    def checked(self,project,u,group):
        path = Path(u.path)
        if not path.is_relative_to(VOC/'code'):
            return {}
        file = SNAPSHOT/'voc-f12'/group/(path.relative_to(VOC/'code').as_posix()+'.json')
        try:
            digest,inputs,links,inactive,roles,profile = read(file,file.stat().st_mtime_ns)
            text = u.tree.text.replace('\r\n','\n')
            if not inputs or inputs[0][0]!=path or sha256(text.encode()).hexdigest()!=digest:
                return {}
            for p,ns,size in inputs:
                if not p.is_absolute() or p.drive.startswith('\\\\'):
                    return {}
                st = p.stat()
                if (st.st_mtime_ns,st.st_size)!=(ns,size):
                    return {}
                key = path_key(p)
                if key in project.versions and p!=path:
                    current = project.index.units[key].tree.text.replace('\r\n','\n')
                    if current!=p.read_text(encoding='utf-8-sig'):
                        return {}
            if group=='supplement':
                return links,profile
            if group=='bindings':
                self.inactive[u] = inactive
                self.definitions[u] = visible_definitions(project,inputs,profile)
            elif roles:
                for line,col,word,kind in roles:
                    if (line,col,word) in links and (group!='posix' or
                            any(a<line+1<b for a,b in self.inactive.get(u,()))):
                        self.roles.setdefault(u,{})[line,col,word] = kind
            return links
        except (OSError,ValueError,TypeError,KeyError,IndexError):
            return {}

    def load(self,project,u):
        self.inactive.pop(u,None)
        self.roles.pop(u,None)
        self.definitions.pop(u,None)
        links = self.checked(project,u,'bindings')
        # An overload expression can enumerate every declaration at the
        # pattern site. Replace only that exact set with concrete bindings
        # from its unchanged consumers. Never guess between specializations.
        if any(len(group)>1 for group in links.values()):
            resolved = self.checked(project,u,'overloads')
            replacements = {site:hits for site,hits in resolved.items()
                            if hits and set(hits)<set(links.get(site,()))}
            if replacements:
                links = {**links,**replacements}
        instances = self.checked(project,u,'instantiated')
        if instances:
            links = {**instances,**links}
        extra = self.checked(project,u,'specializations')
        if extra:
            links = {**extra,**links}
        ranges = self.inactive.get(u,())
        if ranges:
            posix = self.checked(project,u,'posix')
            if posix:
                links = {**links,**{k:v for k,v in posix.items()
                                    if any(a<k[0]+1<b for a,b in ranges)}}
        return links

    def table(self,project,u):
        now = monotonic()
        if u not in self.tables or self.tables[u][0]<=now:
            self.tables[u] = now+1,self.load(project,u)
        return self.tables[u][1]

    def fallback(self,project,u,start,word):
        now = monotonic()
        if u not in self.supplement or self.supplement[u][0]<=now:
            data = self.checked(project,u,'supplement')
            self.supplement[u] = now+1,data or ({},frozenset())
        links,inferred = self.supplement[u][1]
        pos = position(u.tree,start)
        key = pos['line'],pos['character'],word
        hits = links.get(key,())
        if len(hits)!=1:
            return []
        p,line,col,macro = hits[0]
        if macro or (p,line,col)==(Path(u.path),*key[:2]):
            return []
        dest = location(p,line,col,word)
        dest['origin'] = 'inferred-recovery' if key in inferred else 'compiler-context'
        return filter_arity(project,u,start,word,[dest])

    def complete(self,project,u,symbols):
        self.table(project,u)
        mapping = self.definitions.get(u,{})
        targets = set()
        for s in symbols:
            pos = position(s.unit.tree,s.start)
            target = mapping.get((Path(s.unit.path),pos['line'],pos['character'],s.name))
            if not target:
                return []
            targets.add(target)
        return [location(*targets.pop(),symbols[0].name)] if len(targets)==1 else []

    def lookup(self,project,u,start,word):
        pos = position(u.tree,start)
        hits = self.table(project,u).get((pos['line'],pos['character'],word),())
        result = []
        for hit in hits:
            site = hit[:3]
            if not hit[3]:
                site = self.definitions.get(u,{}).get((*site,word),site)
            dest = location(*site,hit[3] or word)
            if hit[3]:
                dest['expansion'] = hit[3]
            if dest not in result:
                result.append(dest)
        return filter_arity(project,u,start,word,result)


def literal_compatible(arg,parameter):
    if arg.kind!='StringLiteralExpression':
        return True
    # No implicit conversion of a string literal to a FILE handle, mutable
    # stream reference, or locale. A format string must have matching width.
    if parameter in ('FILE*','const FILE*','const std::locale&'):
        return False
    if parameter.startswith('std::basic_ostream<') and parameter.endswith('&'):
        return False
    if parameter.startswith('const std::format_string<'):
        return not arg.text.startswith(('L"','LR"'))
    if parameter.startswith('const std::wformat_string<'):
        return not arg.text.startswith(('"','R"'))
    return True


def filter_arity(project,u,start,word,locations):
    if len(locations)<2 or not project.bind.g or 'std' not in project.bind.g.units:
        return locations
    if not re.search(r'\bstd\s*::\s*$',u.tree.text[max(0,start-25):start]):
        return locations
    call = next((node for node in u.node_at(start) if node.kind=='CallExpression' and
                 child(node,'baseExpression') and child(node,'baseExpression').end>start),None)
    if not call:
        return locations
    args = call.by_role('expressionList')
    if any(a.kind=='PackExpansionExpression' for a in args):
        return locations
    graph = project.bind.g
    known,viable = set(),set()
    scalar = None
    if len(args)==1 and args[0].kind in ('IdExpression','UnaryExpression'):
        from cpp_flow import Flow,raw
        try:
            expr = args[0]
            if expr.kind=='UnaryExpression' and expr.text.startswith(('++','--')):
                expr = expr.one('expression')
            actual = raw(Flow(project.bind).expr(u,expr,{}))
            if getattr(actual,'head',None) in ('int','float','double','unsigned long long'):
                scalar = actual
        except UNKNOWN:
            pass
    exact = set()
    for ref in standard_declarations(project.bind).get('std::'+word,()):
        if ref[1]&31!=15:
            continue
        try:
            site = project.bind.location(ref)
            key = Path(site['path']),site['line'],site['byte']
            params = list(graph.chart('std',graph.row(ref)[5]))
            pack = bool(params and graph.ty('std',graph.row(params[-1])[3]).head=='...')
            minimum = sum(not graph.row(p)[5] for p in (params[:-1] if pack else params))
            arity = minimum<=len(args) and (pack or len(args)<=len(params))
            first = graph.ty('std',graph.row(params[0])[3]) if arity and params and args else None
            if first and args[0].kind=='StringLiteralExpression':
                arity = literal_compatible(args[0],project.bind.display(first))
            known.add(key)
            if arity:
                viable.add(key)
                if scalar is not None and first==scalar and len(params)==1:
                    exact.add(key)
        except UNKNOWN:
            continue
    if len(exact)==1:
        viable = exact
    def possible(hit):
        start = hit['range']['start']
        key = Path(hit['path']),start['line'],start['character']
        return key not in known or key in viable
    return [hit for hit in locations if possible(hit)] or locations


@lru_cache(maxsize=12)
def standard_aliases(include):
    # C compatibility names are often imports via a using-declaration, with
    # no useful IFC location. Use the SDK's own declarations, not a line map.
    result = {}
    for header in ('cstddef','cstdint','cstdio','cstdlib','cstring','cmath','cwchar','ctime'):
        file = include/header
        if not file.is_file():
            continue
        for i,row in enumerate(file.read_text(encoding='utf-8-sig').splitlines()):
            m = re.match(r'^\s*(?:_EXPORT_STD\s+)?using\s+(?:_CSTD\s+|::)(\w+)\s*;',row)
            if m:
                result.setdefault(m[1],location(file,i,m.start(1),m[1]))
    file = include/'yvals_core.h'
    if file.is_file():
        for i,row in enumerate(file.read_text(encoding='utf-8-sig').splitlines()):
            if re.match(r'^\s*namespace std\s*\{',row):
                result['std'] = location(file,i,row.index('std'),'std')
                break
    return result


@lru_cache(maxsize=2)
def standard_declarations(binding):
    # In particular, ranges algorithms are named objects, not functions.
    graph = binding.g
    # MSVC decl.scope stores the inline-namespace trait in its scope flags.
    # Strip only marked components, e.g. the C++23 formatter namespace.
    inline = {graph.name(('std',i<<5|6),True) for i,d in graph.rows('std','decl.scope')
              if d[0] and not d[0]&7 and d[3]&63==1 and d[8]&0x02000000}
    rows = {}
    for name,tag in [('variable',2),('function',15),('scope',6),('template',10),('alias',8)]:
        for i,decl in graph.rows('std','decl.'+name):
            if not decl[0] or not decl[1] or tag!=8 and decl[0]&7:
                continue
            ref = 'std',i<<5|tag
            try:
                full = graph.name(ref,True)
                if tag==2 and decl[4]:
                    full = graph.name(graph.ref('std',decl[4]),True)+'::'+full
                if full.startswith('std::') and full.count('::')>1:
                    parts = full.split('::')
                    full = '::'.join(p for j,p in enumerate(parts)
                                     if j==len(parts)-1 or '::'.join(parts[:j+1]) not in inline)
                if full.startswith('std::') and '::_' not in full:
                    rows.setdefault(full,[]).append(ref)
            except UNKNOWN:
                continue
    return rows


@lru_cache(maxsize=128)
def header(file,stamp):
    return file.read_text(encoding='utf-8-sig',errors='replace').splitlines()


@lru_cache(maxsize=512)
def standard_targets(binding,full):
    word = full.rsplit('::',1)[1]
    result = {}
    for ref in standard_declarations(binding).get(full,()):
        try:
            loc = binding.location(ref)
            file = Path(loc['path'])
            row = header(file,file.stat().st_mtime_ns)[loc['line']]
            data = row.encode('utf-8')
            offset = loc['byte']
            if data.startswith(word.encode(),offset):
                col = len(data[:offset].decode().encode('utf-16-le'))//2
                result[file,loc['line'],col] = location(file,loc['line'],col,word)
        except (OSError,*UNKNOWN):
            continue
    return list(result.values())


def library_alias(project,u,start,word):
    if not project.bind.g or 'std' not in project.bind.g.units:
        return []
    text = u.tree.text
    prefix = re.search(r'\bstd\s*::\s*(?:\w+\s*::\s*)*$',text[max(0,start-96):start])
    if not prefix and not (word=='std' and text[start+3:start+5]=='::'):
        return []
    file = original(project.bind.g.units['std'])
    scope = re.sub(r'\s+','',prefix[0]) if prefix else ''
    if scope in ('std::',''):
        hit = standard_aliases(file.parent.parent/'include').get(word)
        if hit:
            if scope and not project.saved:
                # Follow a checked C compatibility using-declaration to the
                # unique global typedef when the IFC exports its location.
                aliases = project.bind.imported_types('std').get(word,())
                if len(aliases)==1 and aliases[0][1]&31==8:
                    site = project.bind.location(aliases[0])
                    path = Path(site['path'])
                    try:
                        row = header(path,path.stat().st_mtime_ns)[site['line']].encode()
                        if re.match(re.escape(word.encode())+rb'\b',row[site['byte']:]):
                            return [site]
                    except (OSError,IndexError):
                        pass
            return [hit]
    return filter_arity(project,u,start,word,standard_targets(project.bind,scope+word)) if scope else []


@lru_cache(maxsize=2)
def build_definitions(file,stamp):
    result = {}
    owner = None
    for i,line in enumerate(file.read_text(encoding='utf-8-sig',errors='replace').splitlines()):
        if line.startswith('build '):
            obj = re.match(r'build .*?\.obj: CXX_COMPILER\S* (.+?) (?:\||$)',line)
            owner = Path(obj[1].replace('$:',':').replace('$ ',' ')) if obj else None
        elif owner and line.startswith('  DEFINES = '):
            for token in re.finditer(r'(?:^|\s)[-/]D(\w+)(?==|\s|$)',line):
                col = len(line[:token.start(1)].encode('utf-16-le'))//2
                result[owner,token[1]] = location(file,i,col,token[1])
    return result


def configured_macro(u,word):
    from cpp_environment import environment
    profile = environment(Path(u.path))
    if not any(flag.partition('=')[0]=='/D'+word for flag in profile.flags):
        return []
    build = Path(profile.build)
    if build.name=='build.ninja' and build.is_file():
        hit = build_definitions(build,build.stat().st_mtime_ns).get((Path(u.path),word))
        if hit:
            return [hit]
    return []
