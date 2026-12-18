"""Generate and verify isolated syntax witnesses, independent of compilation scores."""
import sys
from collections import Counter
from time import perf_counter
from corpus import ROOT,OUT,write
from grammar_cases import CASES,INVALID,NESTED
sys.path.insert(0,str(ROOT/'mkvoc_type_probe'))
from cpp_ast import Parser,ParseError
from cpp23_grammar import grammar,DIGEST,URL


def witness(rule,g):
    """Substitute hand-written fragments for mandatory children, omit optionals."""
    overrides = {'$keyword':'int','$identifier-start':'π','$identifier-continue':'π',
                 '$preprocessing-token':'@','$balanced-token':'42','$lparen':'(',
                 '$new-line':'\n','$h-preprocessing-token':'file'}
    parts = []
    for word,nt,opt in rule.atoms:
        if opt:
            continue
        if word.startswith('$'):
            part = overrides.get(word,CASES[rule.name])
        elif nt:
            part = CASES[word]
        else:
            part = word
        if parts and rule.name not in g.lexical and word not in ('lparen','new-line'):
            parts.append(' ')
        parts.append(part)
    return ''.join(parts)


def verify(tree,name,src):
    root = tree.root
    if root.kind!=name or tree.text!=src:
        raise ValueError('Wrong tree or input')
    count = 0
    for n in root.walk():
        if not 0<=n.start<=n.end<=len(src):
            raise ValueError(f'Invalid range for {n.kind}')
        cursor = n.start
        for child in n.children:
            if child.parent!=n or not cursor<=child.start<=child.end<=n.end:
                raise ValueError(f'Misplaced {child.kind} in {n.kind}')
            cursor = child.end
        count += 1
    return count


def check():
    begin = perf_counter()
    g = grammar()
    if CASES.keys()!=g.rules.keys():
        raise ValueError('Sample inventory mismatch '+str(CASES.keys()^g.rules.keys()))
    result = dict(source=URL,sha256=DIGEST,sections=dict(Counter(g.sections.values())))
    errors = []
    def record(group,label,fn):
        bucket = result.setdefault(group,{})
        try:
            bucket[label] = dict(passed=True,**fn())
        except (ParseError,ValueError,OverflowError) as exc:
            bucket[label] = dict(passed=False,error=str(exc))
            errors.append((group,label,str(exc)))
    with Parser() as parser:
        for name,src in CASES.items():
            def example():
                tree = parser.parse_production(src,name)
                return dict(source=src,nodes=verify(tree,name,src),**tree.root.attrs)
            record('manual',name,example)
        for name,rules in g.rules.items():
            for rule in rules:
                src = witness(rule,g)
                def branch():
                    tree = parser.parse_production(src,name,alternative=rule.number)
                    if tree.root.attrs.get('alternative')!=rule.number:
                        raise ValueError('wrong alternative')
                    return dict(source=src,nodes=verify(tree,name,src),**tree.root.attrs)
                record('alternatives',f'{name}/{rule.number}',branch)

        for i,(name,src) in enumerate(INVALID):
            def invalid():
                try:
                    parser.parse_production(src,name)
                except ParseError as exc:
                    if 'budget' in str(exc) or 'Exceeded' in str(exc):
                        raise
                    return dict(source=src,diagnostic=str(exc))
                raise ValueError('unexpectedly accepted '+repr(src))
            record('invalid',f'{name}/{i}',invalid)
        for i,(name,src,expected) in enumerate(NESTED):
            def nested():
                tree = parser.parse_production(src,name)
                missing = set(expected.split())-{n.kind for n in tree.root.walk()}
                if missing:
                    raise ValueError('Missing descendants '+str(missing))
                return dict(source=src,nodes=verify(tree,name,src),expected=expected)
            record('nested',f'{name}/{i}',nested)
        record('integration','editor_selection',lambda: editor_selection(parser))
        for kind in ('macro_origin','macro_expression','macro_condition','recovery','lexical_ranges',
                     'omitted','declaration','inactive','file_builtin','wrong_macro','logical_location',
                     'missing_endif','double_else','wrong_arity','nested_line','empty_variadic'):
            record('integration',kind,lambda: projection_case(parser,kind))
        def budget():
            try:
                parser.parse_production('int x;',limit=10)
            except ParseError as exc:
                if 'Exceeded' in str(exc):
                    return dict(diagnostic=str(exc))
                raise
            raise ValueError('grammar state limit was ignored')
        record('integration','budget',budget)
    groups = ('manual','alternatives','invalid','nested','integration')
    result['totals'] = {k:dict(passed=sum(row['passed'] for row in result[k].values()),
                              total=len(result[k])) for k in groups}
    result['seconds'] = round(perf_counter()-begin,3)
    write(OUT/'grammar-coverage.json',result)
    for group,label,error in errors[:35]:
        print(group,label,error)
    print(result['totals'],result['seconds'])
    if errors:
        raise SystemExit(1)


def projection_case(parser,kind):
    from semantic_server import Project
    path = OUT/'controls'/(kind+'.cpp')
    sources = {
        'recovery':'#define GOOD 7\nint before=GOOD;\nint broken = ;\nint after=42;',
        'lexical_ranges':'auto x=U"\\x{41}";\nauto n=12\\\n34uz;',
        'omitted':'using V = int;\nvoid f(int, int*, int (&)[3]);',
        'declaration':'struct X { int n; const Foo value; }; unsigned long index;',
        'inactive':'#define ON\n#ifdef ON\nint active;\n#else\nint inactive = ;\n#endif\n',
        'file_builtin':'const char* f = __FILE__;\nint line = __LINE__;\n',
        'wrong_macro':'#define VALUE 12\n#error stop\nint n=VALUE;\n',
        'logical_location':'#define FILE_TOKEN "mapped.cpp"\n#line 420 FILE_TOKEN\n'
                           'const char* file=__FILE__; int x=__LINE__;',
        'missing_endif':'#ifdef ENABLE\nint val;\n',
        'double_else':'#if 1\nint a;\n#else\nint b;\n#else\nint c;\n#endif\n',
        'wrong_arity':'#define SINGLE(x) x\nint n=SINGLE(1,2);',
        'nested_line':'#define SITE __LINE__\nint a=SITE;\n\nint b=SITE;',
        'empty_variadic':'#define CALL(...) f(1 __VA_OPT__(,) __VA_ARGS__)\nint n=CALL();',
    }
    src = sources[kind] if kind in sources else path.read_text(encoding='utf8')
    negative = dict(wrong_macro='active #error',missing_endif='missing #endif',
                    double_else='unexpected #else',wrong_arity='wrong arity')
    if kind=='recovery' or kind in negative:
        try:
            parser.parse_source(src,path)
        except ParseError as exc:
            if kind in negative and negative[kind] in str(exc):
                return dict(source=src,diagnostic=str(exc))
            if kind!='recovery':
                raise
        else:
            raise ValueError('strict source parsing masked a deliberate error')
    tree = parser.parse_source(src,path,recover=kind=='recovery')
    nodes = list(tree.root.walk())
    for n in nodes:
        if n.parent and not n.parent.start<=n.start<=n.end<=n.parent.end:
            raise ValueError(f'bad parent range {n.kind}')
    terminals = [n for n in nodes if n.kind=='terminal']
    text = lambda name:[n.text for n in nodes if n.kind==name]
    if kind=='macro_origin':
        project = Project(parser,'')
        result = project.request(dict(op='expandedAst',path=str(path),version=1,
                         files=[dict(path=str(path),version=1,text=src)]))
        selected = [n for n in result['nodes'] if n['attributes'].get('expandedText')=='fun_right']
        ok = (any(n['start']['line']==3 for n in selected)
              and [(n.line,n.text) for n in tree.root.walk('integer-literal')
                   if n.attrs.get('argument')]==[(2,'11'),(3,'22')]
              and [n.text for n in terminals if n.attrs.get('argument')]==['1','1','2','2'])
    elif kind=='macro_expression':
        ok = (any(n.expanded=='join' and n.text.startswith('CALL(') for n in terminals)
              and any(n.text=='value' and n.attrs.get('argument') for n in terminals))
    elif kind=='macro_condition':
        ok = any(n.text=='V' and n.expanded=='2' for n in terminals)
    elif kind=='recovery':
        ok = (len(tree.diagnostics)==1 and text('error-declaration')==['int broken = ;']
              and text('declarator-id')==['before','after'] and tree.diagnostics[0]['span'][0]==3)
    elif kind=='lexical_ranges':
        ok = text('hexadecimal-escape-sequence')==[r'\x{41}'] and text('size-suffix')==['z']
    elif kind=='omitted':
        ast = parser.parse(src,path)
        ok = (ast.recovered_ranges==0 and len([n for n in ast.root.walk() if n.attrs.get('omittedDeclarator')])==2
              and any(n.text=='*' for n in ast.root.walk('Declarator')))
    elif kind=='declaration':
        ok = text('declarator-id')==['n','value','index']
    elif kind=='inactive':
        ok = text('declarator-id')==['active']
    elif kind=='file_builtin':
        ok = any(n.text=='__LINE__' and n.expanded=='2' for n in terminals)
    elif kind=='logical_location':
        ok = (''.join(n.expanded for n in terminals if n.text=='__FILE__')=='"mapped.cpp"'
              and ''.join(n.expanded for n in terminals if n.text=='__LINE__')=='420'
              and all(n.line==3 for n in terminals))
    elif kind=='nested_line':
        ok = [n.expanded for n in terminals if n.text=='SITE']==['2','4']
    elif kind=='empty_variadic':
        ok = ''.join(n.expanded for n in terminals if n.attrs.get('macro'))=='f(1)'
    else:
        ok = False
    if not ok:
        raise ValueError('unexpected structure for '+kind)
    return dict(source=src,nodes=len(nodes),macros=tree.adaptations.get('macro_expansion',0))


def editor_selection(parser):
    from semantic_server import Project
    project = Project(parser,'')
    path = str(OUT/'controls/nested_views.cpp')
    src = '/*\U0001F31F*/ using V = decltype(make(Spec<int>{}))::View;'
    start,end = src.index('decltype'),src.index('::View')
    def point(i):
        return dict(line=0,character=len(src[:i].encode('utf-16-le'))//2)
    req = dict(path=path,version=1,op='grammarEntries',files=[dict(path=path,text=src,version=1)])
    if {e['label'] for e in project.request(req)}!=CASES.keys():
        raise ValueError('editor inventory mismatch')
    req.update(op='grammar',files=[],production='decltype-specifier',
               range=dict(start=point(start),end=point(end)))
    answer = project.request(req)
    node = answer['nodes'][0]
    view = project.request(dict(req,op='editorAst'))['nodes'][0]
    if view['kind']!='DecltypeSpecifier' or view['start']!=node['start'] or view['end']!=node['end']:
        raise ValueError('editor root does not cover the same physical range')
    if ('DecltypeSpecifier' not in node['attributes'].get('sameRange',()) or
            node['start']['utf16']!=point(start)['character'] or node['end']['utf16']!=point(end)['character']):
        raise ValueError('lost selection range or AST correspondence')
    return dict(source=src,root=node)


if __name__=='__main__':
    check()
