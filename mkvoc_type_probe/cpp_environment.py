"""Read preprocessor settings as data. Never run commands from a build file."""
from dataclasses import dataclass
from functools import lru_cache
import json
import os
import cpp_include_paths as paths
from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT = ROOT/'build'/'mkvoc_type_probe'
VOC = ROOT.parent/'mkvoc'
ENTRY = SNAPSHOT/'entry'
FLAGS = re.compile(r'(?:[^\s"]|"[^"]*")+')
INCLUDE = re.compile(r'#[ \t]*include[ \t]*([<"])([^"\n>]+)[">]')
DEFINE = re.compile(r'([A-Za-z_]\w*)(?:=(.*))?\Z')
DIRECTIVE = re.compile(r'^[ \t]*#[ \t]*(?:define|undef|if|ifdef|ifndef|elif|else|endif)\b')
STL_HEADERS = frozenset("""
algorithm any array atomic barrier bit bitset charconv chrono codecvt compare complex concepts
condition_variable coroutine deque exception execution expected filesystem flat_map flat_set
format forward_list fstream functional future generator initializer_list iomanip ios iosfwd
iostream istream iterator latch limits list locale map mdspan memory memory_resource mutex new
numbers numeric optional ostream print queue random ranges ratio regex scoped_allocator semaphore
set shared_mutex source_location span spanstream sstream stack stacktrace stdexcept stop_token
streambuf string string_view strstream syncstream system_error thread tuple typeindex typeinfo
type_traits unordered_map unordered_set utility valarray variant vector version
cassert cctype cerrno cfenv cfloat cinttypes ciso646 climits clocale cmath csetjmp csignal
cstdarg cstddef cstdint cstdio cstdlib cstring ctime cuchar cwchar cwctype
vcruntime.h yvals.h yvals_core.h
""".split())


def stl_switches():
    # Apply the CRT's language gates at include time, not at the start
    # of the translation unit. Explicit user definitions take priority.
    lines = []
    for standard,previous,limit in ((17,None,201402),(20,17,201703),(23,20,202002)):
        key = f'_HAS_CXX{standard}'
        gate = f'_HAS_CXX{previous} && ' if previous else ''
        lines.extend((f'#ifndef {key}',f'#if {gate}_MSVC_LANG > {limit}L',
                      f'#define {key} 1','#else',f'#define {key} 0','#endif','#endif'))
    lines.append('#if _HAS_CXX20 && !defined(__clang__)')
    for name in ('__cpp_lib_is_pointer_interconvertible','__cpp_lib_is_layout_compatible'):
        lines.extend((f'#ifndef {name}',f'#define {name} 201907L','#endif'))
    lines.append('#endif')
    return '\n'.join(lines)


STL_SWITCHES = stl_switches()


@lru_cache(maxsize=1)
def inttypes_macros():
    """Read the active Windows SDK's integer format macros as data."""
    from msvc_frontend import SDK
    header = SDK/'ucrt/inttypes.h'
    if not header.is_file():
        return ''
    defines = {}
    for line in header.read_text(encoding='utf-8-sig').splitlines():
        match = re.fullmatch(r'\s*#define\s+((?:PRI|SCN)\w+)\s+("[a-zA-Z0-9]+"|(?:PRI|SCN)\w+)\s*',line)
        if match:
            name,value = match.groups()
            if name.endswith('PTR') and value.endswith('32'):
                continue  # The profile above targets _WIN64.
            defines[name] = value
    return ''.join(f'\n#ifndef {k}\n#define {k} {v}\n#endif' for k,v in defines.items())


@lru_cache(maxsize=1)
def sources():
    files = {}
    for directory,file in ((ENTRY,ENTRY/'files.json'),(SNAPSHOT,SNAPSHOT/'inputs.json')):
        if not file.is_file():
            continue
        records = json.loads(file.read_text(encoding='utf-8-sig'))
        if directory==ENTRY:
            files.update({ENTRY/name:VOC/'code'/rel for name,rel in records.items()})
        else:
            files.update({directory/name:Path(item['original']) for name,item in records['files'].items()
                          if name.endswith(('.cpp','.ixx'))})
    return files


def arguments(text):
    # Keep escaped quotes in string-valued command-line definitions.
    return ['"'.join(part.replace('"','') for part in m[0].split('\\"'))
            for m in FLAGS.finditer(text)]


@dataclass(frozen=True)
class Environment:
    flags: tuple = ()
    includes: tuple = ()
    references: tuple = ()
    build: str = ''
    language: str = '202302L'
    msvc_stl: bool = False
    clang_cl: bool = False
    external: tuple = ()
    implicit: tuple | None = None
    forced: tuple = ()
    origin: str = ''
    msc: str = '1952'
    arch: str = 'x64'
    isa: str = ''

    def __post_init__(self):
        # JSON snapshots store arrays. Keep profiles hashable after restoring one.
        for key in ('flags','includes','references','implicit','external','forced'):
            value=getattr(self,key)
            if isinstance(value,list):object.__setattr__(self,key,tuple(value))

    @property
    def system(self):
        if self.implicit is not None:return tuple(map(Path,self.implicit))
        return system_roots() if self.msvc_stl else ()

    def preamble(self):
        macros = {'_WIN32':'1','_WIN64':'1','_M_X64':'100','_MSC_VER':'1952',
                  '_MSVC_LANG':self.language,'__cplusplus':self.language,'_MT':'1'}
        macros['_MSC_VER']=self.msc
        if self.arch in ('x86','arm64','arm'):
            macros.pop('_M_X64')
            if self.arch!='arm64':macros.pop('_WIN64')
            macros[{'x86':'_M_IX86','arm64':'_M_ARM64','arm':'_M_ARM'}[self.arch]]='600' if self.arch=='x86' else '1'
        if self.clang_cl:
            macros['__clang__'] = '1'
        # The syntax worker does not recognize these vendor annotations,
        # including when a header macro expands to one of them.
        macros.update(dict.fromkeys(('_Nonnull','_Nullable','_Null_unspecified',
                                     '__restrict','__restrict__'),''))
        macros['__forceinline'] = 'inline'
        for flag in self.flags:
            item = DEFINE.fullmatch(flag[2:])
            if item:
                macros[item[1]] = (item[2] if item[2] is not None else '1') if flag[1]=='D' else None
        return ''.join(f'#undef {k}\n'+(f'#define {k} {v}\n' if v is not None else '')
                       for k,v in macros.items())


def extract(argv,folder,build,modmap=None,*,watch=None,hints=()):
    argv=paths.expand_responses(argv,folder,arguments,watch)
    definitions,includes,refs,external,forced = [],[],[],[],[]
    driver=next((Path(a) for a in argv if Path(a).name.lower() in ('cl','cl.exe','clang-cl','clang-cl.exe')),None)
    language = '202302L'
    args = iter(argv)
    for arg in args:
        if arg.startswith(('/FI','-FI')) or arg=='-include':
            value=next(args,'') if arg=='-include' else (arg[3:] or next(args,''))
            if value and not Path(value).drive.startswith('\\\\'):forced.append(value)
            continue
        if arg.startswith(('/external:env:','-external:env:')):
            for val in os.environ.get(arg.split(':',2)[2],'').split(';'):
                root=paths.directory(folder,val)
                if root:includes.append(root);external.append(str(root))
            continue
        if arg.startswith(('/external:I','-external:I','-isystem')):
            value = arg[8:] if arg.startswith('-isystem') else arg[11:]
            value = value or next(args,'')
            if value and '\n' not in value and '\r' not in value:
                root=paths.directory(folder,value)
                if root:includes.append(root);external.append(str(root))
            continue
        std = re.fullmatch(r'[-/]std[:=](?:c|gnu)\+\+(14|17|20|23)',arg)
        if std:
            language = {'14':'201402L','17':'201703L','20':'202002L','23':'202302L'}[std[1]]
        if arg.startswith(('/D','-D','/U','-U','/I','-I')):
            value = arg[2:] or next(args,'')
            if not value or '\n' in value or '\r' in value:
                continue
            if arg[1]=='I':
                root=paths.directory(folder,value)
                if root:includes.append(root)
            elif DEFINE.fullmatch(value):
                definitions.append('/'+arg[1]+value)
    if modmap and modmap.is_file():
        refs = re.findall(r'(?:^|\s)[-/]reference\s+"?([\w.:]+)=',modmap.read_text(encoding='utf-8-sig'))
    clang_cl = any(Path(arg).name.lower() in ('clang-cl','clang-cl.exe') for arg in argv)
    msvc = clang_cl or any(Path(arg).name.lower() in ('cl','cl.exe')
               or arg.startswith(('/std:c++','-std:c++')) for arg in argv)
    isa=''
    if msvc:
        runtime=next((a[1:] for a in reversed(argv) if re.fullmatch('[-/]M[DT]d?',a)), '')
        if runtime.startswith('MD'):definitions.insert(0,'/D_DLL')
        if runtime.endswith('d'):definitions.insert(0,'/D_DEBUG')
        isa=next((a[6:].lower() for a in reversed(argv) if a.lower().startswith(('/arch:','-arch:'))),'')
    vc=paths.vc_root(driver)
    implicit,origin=(),'/X' if msvc else ''
    if msvc and not any(x in argv for x in ('/X','-X','-nostdinc')):
        implicit,origin=paths.implicit_roots(driver,build,watch,hints)
    arch=driver.parent.name.lower() if driver and driver.parent.name.lower() in ('x86','arm','arm64') else 'x64'
    return Environment(tuple(definitions),tuple(dict.fromkeys(includes)),tuple(refs),
                       str(build),language,msvc,clang_cl,tuple(dict.fromkeys(external)),
                       tuple(map(str,implicit)),tuple(forced),origin,
                       '19'+vc.parent.name.split('.')[1] if vc else '1952',arch,isa)


@lru_cache(maxsize=6)
def database(path,stamp):
    result = {}
    source = path.read_text(encoding='utf-8-sig',errors='replace')
    if path.name=='compile_commands.json':
        for row in json.loads(source):
            directory = Path(row['directory'])
            argv = row.get('arguments') or arguments(row.get('command',''))
            result[directory/row['file']] = (argv,directory,None)
    else:
        # CMake's Ninja rules have one absolute source and a per-object map.
        pattern = r'(?m)^build [^\n]*?\.obj: CXX_COMPILER\S* (.+?) (?:\||$)[^\n]*\n((?:  [^\n]*\n)*)'
        for match in re.finditer(pattern,source):
            file = Path(match[1].replace('$:',':').replace('$ ',' '))
            fields = dict(re.findall(r'(?m)^  (\w+) = (.*)$',match[2]))
            argv = arguments(' '.join(fields.get(k,'') for k in ('DEFINES','FLAGS','INCLUDES')))
            modmap = fields.get('DYNDEP_MODULE_MAP_FILE')
            result[file] = (argv,path.parent,path.parent/modmap if modmap else None)
    return result


def environment(file):
    file = Path(file).absolute()
    original = sources().get(file,file)
    if original.is_relative_to(VOC/'code'):
        candidates = [VOC/'build/voc-ninja/build.ninja']
    else:
        candidates = [parent/name for parent in file.parents
                      for name in ('compile_commands.json','build/compile_commands.json')]
    for path in candidates:
        try:
            records = database(path,path.stat().st_mtime_ns)
            if original in records:
                args,directory,modmap = records[original]
                return extract(args,directory,path,modmap)
        except (OSError,ValueError,KeyError,TypeError):
            continue
    return default_environment()


def default_environment():
    return Environment(('/DNOMINMAX','/DNDEBUG','/DWIN32','/D_WINDOWS'),
                       msvc_stl=os.name=='nt')


@lru_cache(maxsize=2)
def object_targets(build,stamp):
    text = build.read_text(encoding='utf-8-sig',errors='replace')
    pattern = r'(?m)^build [^\n]*?\.obj: (CXX_COMPILER\S*) (.+?) (?:\||$)'
    targets = {}
    for match in re.finditer(pattern,text):
        source = Path(match[2].replace('$:',':').replace('$ ',' '))
        targets[source] = match[1]
    return targets


def project_targets():
    build = VOC/'build/voc-ninja/build.ninja'
    try:
        return object_targets(build,build.stat().st_mtime_ns)
    except OSError:
        return {}


def project_sources():
    build = VOC/'build/voc-ninja/build.ninja'
    try:
        records = database(build,build.stat().st_mtime_ns)
        files = {file:None for file in records if file.suffix in ('.ixx','.cppm','.cpp','.cc','.cxx')
                 and (file.is_relative_to(VOC/'code') or
                      file.suffix=='.ixx' and file.is_relative_to(build.parent))}
        # Optional targets (e.g. tests) may import providers outside the
        # current Ninja configuration. Never descend into VS output trees.
        import os
        for folder,dirs,names in os.walk(VOC/'code'):
            dirs[:] = [d for d in dirs if d not in ('.vs','.git','out','build','btest')]
            for name in names:
                if name.endswith(('.ixx','.cppm')):
                    files[Path(folder)/name] = None
        return tuple(files)
    except OSError:
        return ()


@lru_cache(maxsize=1)
def system_roots():
    return paths.implicit_roots(None,'')[0]


@lru_cache(maxsize=2)
def manifest_roots(build,stamp):
    roots = {p for args,folder,_ in database(build,stamp).values()
             for p in extract(args,folder,build).includes}
    return tuple(sorted(roots))


def external_header(file,relative,profile):
    if relative.anchor or '..' in relative.parts:
        return None
    if profile.msvc_stl:
        for root in profile.system:
            if (root/relative).is_file():
                return root/relative
    if file.is_relative_to(VOC/'code'):
        # Header-only and optional targets can be absent from the active
        # database. Resolve an omitted search path only for a unique file.
        build = VOC/'build/voc-ninja/build.ninja'
        if build.is_file():
            roots = manifest_roots(build,build.stat().st_mtime_ns)
            hits = {(p/relative).resolve() for p in roots if (p/relative).is_file()}
            if len(hits)>1 and file.suffix.lower() in ('.h','.hpp','.hxx'):
                # Consumers of a private header can disambiguate different
                # installations of a library exposing identical include names.
                selected = set()
                for unit in database(build,build.stat().st_mtime_ns):
                    if unit.parent!=file.parent or not unit.is_file():
                        continue
                    if not any(m[1]=='"' and m[2]==file.name for m in
                               INCLUDE.finditer(uncomment(unit.read_text(encoding='utf-8-sig',errors='replace')))):
                        continue
                    for p in environment(unit).includes:
                        if (p/relative).resolve() in hits:
                            selected.add((p/relative).resolve())
                            break
                if selected:
                    hits = selected
            if len(hits)==1:
                return hits.pop()
        if relative.name.startswith('mkl'):
            intel = Path('C:/Program Files (x86)/Intel/oneAPI/mkl')
            return next((p/relative for p in sorted(intel.glob('*/include'),reverse=True)
                         if (p/relative).is_file()),None)
    return None


def uncomment(body):
    # A directive inside a block comment or a raw string is not a directive.
    from cpp23_syntax import LEX
    body = re.sub(r'\\\r?\n','',body)
    if '/*' not in body and 'R"' not in body:
        return body
    parts = []
    prev = 0
    for m in LEX.finditer(body):
        if m[0].startswith('/*') or '\n' in m[0]:
            parts.extend((body[prev:m.start()],' '+'\n'*m[0].count('\n')))
            prev = m.end()
    return ''.join(parts)+body[prev:]


@lru_cache(maxsize=64)
def macro_lines(path,stamp):
    return path.read_text(encoding='utf-8-sig',errors='replace').split('\n')


def vendor_macros(path,text):
    """Read only compiler-witnessed object macros expanding to ABI annotations."""
    from hashlib import sha256
    from cpp_saved_links import read
    source = Path(path).absolute()
    file = sources().get(source,source)
    if not file.is_relative_to(VOC/'code'):
        return {}
    cache = SNAPSHOT/'voc-f12/bindings'/(file.relative_to(VOC/'code').as_posix()+'.json')
    result = {}
    try:
        digest,inputs,links,*_ = read(cache,cache.stat().st_mtime_ns)
        original = file.read_text(encoding='utf-8-sig')
        if sha256(original.encode()).hexdigest()!=digest:
            return {}
        edited = text.replace('\r\n','\n')
        if edited!=original:
            def directives(s):
                return re.findall(r'(?m)^[ \t]*#[^\n]*',uncomment(s))
            if directives(original)!=directives(edited):
                return {}
        valid = {p:(ns,size) for p,ns,size in inputs if p.is_absolute() and not p.drive.startswith('\\\\')}
        candidates = {}
        occurrences = {}
        for (row,column,name),hits in links.items():
            occurrences.setdefault(name,set()).add((row,column))
            if len(hits)!=1 or name in candidates or not name.isidentifier():
                continue
            p,line,col,alias = hits[0]
            if alias or p==file or p not in valid or p.suffix.lower() not in ('.h','.hpp','.hxx'):
                continue
            candidates[name] = (p,line)
        stamps = {}
        for name,(p,line) in candidates.items():
            if p not in stamps:
                st = p.stat()
                stamps[p] = (st.st_mtime_ns,st.st_size)
            if stamps[p]!=valid[p]:
                continue
            body = macro_lines(p,stamps[p])[line]
            match = re.fullmatch(r'\s*#\s*define\s+(\w+)\s+(.+?)\s*',body)
            if not match or match[1]!=name:
                continue
            value = match[2]
            if re.fullmatch(r'_{1,2}(?:cdecl|stdcall|fastcall|vectorcall|thiscall)',value):
                kind = 'CallingConventionSpecifier'
            elif re.fullmatch(r'(?:__declspec|__attribute__)\s*\([\w (),]+\)',value):
                kind = 'DeclspecSpecifier' if value.startswith('__declspec') else 'AttributeSpecifier'
            else:
                continue
            if not re.search(r'(?m)^\s*#\s*(?:define|undef)\s+'+re.escape(name)+r'\b',text):
                result[name] = (kind,value,str(p),line+1,occurrences[name] if edited==original else None)
    except (OSError,IndexError,ValueError,KeyError,TypeError):
        return {}
    return result


def find_header(file,relative,quoted,profile,parents=(),watch=None):
    for path,external in paths.candidates(file,relative,quoted,profile,parents):
        stamp=paths.revision(path)
        if watch is not None:watch[path]=stamp
        if stamp and path.is_file():return path,external
    if file.is_relative_to(VOC/'code'):
        p=external_header(file,relative,profile)
        if p:return p,True
    return None,False


@lru_cache(maxsize=768)
def header_facts(path,stamp):
    """Cache only lexical directives. Search order, macros and guards remain per TU."""
    data=path.read_bytes()
    if paths.revision(path)!=stamp:raise OSError('header changed during read')
    body=uncomment(data.decode('utf-8-sig'))
    guarded=bool(re.search(r'(?m)^\s*#\s*pragma\s+once\b',body) or
                 re.search(r'(?m)^#ifndef\s+(\w+)\s*\n#define\s+\1\b',body))
    facts=[]
    for line in body.splitlines():
        include=INCLUDE.match(line.lstrip())
        if include:facts.append((None,include[1],include[2]))
        elif DIRECTIVE.match(line) or re.match(r'^\s*#\s*pragma\s+once\b',line):facts.append(line)
    return len(data),guarded,tuple(facts)


def header_directives(file,text,tokens,profile,headers,external=None,watch=None):
    """Project headers supply conditional macros to the fast parser. The
    explicit MSVC path processes whole headers, including SDK declarations."""
    # SDK trees belong to the compiler pass. Do not recursively expand
    # thousands of external headers on every editor keystroke.
    if external is None:
        external = {}
    def imported(path,depth):
        external[path] = min(depth,external.get(path,depth))
        if profile.msvc_stl and path.name in ('cinttypes','inttypes.h'):
            return STL_SWITCHES+inttypes_macros()
        if profile.msvc_stl and path.name in STL_HEADERS:
            return STL_SWITCHES
        return ''

    seen = set()
    budget = 4*1024*1024
    def header(match,stack):
        nonlocal budget
        current=stack[-1] if stack else file
        parents=tuple(p.parent for p in reversed((file,*stack[:-1]))) if stack else ()
        path,is_external=find_header(current,Path(match[2]),match[1]=='"',profile,parents,watch)
        if not path:return None
        if path in stack or path in seen:return ''
        if (is_external or len(stack)>=24 or
                file.is_relative_to(VOC/'code') and not path.is_relative_to(VOC)):
            return imported(path,len(stack)+1)
        try:
            stamp=watch.get(path) if watch is not None else None
            stamp=stamp or paths.revision(path)
            if not stamp or stamp[1]>budget:return imported(path,len(stack)+1)
            size,guarded,facts=header_facts(path,stamp)
            budget-=size
            headers[path]=min(len(stack)+1,headers.get(path,100))
        except (OSError,UnicodeError):
            return imported(path,len(stack)+1)
        if guarded:seen.add(path)
        lines=[]
        for line in facts:
            if isinstance(line,tuple):lines.append(header(line,stack+(path,)) or '')
            elif DIRECTIVE.match(line):lines.append(line)
        return '\n'.join(lines)
    for value in profile.forced:
        body=header((None,'"',value),())
        if body:yield 0,0,body+'\n'
    # Header units contribute declarations but do not textually include their body.
    for m in re.finditer(r'(?m)^[ \t]*(?:export\s+)?import\s*([<"])([^>"\n]+)[>"]\s*;',text):
        p,_=find_header(file,Path(m[2]),m[1]=='"',profile,watch=watch)
        if p:external[p]=1
    for m in re.finditer(r'__has_include\s*\(\s*([<"])([^>"\n]+)[>"]\s*\)',text):
        find_header(file,Path(m[2]),m[1]=='"',profile,watch=watch)
    for token in tokens:
        if token[0]=='#':
            match = INCLUDE.match(text,token.start())
            if match:
                body = header(match,())
                if body is not None:
                    yield match.start(),match.end(),body
