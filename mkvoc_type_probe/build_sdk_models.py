"""Index SDK protocol witnesses selected by the compiler, independent of benchmark positions."""
from collections import defaultdict
from hashlib import sha256
from pathlib import Path
import itertools
import json
import re

from build_std_headers import FOLDER, MANIFEST, PCH
from cpp_clang_api import runtime

INDEX = FOLDER/'models.json'
SOURCE = FOLDER/'models.cpp'
RELEASE = FOLDER/'models-release.cpp'
INTEGERS = ('signed char','unsigned char','short','unsigned short','int','unsigned int','long long','unsigned long long')


class Models:
    def __init__(self,debug):
        self.debug = debug
        self.lines = ['#define _ITERATOR_DEBUG_LEVEL 2'] if debug else []
        self.lines += ['#include <intrin0.h>', '#include <__msvc_all_public_headers.hpp>', '#include <safeint.h>',
                      '#undef min', '#undef max', 'namespace kwon_models {', 'using namespace std;', 'namespace si = msl::utilities::details;']
        self.calls = {}

    def record(self, group, word, expression, alias=False):
        rhs = 'typename '+expression if alias else 'decltype('+expression+')'
        src = f'using Test{len(self.lines)} = {rhs};'
        col = re.search(r'\b'+re.escape(word)+r'\b',src).start()+1
        self.lines.append(src)
        self.calls[len(self.lines)] = (col, group, word)

    def methods(self, group, types, methods):
        for ty, method in itertools.product(types, methods):
            self.record(group, method.split('(')[0], f'declval<{ty}&>().{method}')

    def aliases(self, group, types, names):
        for ty, name in itertools.product(types, names.split()):
            self.record(group, name, f'{ty}::{name}', True)

    def numbers(self):
        # Plain char, native wchar_t and long have separate NumericType
        # specializations even when their widths match another integer type.
        for ty in (*INTEGERS,'char','wchar_t','long','unsigned long'):
            self.record('storage','isInt',f'si::NumericType<{ty}>::isInt')
            self.lines.append(f'static_assert(si::NumericType<{ty}>::isInt);')
        helpers = {'Cast':'SafeCastHelper', 'Subtract':'SubtractionHelper', 'Multiply':'MultiplicationHelper',
                   'Divide':'DivisionHelper', 'Modulus':'ModulusHelper', 'Addition':'AdditionHelper', 'IsEquals':'EqualityTest'}
        for op, helper in helpers.items():
            types = INTEGERS + (('bool',) if op=='Cast' else ())
            for left, right in itertools.product(types, repeat=2):
                extra = '' if op=='IsEquals' else ',si::SafeIntErrorPolicy_NoThrow'
                expr = f'&si::{helper}<{left},{right}{extra}>::{op}'
                self.record('numeric', op, expr)
                if left!='bool' and right!='bool' and op=='Cast':
                    self.record('integer',op,expr)
                if left==right:
                    self.record('same', op, expr)
                if op=='Cast' and right!='bool' and left in ('signed char','unsigned char','unsigned short'):
                    self.record('cast-'+left, op, expr)
        for ty, cv, order, op in itertools.product((*INTEGERS[::2], 'float','int*'), ('','volatile '),
                                                   ('',',memory_order_relaxed'), ('fetch_add','fetch_sub')):
            group = 'atomic'+('-volatile' if cv else '')+('-order' if order else '')
            self.methods(group, [f'{cv}atomic<{ty}>'], [f'{op}(1{order})'])
            if not cv and not order and ty!='int*':
                self.methods('atomic-scalar', [f'atomic<{ty}>'], [f'{op}(1)'])

    def containers(self):
        dynamic = ['vector<int>','vector<bool>','deque<int>','list<int>','string']
        seq = [*dynamic, 'forward_list<int>', 'span<int>', 'string_view', 'array<int,4>']
        associative = ['map<int,int>', 'set<int>', 'unordered_set<int>', 'unordered_map<int,int>']
        ranges = [*seq, *associative, 'ranges::empty_view<int>','ranges::single_view<int>']
        for cv in ('','const '):
            for ty in ranges:
                self.methods('range',[cv+ty], ['begin()', 'end()'])
                if ty not in ('forward_list<int>',):
                    self.methods('range',[cv+ty], ['size()'])
                if ty in seq and ty not in ('list<int>','deque<int>','vector<bool>','forward_list<int>'):
                    self.methods('range',[cv+ty], ['data()'])
                if ty in seq and ty!='forward_list<int>' or ty in associative[:2]:
                    self.methods('range',[cv+ty], ['rbegin()', 'rend()'])
                if ty in seq+associative and ty!='vector<bool>':
                    self.methods('unchecked',[cv+ty], ['_Unchecked_begin()', '_Unchecked_end()'])
        self.methods('capacity',['vector<int>','vector<bool>','string'],['reserve(1)','capacity()','max_size()'])
        self.methods('append',dynamic[:-1],['emplace_back(1)'])
        self.methods('append',dynamic,['push_back(1)','push_back(declval<const int&>())'])
        for ty in ('vector<int>','vector<bool>','deque<int>'):
            self.methods('flat',[ty],['size()',f'insert(declval<{ty}&>().end(),declval<{ty}::value_type&&>())'])
            if ty.startswith('vector'):
                self.methods('merge',[ty],['begin()', 'push_back(declval<int&>())',
                             f'insert(declval<{ty}&>().begin(),declval<{ty}::value_type&>())'])
        self.record('pair','swap','declval<pair<int,int>&>().swap(declval<pair<int,int>&>())')
        for ty in dynamic+associative:
            value = f'{ty}::value_type'
            pos = f'declval<{ty}&>().end()'
            self.methods('position',[ty],['end()'])
            for ref in ('&&','const&'):
                elem = f'declval<{value} {ref}>()'
                if ty in dynamic[:-1]:
                    self.methods('position',[ty],[f'emplace({pos},{elem})'])
                self.methods('hint',[ty],[f'insert({pos},{elem})'])
        self.aliases('container', dynamic+associative, 'allocator_type value_type')
        self.aliases('asan',['vector<int>','vector<bool>','string'], 'value_type')
        self.aliases('stringoid',['string_view','string'],'value_type')
        self.methods('nondefault-allocator', ['_Crt_allocator<int>', '_Parallelism_allocator<int>',
                     'pmr::polymorphic_allocator<int>', 'scoped_allocator_adaptor<allocator<int>>'],
                     ['deallocate(declval<int*>(),1)'])
        self.methods('crt-allocator',['std::_Crt_allocator<int>'],['deallocate(declval<int*>(),1)'])
        self.aliases('allocator',['allocator<int>','pmr::polymorphic_allocator<int>'],'value_type')
        self.methods('allocator',['allocator<int>','pmr::polymorphic_allocator<int>','scoped_allocator_adaptor<allocator<int>>'],
                     ['allocate(1)','deallocate(declval<int*>(),1)'])

    def iterators(self):
        iters = [f'{s}::{k}' for s in ('vector<int>','deque<int>','list<int>','forward_list<int>','string',
                  'array<int,4>','span<int>','string_view','set<int>','map<int,int>') for k in ('iterator','const_iterator')]
        for it in iters:
            if it=='span<int>::const_iterator': continue
            self.aliases('iter', [it], 'value_type difference_type pointer reference iterator_category')
            self.aliases('traits', [f'iterator_traits<{it}>'], 'iterator_category value_type difference_type')
            self.methods('iter',[it],['_Unwrapped()'])
            self.methods('iter',[it],[f'_Seek_to(declval<{it}&>()._Unwrapped())'])
            if it.split('::')[0] in ('vector<int>','span<int>','string','string_view','deque<int>'):
                self.methods('iter',[it],['_Verify_offset(0)'])
        checked = ('vector<int>', 'vector<bool>', 'deque<int>', 'list<int>', 'string','string_view','span<int>','filesystem::path','set<int>','flat_map<int,int>')
        if self.debug:
            self.aliases('marker',['vector<bool>::const_iterator'],'_Prevent_inheriting_unwrap')
            self.record('verify','_Verify_range','_Verify_range(declval<const vector<int>::reverse_iterator&>(),'
                        'declval<const vector<int>::reverse_iterator&>())')
        for ty in checked if self.debug else ():
            it = ty+'::iterator'
            self.record('verify','_Verify_range',f'_Verify_range(declval<const {it}&>(),declval<const {it}&>())')
        self.aliases('traits',['iterator_traits<int*>'], 'iterator_category difference_type value_type')
        self.aliases('concept', ['vector<int>::iterator','span<int>::iterator','string::iterator','string_view::iterator',
                                 'array<int,4>::iterator'], 'iterator_concept')
        self.aliases('element',['unique_ptr<int>', 'unique_ptr<int[]>','shared_ptr<int>','span<int>'], 'element_type')
        self.aliases('both',['span<int>'], 'element_type value_type')
        self.methods('path',['wstring::const_iterator'],['_Unwrapped()'])
        self.methods('seek',['flat_map<int,int>::iterator'],
                     ['_Seek_to(declval<flat_map<int,int>::iterator&>()._Unwrapped())'])
        self.methods('seek',['filesystem::path::iterator'],['_Seek_to(declval<filesystem::path::iterator&>()._Unwrapped())'])
        for ty in ('move_sentinel<vector<int>::iterator>', 'move_sentinel<deque<int>::iterator>'):
            for cv, category in (('const ','&'),('','&&')):
                self.record('sentinel'+category,'_Unwrapped', f'declval<{cv}{ty}{category}>()._Unwrapped()')
        for cv in ('','const '):
            self.methods('zip',[cv+'ranges::zip_view<ranges::single_view<int>>'],['end()'])
        self.record('adjacent','base','declval<ranges::adjacent_view<ranges::single_view<int>,1>&&>().base()')
        for ty in ('ranges::empty_view<int>','ranges::single_view<int>'):
            self.record('tiny','size',ty+'::size()')

    def operations(self):
        self.methods('lock',['mutex','recursive_mutex','timed_mutex','recursive_timed_mutex','shared_mutex','shared_timed_mutex'],
                     ['lock()', 'unlock()', 'try_lock()'])
        self.methods('unique',['const unique_ptr<int>','const unique_ptr<int[]>'], ['get()'])
        self.methods('reset',['unique_ptr<int>','unique_ptr<int[]>','shared_ptr<int>'],['reset(declval<int*>())'])
        self.methods('reset',['shared_ptr<int>'],['reset(declval<int*>(), default_delete<int>{})',
                     'reset(declval<int*>(),default_delete<int>{},allocator<int>{})'])
        engines = ['minstd_rand','mt19937','ranlux24_base','ranlux24','knuth_b','independent_bits_engine<mt19937,8,unsigned>']
        self.aliases('engine',engines,'result_type')
        self.methods('engine',engines,['min()','max()','seed(declval<seed_seq&>())'])
        self.methods('urbg',['random_device'],['min()','max()'])
        self.methods('calendar',['chrono::'+t for t in ('day','month','year','weekday','weekday_indexed','weekday_last',
                     'month_day','month_day_last','month_weekday','month_weekday_last','year_month','year_month_day',
                     'year_month_day_last','year_month_weekday','year_month_weekday_last')],['ok()'])
        for ty in (*INTEGERS,'float','double','int*'):
            for word in ('_Min','_Max'):
                self.record('vectorized',word,f'std::_Minmax_vectorized(declval<{ty}*>(),declval<{ty}*>()).{word}')
        for ty in ('float','double','long double'):
            self.record('real','max',f'(numeric_limits<{ty}>::max)()')
        self.methods('mapping',[f'{layout}::mapping<extents<size_t,2>>' for layout in
                      ('layout_left','layout_right','layout_stride')],['is_exhaustive()'])
        self.methods('trace-parse', ['formatter<stacktrace_entry>', 'formatter<stacktrace>'],
                     ['parse(declval<format_parse_context&>())'])
        for ty in ('char','wchar_t'):
            self.methods('debug-format',[f'formatter<{ty}*,{ty}>',f'formatter<{ty}[3],{ty}>'],['set_debug_format()'])
            ctx = '' if ty=='char' else 'w'
            for value in ['bool','int',ty,ctx+'string',ctx+'string_view','const '+ty+'*','vector<int>','chrono::year','pair<int,int>']:
                methods = [f'parse(declval<{ctx}format_parse_context&>())',f'format(declval<{value}&>(),declval<{ctx}format_context&>())']
                fmt = f'formatter<{value},{ty}>'
                self.methods('format',[fmt],methods)
                if value=='bool': self.methods('bit-format',[fmt],methods)
                if value=='vector<int>': self.methods('sequence-format',[fmt],methods)
                if value in (ctx+'string',ctx+'string_view'):
                    self.methods('text-format',[fmt],methods)
                    self.methods('view-debug' if 'view' in value else 'string-debug',[fmt],['set_debug_format()'])
                if value in (ty,ctx+'string',ctx+'string_view','const '+ty+'*'):
                    self.methods('debug-format',[fmt],['set_debug_format()'])

    def render(self):
        self.numbers()
        self.containers()
        self.iterators()
        self.operations()
        return '\n'.join([*self.lines, '}', ''])


def generate():
    revision = PCH.stat().st_mtime_ns
    key = sha256(Path(__file__).read_bytes()+str(revision).encode()).hexdigest()
    if INDEX.exists() and SOURCE.exists() and RELEASE.exists():
        archive = json.loads(INDEX.read_bytes())
        if archive.get('key')==key and [p['digest'] for p in archive['profiles']]==[
                sha256(path.read_bytes()).hexdigest() for path in (RELEASE,SOURCE)]:
            return
    info = json.loads(MANIFEST.read_bytes())
    profiles = [collect(info, path, checked) for path,checked in ((RELEASE,False),(SOURCE,True))]
    if PCH.stat().st_mtime_ns!=revision or any(Path(p).stat().st_mtime_ns!=s for p,s in info['inputs'].items()):
        raise ValueError('SDK changed during protocol indexing')
    tmp = INDEX.with_suffix('.tmp')
    tmp.write_text(json.dumps(dict(pch=revision,key=key,files=list(info['inputs']),profiles=profiles)),encoding='utf8')
    tmp.replace(INDEX)


def collect(info, path, checked):
    model = Models(checked)
    path.write_text(model.render(),encoding='utf8')
    _,ci,index = runtime()
    tu = index.parse(str(path),args=info['args']+(['-D_DEBUG'] if checked else []), options=1)
    errors = [str(d) for d in tu.diagnostics if d.severity>=ci.Diagnostic.Error]
    if errors: raise ValueError('\n'.join(errors[:12]))
    paths = {Path(p):n for n,p in enumerate(info['inputs'])}
    records = defaultdict(set)
    missing = []
    for line,(col,group,word) in model.calls.items():
        ref = ci.Cursor.from_location(tu,tu.get_location(str(path),(line,col))).referenced
        if not ref or not ref.location.file or ref.spelling!=word or Path(str(ref.location.file)) not in paths:
            missing.append((line,word,str(ref and ref.spelling)))
            continue
        definition = ref.get_definition()
        if not definition and ref.kind.name in ('CXX_METHOD','FUNCTION_TEMPLATE','FUNCTION_DECL'):
            # Instantiated member template cursors can stop at the class
            # declaration. The primary declaration knows its out-of-line body.
            primary = ci.Cursor.from_location(tu,ref.location)
            if primary and primary.spelling==word and primary.kind.name in ('CXX_METHOD','FUNCTION_TEMPLATE','FUNCTION_DECL'):
                definition = primary.get_definition()
        if definition and definition.spelling==word and definition.location.file and Path(str(definition.location.file)) in paths:
            ref = definition
        pos = ref.location
        records[group,word].add((paths[Path(str(pos.file))],pos.line,pos.column))
    if missing: raise ValueError((len(missing),missing[:12]))
    print(path.name,'Compiled model expressions',len(model.calls),'protocol members',len(records))
    return dict(debug=checked,digest=sha256(path.read_bytes()).hexdigest(),
                rows=[[g,w,sorted(v)] for (g,w),v in sorted(records.items())])


if __name__=='__main__':
    generate()
