"""Bound identifiers only. TextMate remains responsible for lexical tokens."""
import re
from pathlib import Path
import cpp_headers
from cpp_dependent_links import dependent_candidates,macro_argument
from cpp_flow import Flow, Local
from cpp_symbols import child,name_start,at_utf16
from cpp_editor import classification,modifiers,destructors,DECL,READONLY,STATIC,LOCAL
from cpp23_tokens import LEXEME
from cpp_navigation import path_key,introduced_name
from cpp_saved_links import external_kinds,standard_aliases,standard_declarations
from cpp_inactive import branch_unit
from ifc_bindings import UNKNOWN,original
from ifc_cpp import T, Unsupported


def common(symbols,index):
    symbols = tuple(symbols)
    kinds = {classification(s,index)[0] for s in symbols}
    if len(kinds)!=1:
        return None
    flags = READONLY|STATIC|LOCAL
    for s in symbols:
        flags &= modifiers(s)
    return kinds.pop(),flags


def reference(flow,u,n):
    parent = n.parent
    if n.kind=='SimpleNestedNameSpecifier' and flow.b.enum_site(u,n):
        return 'enum'
    if parent.role=='memberId' and parent.parent.kind=='MemberExpression':
        receiver = parent.parent.one('baseExpression')
        ty = flow.receiver(u,receiver,{})
        if isinstance(ty,Local):
            return common(flow.fields(ty,n).get(n.name,()),flow.index)
        if flow.g and isinstance(ty,T):
            _,scope = flow.b.member_owner(ty,n.name)
            for tag,kind in ((4,'property'),(16,'method'),(10,'method')):
                if any(flow.g.externally_visible(r) for r in flow.g.members(scope,tag,n.name)):
                    return kind
        return None
    hits = flow.index.resolve(u,n)
    if hits:
        return common(hits,flow.index)
    if n.role!='unqualifiedId':
        return None
    if parent.kind=='IdExpression' and flow.b.enum_site(u,child(parent,'nestedNameSpecifier'),n.name):
        return 'enumMember',READONLY
    if parent.role=='baseExpression' and parent.parent.kind=='CallExpression':
        if flow.b.imported_call(u,parent) or cpp_headers.declarations(u,n.name):
            return 'function'
        return common(flow.rules.adl(u,parent,[],{}),flow.index)
    if parent.kind in ('NamedTypeSpecifier','TypenameSpecifier','BaseSpecifier','TypeRequirement'):
        if child(parent,'nestedNameSpecifier'):
            try:
                flow.nested(u,n,{})
                return 'type'
            except UNKNOWN:
                pass
        if not child(parent,'nestedNameSpecifier'):
            sites = introduced_name(flow.index,u,n.start,n.name)
            if len(sites)==1:
                site = sites[0]
                unit = flow.index.units.get(path_key(site['path']))
                start = site['range']['start']
                if unit:
                    sym = unit.declarations.get(at_utf16(unit.tree,start['line'],start['character']))
                    if sym:
                        return common([sym],flow.index)
        if flow.g:
            ref = flow.b.imported_type(u,n)
            return 'enum' if ref[1]&31==7 else 'type'
    return None


class TokenFlow(Flow):
    # Many references can depend on the same incomplete variable initializer.
    # Keep failures local to this request, and only cache context-free lookups.
    def __init__(self,bindings):
        super().__init__(bindings)
        self.unresolved = set()

    def symbol(self,sym,env):
        if env or sym in self.active:
            return super().symbol(sym,env)
        if sym in self.unresolved:
            raise Unsupported('unresolved symbol')
        try:
            return super().symbol(sym,env)
        except UNKNOWN:
            self.unresolved.add(sym)
            raise


def lexical_macros(tree,words):
    active = {}
    declarations = {m.start(2):(m[1],m[2]) for m in re.finditer(
        r'(?m)^[ \t]*#[ \t]*(define|undef|ifdef|ifndef)[ \t]+([^\W\d]\w*)',tree.text)}
    for start,word in words.items():
        if start in declarations:
            directive,_ = declarations[start]
            if directive=='define':
                active[word] = tree.text.startswith('(',start+len(word))
            if directive=='undef':
                active.pop(word,None)
            yield start,word,DECL if directive=='define' else 0
        elif word in active and (not active[word] or re.match(r'\s*\(',tree.text[start+len(word):start+len(word)+48])):
            yield start,word,0


def saved_kinds(project,u):
    """Reuse the same checked source positions as F12 for dependent references."""
    if not project or not project.saved:
        return
    units = {}
    headers = external_kinds()
    checked = {}
    def external(path,row,char,word):
        if path in headers:
            if path not in checked:
                ns,size,table = headers[path]
                try:
                    stat = path.stat()
                    checked[path] = table if (ns,size)==(stat.st_mtime_ns,stat.st_size) else {}
                except OSError:
                    checked[path] = {}
            return checked[path].get((row,char,word))
    links = project.saved.table(project,u)
    inactive = project.saved.inactive.get(u,())
    verified = project.saved.roles.get(u,{})
    local = Path(u.path)
    if links and local in headers:
        # A parameter introduced by a macro may exist only in the compiler
        # declaration table. Its spelling is an argument in the source AST.
        for row,char,word in headers[local][2]:
            role = external(local,row,char,word)
            if role=='parameter':
                yield at_utf16(u.tree,row,char),word,(role,DECL)
    alternate = {}
    for (line,col,word),targets in links.items():
        path,row,char,expansion = targets[0]
        kind = verified.get((line,col,word))
        kinds = {kind} if kind else {external(p,l,c,word) for p,l,c,_ in targets}
        if len(kinds)==1 and None not in kinds:
            role = kinds.pop()
            flags = READONLY if role=='enumMember' else 0
            if any(a<line+1<b for a,b in inactive):
                flags |= 32
            yield at_utf16(u.tree,line,col),word,(role,flags)
            continue
        if len(targets)!=1:
            continue
        if expansion:
            continue
        if path not in units:
            units[path] = project.index.units.get(path_key(path))
            if not units[path] and path.suffix.lower() in ('.h','.hpp','.inc','.inl','.ixx','.cppm'):
                # The owner of a field can be a closed textual include.
                # Do not parse SDK trees or implicitly add it to name lookup.
                from cpp_environment import VOC
                if path.is_relative_to(VOC/'code'):
                    try:
                        units[path] = project.function_links.read(path,path.stat().st_mtime_ns)
                    except (OSError,UnicodeError,*UNKNOWN):
                        continue
        target = units[path]
        if not target:
            continue
        try:
            start = at_utf16(target.tree,row,char)
            s = target.declarations.get(start)
            if not s and target is u and any(a<row+1<b for a,b in inactive):
                if start not in alternate:
                    try:
                        view = branch_unit(project,u,start)
                        alternate[start] = view.declarations.get(start) if view else None
                    except UNKNOWN:
                        alternate[start] = None
                s = alternate[start]
                if s and s.name==word:
                    role,flags = common([s],project.index)
                    yield at_utf16(u.tree,line,col),word,(role,flags|32)
                    continue
            if s and s.name==word:
                if s.kind=='forward':
                    definitions = [d for visible in project.index.visible(u)
                                   for d in visible.table.get(s.scope.path,{}).get(word,())
                                   if d.kind in ('class','enum')]
                    if len(definitions)==1:
                        s = definitions[0]
                yield at_utf16(u.tree,line,col),word,common([s],project.index)
        except ValueError:
            continue


def macro_parameters(tree,words):
    pattern = r'(?m)^[ \t]*#[ \t]*define[ \t]+[^\W\d]\w*\(([^)\r\n]*)\)'
    for match in re.finditer(pattern,tree.text):
        params = {}
        for m in re.finditer(r'[^\W\d]\w*|\.\.\.',match[1]):
            start = match.start(1)+m.start()
            if m[0]=='...':
                params['__VA_ARGS__'] = start
            elif words.get(start)==m[0]:
                params[m[0]] = start
                yield start,m[0],DECL
        if params:
            end = tree.text.find('\n',match.end())
            while end!=-1 and tree.text.endswith(('\\','\\\r'),0,end):
                end = tree.text.find('\n',end+1)
            for token in LEXEME.finditer(tree.text,match.end(),len(tree.text) if end<0 else end):
                if token.lastgroup=='name' and token[0] in params:
                    yield token.start(),token[0],0


def sdk_names(bindings,text,words,marks,emit):
    if not bindings.g or 'std' not in bindings.g.units or 'std' not in text:
        return
    aliases = standard_aliases(original(bindings.g.units['std']).parent.parent/'include')
    for offset,word in words.items():
        if offset in marks or not re.search(r'\bstd\s*::\s*$',text[max(0,offset-32):offset]):
            continue
        if word in aliases:
            if word.endswith('_t') or word in ('FILE','tm','max_align_t','nullptr_t'):
                emit(offset,word,'type',0)
            elif re.match(r'\s*\(',text[offset+len(word):offset+len(word)+32]):
                emit(offset,word,'function',0)
            continue
        # A template and its underlying declaration may both be exported.
        # A template tag alone does not determine whether this is a type.
        refs = standard_declarations(bindings).get('std::'+word,())
        roles = {r[1]&31 for r in refs}-{10}
        if len(roles)==1:
            kind = {8:'type',2:'variable',15:'function'}.get(roles.pop())
            if kind:
                emit(offset,word,kind,0)


def semantic_tokens(bindings,u,project=None):
    flow = TokenFlow(bindings)
    text = u.tree.text
    marks = {}
    namespaces = None
    words = {m.start():m[0] for m in LEXEME.finditer(text) if m.lastgroup=='name'}

    def emit(offset,name,kind,flags):
        if isinstance(kind,tuple):
            kind,flags = kind
        if not kind or words.get(offset)!=name:
            return
        end = offset+len(name)
        if end<len(text) and (text[end].isalnum() or text[end]=='_'):
            return
        loc = u.tree.location(offset)
        row = (loc['line']-1,loc['utf16'],len(name.encode('utf-16-le'))//2,kind,int(flags))
        marks[offset] = (row,end)

    for s in u.declarations.values():
        if s.name.startswith('operator') and not s.name.isidentifier():
            emit(s.start,'operator','operator',DECL)
        else:
            kind,outline = classification(s,flow.index)
            emit(s.start,s.name,kind,modifiers(s)|(64 if outline=='Constructor' else 0))
    for n,_ in destructors(u):
        emit(n.start,n.text,'method',DECL)
    for a,word,flags in lexical_macros(u.tree,words):
        if a not in marks:
            emit(a,word,'macro',flags)
    for a,word,flags in macro_parameters(u.tree,words):
        if a not in marks:
            emit(a,word,'parameter',flags)
    for a,word in getattr(u.tree,'reflection',{}).items():
        emit(a,word,'macro',0)
    for name,n,decl in u.module_sites:
        node = child(n,'moduleName') or child(n,'importName')
        if not node:
            continue
        for part in (node,child(n,'modulePartition')):
            if part:
                for token in re.finditer(r'[^\W\d]\w*',part.text):
                    emit(part.start+token.start(),token[0],'namespace',decl)
    for offset,name,kind in saved_kinds(project,u):
        if offset not in marks:
            emit(offset,name,kind,0)
    # Some standard names are imported via using-declarations, with no
    # exported declaration location in the IFC. Require a matching SDK entry.
    try:
        sdk_names(bindings,text,words,marks,emit)
    except (OSError,*UNKNOWN):
        pass
    using_names = {name for scope,name in u.using_sites}
    for n in u.binding_tree.root.walk():
        if n.kind=='Designator' and n.name and n.parent and n.parent.kind=='DesignatedInitializerClause':
            # The AST shape determines the role even in a braced call
            # argument where the aggregate type is still dependent.
            start = n.text.rfind(n.name)
            if start>=0 and n.start+start not in marks:
                emit(n.start+start,n.name,'property',0)
            continue
        if (n.kind not in ('NameId','SimpleTemplateId','SimpleNestedNameSpecifier','SimpleLambdaCapture')
                or n not in u.scopes or not n.name or not n.parent):
            continue
        mark = marks.get(name_start(n))
        if mark:
            # Preserve a visible alias when the compiler links the reference
            # directly to its underlying class.
            if (mark[0][3] in ('class','struct') and n.parent.kind=='NamedTypeSpecifier'
                    and not child(n.parent,'nestedNameSpecifier') and not mark[0][4]&DECL):
                hits = flow.index.resolve(u,n)
                if hits and all(s.kind=='alias' for s in hits):
                    emit(n.start,n.name,'type',0)
            continue
        flow.work = 0
        if n.name=='std' and n.kind=='SimpleNestedNameSpecifier':
            emit(name_start(n),n.name,'namespace',0)
            continue
        if n.parent.kind=='UsingDirective':
            emit(name_start(n),n.name,'namespace',0)
            continue
        if n.kind=='SimpleTemplateId' and n.parent.kind=='TemplateNestedNameSpecifier':
            hits = flow.index.resolve(u,n)
            if hits and all(s.kind=='function' and s.scope.path[-1:]==(n.name,) for s in hits):
                tag = child(hits[0].scope.node,'unqualifiedId')
                if tag:
                    owner = hits[0].unit.declarations.get(tag.start)
                    if owner and owner.kind=='class':
                        emit(n.start,n.name,classification(owner,flow.index)[0],0)
                        continue
        try:
            emit(name_start(n),n.name,reference(flow,u,n),False)
        except UNKNOWN:
            # A partially edited expression must not suppress the rest of the file.
            pass
        if n.kind=='SimpleNestedNameSpecifier' and name_start(n) not in marks and bindings.g:
            if namespaces is None:
                namespaces = set()
                for module in bindings.imports(u.imports,u):
                    try:
                        namespaces.update(bindings.imported_namespaces(module))
                    except UNKNOWN:
                        continue
            if re.sub(r'\s+','',n.text).strip(':') in namespaces:
                emit(name_start(n),n.name,'namespace',0)
        if (project and n.start not in marks and n.parent.role=='memberId' and
                n.parent.parent and n.parent.parent.role=='leftExpression' and
                dependent_candidates(project,u,n.start,n.name)):
            emit(n.start,n.name,'property',0)
        if (n.name in using_names and n.start not in marks and n.role=='unqualifiedId'
                and not child(n.parent,'nestedNameSpecifier')):
            sites = introduced_name(flow.index,u,n.start,n.name)
            if len(sites)==1 and sites[0]['path']==u.path:
                point = sites[0]['range']['start']
                at = at_utf16(u.tree,point['line'],point['character'])
                if at in marks:
                    row = marks[at][0]
                    emit(n.start,n.name,row[3],row[4]&(STATIC|READONLY))
    if project and project.saved:
        inactive = project.saved.inactive.get(u,())
        links = project.saved.table(project,u)
        pasted = {(l,c,alias) for group in links.values() for p,l,c,alias in group
                  if alias and p==Path(u.path)}
        for l,c,alias in pasted:
            start = at_utf16(u.tree,l,c)
            eol = text.find('\n',start)
            tail = text[start+len(alias):eol if eol>=0 else None]
            single = re.match(r'\s*\(\s*(\w+)\s*\)',tail)
            if not single:
                continue
            a = start+len(alias)+single.start(1)
            if a not in marks and macro_argument(project,u,a,single[1]):
                emit(a,single[1],'macro',0)
        if inactive:
            for a,word in words.items():
                if a in marks:
                    continue
                line = u.tree.location(a)['line']
                if not any(first<line<last for first,last in inactive):
                    continue
                try:
                    alt = branch_unit(project,u,a)
                    if not alt:
                        continue
                    for n in alt.node_at(a):
                        if n.kind=='NameId' and n.start==a and n.name==word and n in alt.scopes:
                            resolved = common(flow.index.resolve(alt,n),flow.index)
                            if resolved:
                                kind,flags = resolved
                                emit(a,word,kind,flags|32)
                            break
                except UNKNOWN:
                    continue
    from cpp_header_index import table,eligible
    if project and eligible(u):
        for (line,col,word),(_,_,_,kind,_) in table(project,u).items():
            if kind:emit(at_utf16(u.tree,line,col),word,kind,0)
    disabled=(u.variant_excluded if getattr(u,'header_variants',()) and getattr(u,'variant_views',None)
              else getattr(u,'header_inactive',()))
    if disabled:
        # A skipped identifier need not be present in the active AST.
        for start,word in words.items():
            if start not in marks and u.tree.location(start)['line']-1 in disabled:
                emit(start,word,'variable',32)
    result = []
    end = -1
    for offset in sorted(marks):
        token,token_end = marks[offset]
        if offset>=end:
            if token[0] in disabled:token=(*token[:4],token[4]|32)
            result.append(token)
            end = token_end
    return result
