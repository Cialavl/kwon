"""On-demand navigation *inside* SDK headers from the detailed C++23 PCH."""
from functools import lru_cache
import ctypes
import json
from pathlib import Path
import re

from cpp_clang_api import CACHE,runtime
from build_std_headers import EVENTS,PCH as SDK_PCH,arguments as sdk_arguments
from build_std_instances import INDEX as INSTANCES
from build_std_expressions import INDEX as EXPRESSIONS
import cpp_header_tokens as bindings
import cpp_sdk_scope
from cpp_environment import system_roots
from cpp_navigation import path_key
from cpp_saved_links import location
from cpp_symbols import position
from msvc_frontend import TOOLS

PCH = CACHE/'std.pp.pch'
DEPENDENT = SDK_PCH.with_name('dependent.json')
OPTIONS = CACHE/'interfaces/options.json'
IDENT = re.compile(r'[A-Za-z_]\w*\Z',re.ASCII)
ONE_ARGUMENT = re.compile(r'\s*(?:<[^<>;()]*>)?\s*\(\s*([A-Za-z_]\w*)\s*\)')


@lru_cache(maxsize=1024)
def system_root(path):
    if path.is_relative_to(TOOLS):
        parts = path.relative_to(TOOLS).parts
        if len(parts)>=3 and parts[1].lower()=='include' and re.fullmatch(r'\d+(?:\.\d+)+',parts[0]):
            return TOOLS/parts[0]/'include'
    return next((root for root in system_roots() if path.is_relative_to(root)),None)


@lru_cache(maxsize=32)
def source(path,stamp):
    text = path.read_text(encoding='utf-8-sig',errors='replace')
    return text,text.split('\n')


def current(project,path,revision):
    stat = path.stat()
    if revision and stat.st_mtime_ns>revision:
        return None
    text,rows = source(path,(stat.st_mtime_ns,stat.st_size))
    key = path_key(path)
    if key in project.versions:
        buffer = project.index.units[key].tree.text
        if buffer!=text and buffer.replace('\r\n','\n')!=text:
            return None
    return rows


def parse(args,code,*,recover=False):
    _,ci,index = runtime()
    name = 'kwon-library.cpp'
    try:
        tu = index.parse(name,args=args,unsaved_files=[(name,code+'\n')],
                         options=ci.TranslationUnit.PARSE_DETAILED_PROCESSING_RECORD|512)
    except ci.TranslationUnitLoadError:
        return None
    threshold = ci.Diagnostic.Fatal if recover else ci.Diagnostic.Error
    if any(d.severity>=threshold for d in tu.diagnostics):
        return None
    return tu


@lru_cache(maxsize=1)
def options(stamp):
    return tuple(json.loads(OPTIONS.read_bytes()))


@lru_cache(maxsize=3)
def library(args,revision):
    return parse(args,'',recover='-include-pch' not in args)


def included(tu,path):
    # get_file can return a FileEntry for a file not loaded into the TU.
    _,ci,_ = runtime()
    if not hasattr(tu,'sdk_files'):
        tu.sdk_files = {}
    if path not in tu.sdk_files:
        try:
            tu.sdk_files[path] = bool(ci.SourceLocation.from_position(tu,tu.get_file(str(path)),1,1).file)
        except (AssertionError,ValueError):
            tu.sdk_files[path] = False
    return tu.sdk_files[path]


def context(path):
    root = system_root(path)
    args = options(OPTIONS.stat().st_mtime_ns)
    vc = next(Path(a[2:]) for a in args if a.startswith('-I') and Path(a[2:]).is_relative_to(TOOLS))
    pch = SDK_PCH if SDK_PCH.is_file() else PCH
    if (root==vc or not root.is_relative_to(TOOLS)) and pch.is_file():
        revision = pch.stat().st_mtime_ns
        flags = sdk_arguments(args) if pch==SDK_PCH else args
        cached = (*flags,'-include-pch',str(pch))
        tu = library(cached,revision)
        if tu and path.stat().st_mtime_ns<=revision:
            if included(tu,path):
                return cached,tu,revision
            # The std module omits compatibility and CRT headers. Load
            # Microsoft's header survey only for this wider analysis view.
            survey = vc/'__msvc_all_public_headers.hpp'
            if pch==PCH and survey.is_file():
                extended = (*cached,'-include',str(survey))
                all_headers = library(extended,revision)
                if all_headers and included(all_headers,path):
                    return extended,all_headers,revision
    # Different MSVC versions have different physical declaration lines.
    # Parse the requested header in its own toolset, without project paths.
    selected = root if root.is_relative_to(TOOLS) else vc
    includes = (selected,*system_roots()[1:])
    version = selected.parent.name.split('.')[1]
    direct = tuple('-fms-compatibility-version=19.'+version if a.startswith('-fms-compatibility-version=')
                   else a for a in args if not a.startswith('-I'))
    direct += tuple('-I'+str(p) for p in includes)
    direct += ('-nobuiltininc','-include',str(path))
    return direct,library(direct,path.stat().st_mtime_ns),None


def cursor(tu,path,line,prefix):
    _,ci,_ = runtime()
    try:
        file = tu.get_file(str(path))
    except (AssertionError,ValueError):
        return None
    pos = ci.SourceLocation.from_position(tu,file,line,len(prefix.encode())+1)
    return ci.Cursor.from_location(tu,pos)


def candidates(cur,word):
    ref = cur.referenced if cur else None
    if not ref or ref.spelling!=word:
        return []
    if ref.kind.name=='OVERLOADED_DECL_REF':
        _,ci,_ = runtime()
        lib = ci.conf.lib
        return [lib.clang_getOverloadedDecl(ref,i)
                for i in range(lib.clang_getNumOverloadedDecls(ref))]
    return [ref]


@lru_cache(maxsize=3)
def global_c_functions(tu):
    """Global CRT entry points, excluding C++ forwarding overloads."""
    _,ci,_ = runtime()
    names = {}
    def collect(parent):
        for cur in parent.get_children():
            if cur._kind_id in (ci.CursorKind.LINKAGE_SPEC.value,ci.CursorKind.UNEXPOSED_DECL.value):
                collect(cur)
            elif cur._kind_id==ci.CursorKind.FUNCTION_DECL.value and cur.location.file:
                # C linkage on the targeted x64 ABI has an undecorated name.
                if cur.spelling and cur.mangled_name==cur.spelling:
                    names.setdefault(cur.spelling,{})[cur.get_usr()] = cur.canonical
    collect(tu.cursor)
    return {k:next(iter(v.values())) for k,v in names.items() if len(v)==1 and '' not in v}


REPLACEMENT = re.compile(r'\b_CRT_(?:NONSTDC_DEPRECATE|OBSOLETE|INSECURE_DEPRECATE(?:_MEMORY)?)\s*\(\s*$')
OVERLOAD_WRAPPER = re.compile(r'^\s*__DEFINE_CPP_OVERLOAD_INLINE_N?FUNC_\w+\(')
INTRINSIC_ARGUMENT = re.compile(r'^\s*_GENERIC_MATH[12]I\([^;]*,\s*$')


def only_suggested(rows,word):
    """Conservatively keep local lookup if any spelling is not a CRT suggestion."""
    token=re.compile(r'\b'+re.escape(word)+r'\b')
    return all(REPLACEMENT.search(row[:hit.start()]) for row in rows if word in row
               for hit in token.finditer(row))


def renamed_function(tu,path,rows,line,word):
    """A token-pasting wrapper changes the AST spelling in some profiles."""
    call = re.compile(r'\b_RENAME_WINDOWS_API\(\s*('+re.escape(word)+r')\s*\)')
    matches = []
    for n,row in enumerate(rows[:line-1],1):
        for occurrence in call.finditer(row):
            offset = occurrence.start(1)
            decl = cursor(tu,path,n,row[:offset])
            if decl and decl.kind.name=='FUNCTION_DECL' and decl.spelling in (word,word+'_clr'):
                matches.append((path,n,len(row[:offset].encode())+1))
    if len(matches)==1:
        return matches[0]


def replacement(tu,path,lines,line,col,word):
    # These parameters name the suggested replacement. Their text can be
    # stringified or discarded by the preprocessor, leaving no expression.
    row = lines[line-1]
    match = REPLACEMENT.search(row[:col])
    if not match or not row[col+len(word):].lstrip().startswith(')'):
        return
    cur = bindings.at(tu,path,lines,line,len(row[:match.start()].encode())+1)
    if cur and cur.kind.name=='MACRO_INSTANTIATION' and cur.referenced:
        return global_c_functions(tu).get(word)


@lru_cache(maxsize=2)
def using_declarations(tu):
    _,ci,_ = runtime()
    result = {}
    def visit(parent,scope):
        for d in parent.get_children():
            if d._kind_id==ci.CursorKind.NAMESPACE.value:
                visit(d,scope+d.spelling+'::')
            elif d._kind_id in (ci.CursorKind.LINKAGE_SPEC.value,ci.CursorKind.UNEXPOSED_DECL.value):
                visit(d,scope)
            elif d._kind_id==ci.CursorKind.USING_DECLARATION.value:
                result.setdefault((scope,d.spelling),[]).append(d)
    visit(tu.cursor,'::')
    return result


def visible_overloads(tu,path,line,prefix,ns,word,hits):
    # The lookup probe is after the entire PCH. Qualified lookup in a
    # template must not see new overloads introduced after its definition.
    if len(hits)<2:
        return hits
    _,ci,_ = runtime()
    before = getattr(ci.conf.lib,'clang_isBeforeInTranslationUnit',None)
    if not before:
        return hits
    before.argtypes = [ci.SourceLocation,ci.SourceLocation]
    before.restype = ctypes.c_uint
    at = ci.SourceLocation.from_position(tu,tu.get_file(str(path)),line,len(prefix.encode())+1)
    def declared(hit):
        loc = hit.canonical.location
        if not loc.file:
            return False
        pos = ci.SourceLocation.from_position(tu,tu.get_file(str(loc.file)),loc.line,loc.column)
        return bool(before(pos,at))
    visible = [d for d in hits if declared(d)]
    if len(visible)!=len(hits):
        for use in using_declarations(tu).get((ns,word),()):
            if before(use.location,at):
                visible.append(use)
    return visible


def qualified(tu,args,path,lines,line,prefix,word):
    # Dependent expressions sometimes lack a cursor altogether. Only use
    # an actual macro expansion whose replacement is a namespace prefix.
    match = re.search(r'\b([A-Za-z_]\w*)\s+$',prefix)
    if not match:
        return []
    before = prefix[:match.start()]
    macro = bindings.at(tu,path,lines,line,len(before.encode())+1)
    if not macro or macro.kind.name!='MACRO_INSTANTIATION':
        macro = cursor(tu,path,line,before)
    if not macro or macro.kind.name!='MACRO_INSTANTIATION' or macro.spelling!=match[1]:
        return []
    definition = macro.referenced
    if not definition:
        return []
    ns = ''.join(t.spelling for t in list(definition.get_tokens())[1:] if t.kind.name!='COMMENT')
    if not re.fullmatch(r'::(?:[A-Za-z_]\w*::)*',ns,re.ASCII):
        return []
    start = 'namespace kwon_lookup { using '+ns
    probe = parse(args,start+word+'; }')
    hits = candidates(cursor(probe,'kwon-library.cpp',1,start),word) if probe else []
    return visible_overloads(tu,path,line,prefix,ns,word,hits)


def narrow(hits,tu,path,line,lines,end):
    # A dependent call has no selected specialization yet. Only reduce
    # simple one-argument calls when the signature rules out alternatives.
    row = lines[line-1]
    call = ONE_ARGUMENT.match(row,end)
    if not call or len(hits)<2 or not all(
            h.kind.name in ('FUNCTION_TEMPLATE','FUNCTION_DECL','CXX_METHOD','CONSTRUCTOR') for h in hits):
        return hits
    params = [[p for p in h.get_children() if p.kind.name=='PARM_DECL'] for h in hits]
    if any('...' in h.displayname or any(t.spelling=='=' for p in ps for t in p.get_tokens())
           for h,ps in zip(hits,params)):
        return hits
    singles = [(h,ps[0]) for h,ps in zip(hits,params) if len(ps)==1]
    if len(singles)==1:
        return [singles[0][0]]
    if len(singles)!=2:
        return hits
    refs = {p.type.kind.name:(h,p) for h,p in singles}
    if set(refs)!={'LVALUEREFERENCE','RVALUEREFERENCE'}:
        return hits
    left,param = refs['LVALUEREFERENCE']
    other = refs['RVALUEREFERENCE'][1]
    if param.type.get_pointee().spelling!=other.type.get_pointee().spelling:
        return hits
    # Even a named rvalue-reference parameter is an lvalue expression.
    # A deduced forwarding reference can collapse to &, so require an
    # explicit template argument or non-template overloads.
    if left.kind.name=='FUNCTION_TEMPLATE' and not row[end:].lstrip().startswith('<'):
        return hits
    prefix = row[:call.start(1)]
    arg = bindings.at(tu,path,lines,line,len(prefix.encode())+1)
    if not arg or arg.kind.name not in ('DECL_REF_EXPR','MEMBER_REF_EXPR'):
        arg = cursor(tu,path,line,prefix)
    if (arg and arg.kind.name in ('DECL_REF_EXPR','MEMBER_REF_EXPR') and arg.spelling==call[1]
            and arg.referenced and arg.referenced.kind.name in ('PARM_DECL','VAR_DECL','FIELD_DECL')):
        return [left]
    return hits


@lru_cache(maxsize=1)
def events(stamp,revision):
    data = json.loads(EVENTS.read_bytes())
    if data['pch']!=revision:
        return {}
    files = list(map(Path,data['files']))
    return {(files[i],l,c,w):[(files[j],ln,col) for j,ln,col in hits]
            for i,l,c,w,hits in data['records']}


@lru_cache(maxsize=1)
def instances(stamp,revision):
    data = json.loads(INSTANCES.read_bytes())
    if data['pch']!=revision:
        return {}
    files = list(map(Path,data['files']))
    return {(files[i],l,c,w):(files[j],ln,col) for i,l,c,w,j,ln,col in data['records']}


@lru_cache(maxsize=1)
def expressions(stamp,revision):
    data = json.loads(EXPRESSIONS.read_bytes())
    if data['pch']!=revision:
        return {}
    files = list(map(Path,data['files']))
    return {(files[i],l,c,w):[(files[j],ln,col) for j,ln,col in hits]
            for i,l,c,w,hits in data['records']}


@lru_cache(maxsize=1)
def dependent_targets(stamp,revision):
    data = json.loads(DEPENDENT.read_bytes())
    if data['pch']!=revision:
        return {}
    files = list(map(Path,data['files']))
    return {(files[i],l,c,w):(method,[(files[j],ln,col) for j,ln,col in hits])
            for i,l,c,w,hits,method in data['records']}


def checked(project,point,word,revision):
    dest,line,column = point
    if not system_root(dest) or column<1:
        return
    doc = current(project,dest,revision)
    if not doc or not 1<=line<=len(doc):
        return
    data = doc[line-1].encode()
    off = column-1
    if not data.startswith(word.encode(),off):
        return
    if re.match(rb'\w',data[off+len(word):off+len(word)+1]) or (off and re.match(rb'\w',data[off-1:off])):
        return
    char = len(data[:off].decode().encode('utf-16-le'))//2
    return location(dest,line-1,char,word)


def destination(project,hit,word,revision,origin):
    for loc in bindings.locations(hit):
        if not loc.file or not loc.line or not loc.column:
            continue
        point = Path(str(loc.file)),loc.line,loc.column
        if point!=origin:
            result = checked(project,point,word,revision)
            if result:
                return result
        spelled = bindings.spelling(loc)
        if spelled and spelled not in (origin,point):
            result = checked(project,spelled,word,revision)
            if result:
                return result


def indexed_destination(project,tu,point,word,revision,origin):
    # The standalone header index can only see a declaration. Use the
    # owning translation unit for the out-of-class definition, when present.
    fallback = checked(project,point,word,revision)
    if not fallback:
        return
    dest,line,col = point
    if included(tu,dest):
        rows = current(project,dest,revision)
        cur = bindings.at(tu,dest,rows,line,col)
        if cur and cur.spelling==word and cur.kind.name in ('FUNCTION_TEMPLATE','FUNCTION_DECL','CXX_METHOD',
                                                           'CLASS_DECL','STRUCT_DECL','CLASS_TEMPLATE'):
            return destination(project,cur,word,revision,origin) or fallback
    return fallback


@lru_cache(maxsize=2)
def standalone(args,path,stamp):
    options = args[:args.index('-include-pch')]+('-include',str(path))
    return parse(options,'')


@lru_cache(maxsize=2)
def macro_table(tu):
    macros = {}
    for cur in tu.cursor.get_children():
        if cur.kind.name=='MACRO_DEFINITION' and cur.location.file:
            macros[cur.spelling] = None if cur.spelling in macros else cur
    return macros


@lru_cache(maxsize=16)
def cast_typedef(args,revision,word):
    # An assertion can disappear before the AST sees a cast. Recheck the
    # runtime typedef in the same compiler profile and require a real token.
    prefix = 'using kwon_cast_type = ::'
    probe = parse(args,prefix+word+';')
    if not probe:
        return
    cur = cursor(probe,'kwon-library.cpp',1,prefix)
    ref = cur.referenced if cur else None
    if ref and ref.kind.name=='TYPEDEF_DECL' and ref.spelling==word and ref.location.file:
        loc = ref.location
        return Path(str(loc.file)),loc.line,loc.column


def resolve(project,unit,start,word):
    path = Path(unit.path)
    args,tu,revision = context(path)
    text = current(project,path,revision)
    if not text or not tu:
        return None
    line = position(unit.tree,start)['line']+1
    row = text[line-1]
    col = start-unit.tree.text.rfind('\n',0,start)-1
    prefix = row[:col]
    point = path,line,len(prefix.encode())+1
    cur = bindings.at(tu,path,text,line,point[2])
    if cur and cur.kind.name in ('UNEXPOSED_ATTR','CXX_OVERRIDE_ATTR','ALIGNED_ATTR') and not cur.referenced:
        return []
    if cur and cur.kind.name=='MACRO_INSTANTIATION' and cur.spelling==word:
        definition = cur.referenced
        if definition and not definition.location.file:
            return []
    hits = candidates(cur,word)
    dependent = not hits
    incomplete = cur and cur.kind.name=='INVALID_FILE'
    if not hits:
        cur = cursor(tu,path,line,prefix)
        # The cursor may point at the enclosing method, e.g. in its
        # noexcept clause. That method is not a reference to itself.
        if cur and not cur.kind.is_declaration():
            hits = candidates(cur,word)
    if not hits and incomplete and revision:
        # A deserialized PCH may omit a partial specialization's base or
        # template-id. Rebind this header in isolation if its AST is valid.
        view = standalone(args,path,revision)
        if view:
            found = bindings.at(view,path,text,line,point[2])
            hits = candidates(found,word)
            if hits:
                tu = view
    results = []
    if dependent and revision and EXPRESSIONS.is_file():
        table = expressions(EXPRESSIONS.stat().st_mtime_ns,revision)
        for dest,ln,ch in table.get((*point,word),()):
            doc = current(project,dest,revision)
            if doc and ln<len(doc):
                prefix16 = doc[ln].encode('utf-16-le')[:ch*2].decode('utf-16-le')
                target = checked(project,(dest,ln+1,len(prefix16.encode())+1),word,revision)
                if target and target not in results:
                    results.append(target)
    method,points = None,()
    if not results and dependent and revision and DEPENDENT.is_file():
        table = dependent_targets(DEPENDENT.stat().st_mtime_ns,revision)
        method,points = table.get((*point,word),(None,()))
        if method=='expanded':
            for dest in points:
                target = indexed_destination(project,tu,dest,word,revision,point)
                if target and target not in results:
                    results.append(target)
    if not results:
        if not hits and cur and (cur.kind.is_declaration() or
                cur.kind.name in ('NO_DECL_FOUND','UNEXPOSED_EXPR','CALL_EXPR')):
            hits = qualified(tu,args,path,text,line,prefix,word)
        for hit in narrow(hits,tu,path,line,text,col+len(word)):
            target = destination(project,hit,word,revision,point)
            if target and target not in results:
                results.append(target)
    if not results and revision and EVENTS.is_file():
        table = events(EVENTS.stat().st_mtime_ns,revision)
        for dest in table.get((*point,word),()):
            target = checked(project,dest,word,revision)
            if target and target not in results:
                results.append(target)
    if dependent and revision and INSTANCES.is_file():
        # The point cursor can represent just one specialization. Keep
        # independently observed alternatives instead of guessing a winner.
        observed = instances(INSTANCES.stat().st_mtime_ns,revision).get((*point,word))
        if observed:
            target = checked(project,observed,word,revision)
            if target and target not in results:
                results.append(target)
    if not results and points:
        for dest in points:
            target = indexed_destination(project,tu,dest,word,revision,point)
            if target and target not in results:
                results.append(target)
    if not results and revision and (prefix.rstrip().endswith('.') or cpp_sdk_scope.ASSERTION.match(prefix)):
        member = cpp_sdk_scope.member(cursor(tu,path,line,prefix),text,line,col,word)
        if member:
            target = destination(project,member,word,revision,point)
            if target:
                results.append(target)
    if (not results and revision and word in ('size_t','ptrdiff_t','intptr_t','uintptr_t')
            and re.search(r'\b(?:reinterpret|static)_cast\s*<\s*$',prefix)
            and re.match(r'\s*>\s*\(',row[col+len(word):])):
        alias = cast_typedef(args,revision,word)
        if alias and alias!=point and included(tu,alias[0]):
            result = checked(project,alias,word,revision)
            if result:
                results.append(result)
    if not results and re.search(r'\b_RENAME_WINDOWS_API\(\s*$',prefix) and row[col+len(word):].lstrip().startswith(')'):
        local=renamed_function(tu,path,text,line,word)
        if local and (target:=checked(project,local,word,revision)):
            results.append(target)
    if not results and incomplete and SDK_PCH.is_file():
        # Discarded arguments have no expression cursor. Resolve only
        # documented replacement, intrinsic and CRT inline wrapper arguments.
        import cpp_sdk_contracts
        wrapper=OVERLOAD_WRAPPER.match(prefix)
        suggested=(REPLACEMENT.search(prefix) or INTRINSIC_ARGUMENT.match(prefix)) and row[col+len(word):].lstrip().startswith(')')
        if wrapper or suggested:
            stamp=SDK_PCH.stat().st_mtime_ns
            # The standalone header can replace an entire CRT header.
            # Never substitute a declaration from that other translation
            # unit when a local declaration (even macro-generated) exists.
            standalone_missing=(revision is None and current(project,path,stamp) and only_suggested(text,word))
            if revision==stamp or standalone_missing:
                dest=cpp_sdk_contracts.macro_argument(path,word,stamp,allow_type=bool(wrapper))
                if dest and dest!=point and (target:=checked(project,dest,word,stamp)):
                    results.append(target)
    if not results and incomplete:
        symbol = replacement(tu,path,text,line,col,word)
        if symbol:
            target = destination(project,symbol,word,revision,point)
            if target:
                results.append(target)
    if not results and not revision and incomplete and row[col+len(word):].lstrip().startswith('('):
        # A SAL annotation inside a discarded CRT argument may have no
        # expansion token. Only accept a unique function macro from this TU.
        definition = macro_table(tu).get(word)
        if definition:
            tokens = list(definition.get_tokens())
            if len(tokens)>1 and tokens[1].spelling=='(' and tokens[0].extent.end==tokens[1].extent.start:
                target = destination(project,definition,word,revision,point)
                if target:
                    results.append(target)
    return results or None


def declarations_only(project,unit,locations):
    """Do not let lexical fallback send a library reference to a different call."""
    if not locations or not system_root(Path(unit.path)):
        return locations
    valid = []
    for hit in locations:
        path = Path(hit['path'])
        try:
            if system_root(path):
                _,tu,revision = context(path)
                rows = current(project,path,revision)
                if tu and rows:
                    pt = hit['range']['start']
                    n = pt['line']
                    prefix = rows[n].encode('utf-16-le')[:2*pt['character']].decode('utf-16-le')
                    cur = bindings.at(tu,path,rows,n+1,len(prefix.encode())+1)
                    if cur and cur.kind.name in ('MEMBER_REF_EXPR','DECL_REF_EXPR','CALL_EXPR'):
                        continue
        except (OSError,ImportError,ValueError,IndexError,AssertionError,StopIteration):
            pass
        valid.append(hit)
    return valid


def contract(project,unit,start,word):
    path=Path(unit.path)
    if not IDENT.fullmatch(word) or not system_root(path) or not SDK_PCH.is_file():
        return []
    import cpp_sdk_contracts
    revision=SDK_PCH.stat().st_mtime_ns
    try:
        rows=current(project,path,revision)
        if not rows:
            return []
        line=position(unit.tree,start)['line']+1
        col=start-unit.tree.text.rfind('\n',0,start)-1
        hits=cpp_sdk_contracts.candidates(path,rows,line,col,word,revision)
        return [item for pt in hits if (item:=checked(project,pt,word,revision))]
    except (OSError,ValueError,IndexError):
        return []


def lookup(project,unit,start,word):
    if not IDENT.fullmatch(word) or not system_root(Path(unit.path)):
        return None
    try:
        hits=resolve(project,unit,start,word)
        if hits!=[] and SDK_PCH.is_file():
            import cpp_sdk_protocols
            path=Path(unit.path)
            revision=SDK_PCH.stat().st_mtime_ns
            rows=current(project,path,revision) if not hits or word in cpp_sdk_protocols.REFINE.get(path.name,()) else None
            if rows:
                line=position(unit.tree,start)['line']+1
                col=start-unit.tree.text.rfind('\n',0,start)-1
                point=(path,line,len(rows[line-1][:col].encode())+1,word)
                storage = path.name=='safeint.h' and cpp_sdk_protocols.is_storage_constraint(word,rows[line-1][:col].rstrip())
                if hits and not storage:
                    if EXPRESSIONS.is_file() and point in expressions(EXPRESSIONS.stat().st_mtime_ns,revision):
                        return hits
                    if INSTANCES.is_file() and point in instances(INSTANCES.stat().st_mtime_ns,revision):
                        return hits
                    if DEPENDENT.is_file():
                        method,_=dependent_targets(DEPENDENT.stat().st_mtime_ns,revision).get(point,(None,None))
                        # A single observed specialization is not exhaustive
                        # for a dependent SafeInt selector. Use the compiled
                        # operand matrix if it matches the source expression.
                        if method in ('checked','body') or (method=='instance' and path.name!='safeint.h'):
                            return hits
                points=cpp_sdk_protocols.lookup(path,rows,line,col,word,revision,
                    lambda p:source(p,p.stat().st_mtime_ns)[1],hits)
                if points:
                    targets=[checked(project,point,word,revision) for point in points]
                    if all(targets):return targets
        if hits and len(hits)>1:
            import cpp_sdk_contracts
            return cpp_sdk_contracts.refine(unit,start,word,hits,lambda p:source(p,p.stat().st_mtime_ns)[1])
        return hits
    except (OSError,ImportError,ValueError,IndexError,AssertionError,StopIteration):
        # Absent or incompatible optional indexes leave live AST lookup intact.
        return None
