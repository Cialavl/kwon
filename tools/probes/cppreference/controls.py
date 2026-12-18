"""Focused C++23 language controls, always scored separately from the reference."""
from hashlib import sha256
import subprocess
from corpus import OUT,put,write,read
from analyze import run,clean,Parser,Unit


DIR = OUT/'controls'
# Each row has a positive expected AST shape. Module names below are unique to
# this project and do not depend on previously installed IFC files.
CASES = {
    'macro_origin': ('FunctionDefinition ReturnStatement', '''
#define FACTORY(n, x) int fun_##n() { return x; }
FACTORY(left, 11)
FACTORY(right, 22)
int both() { return fun_left()+fun_right(); }
'''),
    'macro_expression': ('BinaryExpression CallExpression', '''
#define JOIN(a,b) a ## b
#define CALL(f, ...) f(1 __VA_OPT__(,) __VA_ARGS__)
int join(int a, int b) { return a + b; }
int f(int value) { return CALL(JOIN(jo,in), value); }
'''),
    'macro_condition': ('FunctionDefinition', '''
#define V 2
#if defined(V) && V >= 2
int active() { return V; }
#elifndef V
#error unexpected branch
#endif
'''),
    'constraint_range': ('TypeConstraint ParameterDeclarationClause', '''
template<class T> concept Value = true;
namespace lib {
    template<class T> concept Wrapped = Value<T>;
}
void use(lib::Wrapped auto const& value) {}
'''),
    'variadic': ('VaArgExpression TypeId IdExpression', '''
#include <cstdarg>
double first(int count, ...) {
    va_list args;
    va_start(args, count);
    auto x = va_arg(args, double);
    va_end(args);
    return x;
}
'''),
    'digraph': ('FunctionDefinition SubscriptExpression', '''
int get(const int* a) <% return a<:0:>; %>
'''),
    'concat': ('StringLiteralExpression StringLiteralToken', '''
const char16_t* joined = "ab" /* gap */ u"cd" "ef";
'''),
    'attr_keyword': ('ScopedAttributeToken AttributeUsingPrefix', '''
[[vendor::const]] int annotated();
[[using vendor: hot, const]] int other();
'''),
    'line_control': ('LineDirective SimpleDeclaration', '''
#line 321 "mapped.cpp"
int mapped = __LINE__;
'''),
    'nested_views': ('SimpleTemplateId DecltypeSpecifier AliasDeclaration', '''
template<class T> struct Spec { using View = T; };
template<class T> auto make(T v) { return Spec<T>{}; }
using View = decltype(make(Spec<int>{}))::View;
static_assert(sizeof(View) == sizeof(Spec<int>));
'''),
    'partition': ('ModuleDeclaration ModulePartition ModuleQualifier ExportDeclaration', '''
export module coverage.syntax:detail;
export int twice(int n) { return n*2; }
'''),
    'interface': ('ModuleUnit GlobalModuleFragment ModuleDeclaration ModuleImportDeclaration ExportCompoundDeclaration', '''
module;
#define KWON_BIAS 1
export module coverage.syntax;
export import :detail;
export { inline int add_bias(int x) { return twice(x)+KWON_BIAS; } }
'''),
    'consumer': ('ModuleImportDeclaration ImportName CallExpression', '''
import coverage.syntax;
int use_modules() { return add_bias(2); }
'''),
    'private': ('ModuleUnit PrivateModuleFragment', '''
export module coverage.hidden;
export int api();
module :private;
int api() { return 3; }
'''),
    'attributes': ('AttributeUsingPrefix AttributeDeclaration', '''
[[using vendor: flag, test(42)]] int value{};
[[vendor::marker]];
'''),
    'templates': ('TemplatePackTypeParameter SimpleTemplateId', '''
template<class> struct Cell {};
template<template<class> class... C> struct Group {};
using Data = Group<Cell, Cell>;
'''),
    'concept': ('ConceptDefinition NestedRequirement CompoundRequirement TypeRequirement SimpleRequirement RequiresClause', '''
template<class T> concept Positive = requires(T t) {
    typename T::value_type;
    t.size();
    { t.size() } noexcept;
    requires (sizeof(T) > 0);
};
template<class T> requires Positive<T> auto query(T const& t) { return t.size(); }
'''),
    'constraint': ('TypeConstraint', '''
template<class T> concept Number = sizeof(T) > 0;
template<Number T> constexpr auto echo(T n) { return n; }
Number auto n = echo(1);
'''),
    'literal': ('LiteralOperatorTemplateId LiteralOperatorId', '''
template<char... C> constexpr int operator""_count() { return sizeof...(C); }
static_assert(operator""_count<'3','2'>() == 2);
'''),
    'deducing_this': ('ParameterDeclaration', '''
struct Counter { int n{}; int value(this Counter const& self) { return self.n; } };
static_assert(sizeof(Counter) >= sizeof(int));
'''),
    'evaluation': ('ConstevalIfStatement StaticSpecifier ConstexprSpecifier', '''
constexpr int apply(int n) { if consteval { return n+1; } else { return n; } }
constexpr int cached() { static constexpr int n = 5; return n; }
static_assert(apply(cached()) == 6);
'''),
    'static_ops': ('OperatorFunctionId StaticSpecifier SubscriptExpression', '''
struct Grid {
    static constexpr int operator[](int a, int b) { return a+b; }
    static constexpr int operator()() { return 2; }
};
static_assert(Grid{}[1,2] == 3 && Grid{}() == 2);
'''),
    'static_lambda': ('LambdaExpression LambdaSpecifier CxxAttribute', '''
constexpr auto square = [] [[nodiscard]] (int i) static { return i*i; };
static_assert(square(3)==9);
'''),
    'auto_cast': ('TypeConstruction BracedTypeConstruction', '''
int copy(int n) { return auto(n)+auto{n}; }
'''),
    'size_literal': ('IntLiteralExpression', '''
static_assert(32uz == 32u && 12z == 12);
'''),
    'lifetime': ('ForRangeStatement AliasDeclaration LabeledStatement', '''
int sum() {
    int a[]{1,2,3};
    int total{};
    for (using Element = int; Element item : a) total += item;
    return total;
}
void finish() { end: }
'''),
    'preprocessing': ('StaticAssertDeclaration', '''
#define READY
#if 0
#error inactive
#elifdef READY
static_assert(true);
#else
#error inactive
#endif
'''),
    'escapes': ('StringLiteralExpression', r'''
constexpr auto s = U"\N{GREEK SMALL LETTER PI}\u{03C0}\x{41}\o{101}";
'''),
    'assume': ('AssumeStatement', '''
int positive(int i) { [[assume(i > 0)]]; return i; }
'''),
    'coroutine': ('AwaitExpression YieldExpression CoroutineReturnStatement', '''
#include <coroutine>
struct Sequence {
    struct promise_type {
        Sequence get_return_object() noexcept { return {}; }
        std::suspend_never initial_suspend() noexcept { return {}; }
        std::suspend_never final_suspend() noexcept { return {}; }
        std::suspend_never yield_value(int) noexcept { return {}; }
        void return_void() noexcept {}
        void unhandled_exception() noexcept {}
    };
};
Sequence produce() { co_await std::suspend_never{}; co_yield 3; co_return; }
'''),
    'opaque': ('OpaqueEnumDeclaration UsingEnumDeclaration', '''
enum class Shade : unsigned;
enum class Shade : unsigned { dark, light };
using enum Shade;
'''),
    'exception_spec': ('ThrowExceptionSpecifier', '''
void cleanup() throw() {}
'''),
    'thread': ('ThreadLocalSpecifier ConstinitSpecifier', '''
constinit thread_local int counter{};
'''),
    'fold': ('ParameterPack RightFoldExpression', '''
template<class... T> constexpr auto sum(T... t) { return (t + ...); }
static_assert(sum(1, 2, 3) == 6);
'''),
    'designated': ('DesignatedInitializerClause StructuredBindingDeclaration', '''
struct Position { int x, y; };
int origin() { auto [x, y] = Position{.x = 0, .y = 0}; return x+y; }
'''),
    'file_binding': ('StructuredBindingDeclaration', '''
int coordinates[2]{1,2};
const auto [first, second] = coordinates;
auto& [left, right] = coordinates;
int project() { return first + right; }
'''),
    'qualified_range': ('TypeConstraint AutoTypeSpecifier FunctionDefinition', '''
#include <ranges>
auto first_element(std::ranges::input_range auto& values) {
    return *std::ranges::begin(values);
}
''')
}
INTERFACES = {'partition':'coverage.syntax:detail','interface':'coverage.syntax','private':'coverage.hidden'}
DEPS = {'interface':['partition'],'consumer':['partition','interface']}


def shape_checks(files):
    """Check ownership and exact source ranges in addition to kind counts."""
    with Parser() as parser:
        def tree(key):
            file = files[key]
            return parser.parse(file.read_text(encoding='utf8'),file)
        def spellings(key,kind):
            return [n.text for n in tree(key).root.walk(kind)]
        pack = tree('templates')
        packs = list(pack.root.walk('TemplatePackTypeParameter'))
        bindings = Unit(tree('file_binding'),files['file_binding'])
        arg = next(tree('variadic').root.walk('VaArgExpression'),None)
        line = next(tree('line_control').root.walk('LineDirective'),None)
        concat = next(tree('concat').root.walk('StringLiteralExpression'),None)
        macros = tree('macro_origin')
        params = tree('constraint_range')
        return {
            'macro_origin':[(n.line,n.text) for n in macros.root.walk('FunctionDefinition')][:2]
                           ==[(2,'FACTORY(left, 11)'),(3,'FACTORY(right, 22)')]
                           and [n.text for n in macros.root.walk('IntLiteralExpression')]==['11','22'],
            'macro_expression':any(n.text=='CALL(JOIN(jo,in), value)' for n in
                                   tree('macro_expression').root.walk('CallExpression')),
            'macro_condition':spellings('macro_condition','IntLiteralExpression')==['V'],
            'constraint_range':any(n.text=='lib::Wrapped auto const& value'
                                   for n in params.root.walk('ParameterDeclarationClause')),
            'variadic':arg is not None and arg.text=='va_arg(args, double)'
                       and arg.one('expression').text=='args' and arg.one('typeId').text=='double',
            'digraph':spellings('digraph','SubscriptExpression')==['a<:0:>'],
            'concat':concat is not None and concat.attrs.get('encoding')=='u'
                     and [n.text for n in concat.by_role('literalPart')]==['"ab"','u"cd"','"ef"']
                     and concat.text=='"ab" /* gap */ u"cd" "ef"',
            'line_control':line is not None and line.line==1 and line.attrs.get('logicalLine')==321
                           and line.text=='#line 321 "mapped.cpp"',
            'attr_keyword':spellings('attr_keyword','ScopedAttributeToken')==['vendor::const'],
            'nested_views':any(n.text=='decltype(make(Spec<int>{}))'
                            for n in tree('nested_views').root.walk('DecltypeSpecifier')),
            'templates':len(packs)==1 and packs[0].name=='C' and packs[0].attrs.get('ellipsisLoc')=='...'
                        and packs[0].text=='template<class> class... C',
            'constraint':spellings('constraint','TypeConstraint')==['Number','Number'],
            'qualified_range':spellings('qualified_range','TypeConstraint')==['std::ranges::input_range'],
            'concept':spellings('concept','RequiresClause')==['requires Positive<T>'],
            'file_binding':[s.name for s in bindings.declarations.values() if s.kind=='binding']
                           ==['first','second','left','right'],
            'deducing_this':any(n.attrs.get('thisLoc')=='this' for n in
                                tree('deducing_this').root.walk('ParameterDeclaration')),
            'static_ops':[[a.text for a in n.by_role('indexExpression')] for n in
                          tree('static_ops').root.walk('SubscriptExpression')]==[['1','2']]
        }


def check():
    from native import CL,ENV,FLAGS,PROFILE
    DIR.mkdir(parents=True,exist_ok=True)
    files,results = {},{}
    for name,(expected,code) in CASES.items():
        file = DIR/(name+('.ixx' if name in INTERFACES else '.cpp'))
        raw = code.lstrip().encode('utf8')
        put(file,raw)
        files[name] = file
        options = [str(CL),*FLAGS,'/Fo'+name+'.obj']
        if name in INTERFACES:
            options.extend(['/interface','/ifcOutput',name+'.ifc'])
        deps = DEPS.get(name,[])
        for dep in deps:
            options.extend(['/reference',INTERFACES[dep]+'='+dep+'.ifc'])
        options.append(file.name)
        digest = sha256(raw+repr((PROFILE,options,[results[d]['digest'] for d in deps])).encode()).hexdigest()
        cached = DIR/(name+'.json')
        result = read(cached) if cached.exists() else {}
        if (result.get('digest')!=digest or not (DIR/(name+'.obj')).exists()
                or (name in INTERFACES and not (DIR/(name+'.ifc')).exists())):
            if any(not results[d]['compiled'] for d in deps):
                result = dict(digest=digest,compiled=False,log='Missing prerequisite')
            else:
                proc = subprocess.run(options,env=ENV,cwd=DIR,capture_output=True,
                                      creationflags=subprocess.CREATE_NO_WINDOW,timeout=120)
                result = dict(digest=digest,compiled=proc.returncode==0,
                              log=(proc.stdout+proc.stderr).decode('mbcs','replace')[:1600])
            write(cached,result)
        results[name] = dict(**result,expected=expected.split())
    parsed = run(files,DIR/'analysis.json')
    shapes = shape_checks(files)
    for name,row in results.items():
        ast = parsed[name]
        missing = sorted(set(row['expected'])-ast.get('kinds',{}).keys())
        row.update(clean=clean(ast),missing=missing,ast=ast,shape=shapes.get(name))
        row['passed'] = row['compiled'] and row['clean'] and not missing and row['shape'] is not False
        if not row['passed']:
            print(name,row['compiled'],row['clean'],missing,row['log'][:205],ast.get('first'))
    write(OUT/'controls.json',results)
    print('Controls',len(results),'compiled',sum(r['compiled'] for r in results.values()),
          'full checks',sum(r['passed'] for r in results.values()))
    if not all(r['passed'] for r in results.values()):
        raise ValueError('A directed control failed. See controls.json.')


if __name__=='__main__':
    check()
