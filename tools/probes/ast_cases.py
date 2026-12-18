"""Small syntax-only controls for the source AST. No includes, linker or target execution."""

examples = {
 "size_suffix": "auto n = 123uz; auto m = 42z;",
 "explicit_this":"struct S{auto f(this S& self){return self;}};",
 "consteval_if":"constexpr int f(){if consteval{return 1;}else{return 2;}}",
 "neg_consteval":"constexpr int f(){if !consteval{return 1;}else{return 2;}}",
 "subscript":"auto f(){return a[foo(x,y),(x,y), z];}",
 "static_ops":"struct S { static int operator[](int,int); static bool operator()(int); };",
 "static_lambda":"auto f=[] static {return 42;};",
 "attr_lambda":"auto f=[] [[nodiscard]] {return 1;};",
 "auto_copy":"auto f(int x){return auto(x);}",
 "auto_init":"auto f(int x){return auto{x};}",
 "alias_init":"int f(){if(using T=int; true) return T{}; return 1;}",
 "end_label":"void f(){end:}",
 "assume":"void f(int v){[[assume(v>0)]];}",
 "static_constexpr":"constexpr int f(){static constexpr int a=4;return a;}",
 "elifdef":"#define YES\n#if 0\nvoid broken(;\n#elifdef YES\nint yes;\n#endif\n",
 "elifndef":"#if 0\nvoid broken(;\n#elifndef NO\nint works;\n#endif\n",
 "warning":"#warning Probe\nint k;",
 "named_escape":r'auto c=U"\N{GREEK SMALL LETTER PI}";',
 "delim_escape":r'auto c=U"\u{03C0}";',
 "unicode":"int 音量 = 42;",
 "requires":"template<class T> concept C=requires(T a){a.f();}; template<C T> auto f(T v) requires C<T>{return v.f();}",
 "coroutine":"Task f(){co_await event(); co_return 1;}",
 "nested_alias":"using A=std::expected<std::optional<X>,std::string>; using View=decltype(title())::View;",
 "template_lambda":"auto f=[]<class... T>(T... v){return (v + ...);};",
 "explicit_inst":"template<class T>struct C{ T x; }; template struct C<int>;",
 "designated":"auto foo(){return X{.x=1,.y=2};}",
 "msvc":"__declspec(dllexport) int __cdecl func(int x) { return x; }",
 "partitions":"export module xx:part;\nexport import :common;\n",
 "fragment":"module;\nexport module xx;\nmodule :private;\n",
 'empty_subscript':'auto f(){return a[/*comment*/];}',
 'comma_subscript':'auto f(){return a[(x,y)];}',
 'attr_lambda_params':'auto f=[] [[nodiscard]] (int x) {return x;};',
 'static_template_lambda':'auto f=[]<class T> static {return T{};};',
 'attr_and_static_lambda':'auto f=[] [[nodiscard]] static {return 1;};',
 'switch_alias':'int f(){switch(using T=int; 1){case 1:return T{};} return 1;}',
 'for_alias':'void f(){for(using T=int; T x : xs) foo(x);}',
 'unicode_alias':'auto f(){ if(using 类型=int;true) return 类型{};return 0;}',
 'nested_templates':'using Nested=std::vector<std::optional<int>>;',
 'ordinary_imports':'import std;\nimport mkui;\nint main(){}',
 'string_and_comment': 'auto s=R"tag([] static [[assume(a)]]; 音量)tag"; // [] mutable \nint next;',
 'member_template':'template<class T> auto f(T& x){return x.template g<Z<int>>();}',
 'user_suffix':'auto f(){return panel["hint"_id];}',
 'braced_subscript':'auto f(){return a[{1},2];}',
 'pack_subscript':'template<class T,class... I> auto f(T& t,I... i){return t[i...];}',
 'paren_subscript':'auto f(){return a[(i, j), g(a,b)];}',
 'multiline_raw':'auto f(){return u8R"end(a\n)b")end";}',

}

# Check structure, including cases where the backend gives no diagnostic for a wrong tree.
required = {
    'size_suffix':'IntLiteralExpression',
    'explicit_this':'ParameterDeclaration',
    'consteval_if':'ConstevalIfStatement',
    'neg_consteval':'ConstevalIfStatement',
    'static_ops':'OperatorFunctionId StaticSpecifier',
    'static_lambda':'LambdaExpression LambdaSpecifier',
    'attr_lambda':'LambdaExpression CxxAttribute',
    'auto_copy':'TypeConstruction',
    'auto_init':'BracedTypeConstruction',
    'alias_init':'IfStatement AliasDeclaration',
    'end_label':'LabeledStatement',
    'assume':'AssumeStatement BinaryExpression',
    'static_constexpr':'StaticSpecifier ConstexprSpecifier',
    'elifdef':'NameId',
    'elifndef':'NameId',
    'warning':'NameId',
    'named_escape':'StringLiteralExpression',
    'delim_escape':'StringLiteralExpression',
    'unicode':'NameId',
    'requires':'RequiresExpression RequiresClause ConceptDefinition',
    'coroutine':'AwaitExpression CoroutineReturnStatement',
    'nested_alias':'DecltypeNestedNameSpecifier SimpleTemplateId',
    'template_lambda':'LambdaExpression RightFoldExpression ParameterPack',
    'explicit_inst':'ExplicitInstantiation',
    'designated':'DesignatedInitializerClause',
    'msvc':'DeclspecSpecifier CallingConventionSpecifier FunctionDefinition',
    'partitions':'ModulePartition ModuleImportDeclaration',
    'fragment':'GlobalModuleFragment PrivateModuleFragment',
    'attr_lambda_params':'CxxAttribute ParameterDeclaration',
    'static_template_lambda':'TypenameTypeParameter LambdaSpecifier',
    'attr_and_static_lambda':'CxxAttribute LambdaSpecifier',
    'switch_alias':'SwitchStatement AliasDeclaration',
    'for_alias':'AliasDeclaration',
    'unicode_alias':'IfStatement AliasDeclaration',
    'nested_templates':'SimpleTemplateId',
    'ordinary_imports':'TranslationUnit ModuleImportDeclaration',
    'string_and_comment':'StringLiteralExpression NameId',
    'member_template':'MemberExpression SimpleTemplateId',
    'multiline_raw':'StringLiteralExpression',
}

indices = {
    'subscript':['foo(x,y)','(x,y)','z'],
    'empty_subscript':[],
    'comma_subscript':['(x,y)'],
    'braced_subscript':['{1}','2'],
    'pack_subscript':['i...'],
    'paren_subscript':['(i, j)','g(a,b)'],
    'user_suffix':['"hint"_id'],
}

spellings = {
    'size_suffix':('IntLiteralExpression',['123uz','42z']),
    'static_ops':('OperatorFunctionId',['operator[]','operator()']),
    'elifdef':('NameId',['yes']),
    'elifndef':('NameId',['works']),
    'unicode':('NameId',['音量']),
    'assume':('BinaryExpression',['v>0']),
    'unicode_alias':('AliasDeclaration',['using 类型=int;']),
    'nested_alias':('DecltypeNestedNameSpecifier',['decltype(title())::']),
    'nested_templates':('SimpleTemplateId',['vector<std::optional<int>>','optional<int>']),
    'ordinary_imports':('ModuleImportDeclaration',['import std;','import mkui;']),
    'user_suffix':('UserDefinedStringLiteralExpression',['"hint"_id']),
    'string_and_comment':('StringLiteralExpression',['R"tag([] static [[assume(a)]]; 音量)tag"']),
    'multiline_raw':('StringLiteralExpression',['u8R"end(a\n)b")end"']),
    'msvc':('CallingConventionSpecifier',['__cdecl']),
    'designated':('DesignatedInitializerClause',['.x=1','.y=2']),
}


def expect(ok,why):
    if not ok:
        raise AssertionError(why)


def run_cases(parser):
    expect(required.keys() | indices.keys() == examples.keys(),'missing case expectations')
    results = {}
    for key,source in examples.items():
        tree = parser.parse(source,'case.cpp').require_clean()
        root = tree.root
        def one(kind):
            nodes = list(root.walk(kind))
            expect(len(nodes)==1,(key,kind,len(nodes)))
            return nodes[0]
        expect([d['category'] for d in tree.diagnostics]==(['warning'] if key=='warning' else []),key)
        counts = tree.summary()['kinds']
        for n in root.walk():
            if n.parent:
                expect(n.parent.start<=n.start<=n.end<=n.parent.end,(key,n.kind,n.text))
            expect(n.start<n.end or n.kind=='Declarator',(key,'empty range',n.kind))
        for kind in required.get(key,'').split():
            expect(kind in counts,(key,kind))
        if key in indices:
            items = one('SubscriptExpression').by_role('indexExpression')
            expect([n.text for n in items]==indices[key],key)
        if key in spellings:
            kind,wanted = spellings[key]
            actual = [n.text for n in root.walk(kind)]
            expect(actual==wanted,(key,actual))
        if key=='explicit_this':
            expect(one('ParameterDeclaration').attrs.get('thisLoc')=='this',key)
        if key in ('neg_consteval','consteval_if'):
            expect(('exclaimLoc' in one('ConstevalIfStatement').attrs)==(key=='neg_consteval'),key)
        if 'attr' in key and 'lambda' in key:
            expect(one('CxxAttribute').role=='frontAttributeList',key)
        if key=='nested_alias':
            expect(tree.at(1,source.rindex('View')+1)[0].kind=='NameId',key)
        if key=='unicode':
            expect(one('NameId').name=='音量',key)
        if key=='string_and_comment':
            expect(tree.adaptations=={'raw_delimiter':1},key)
        results[key] = dict(adaptations=tree.adaptations,subscript_fixes=tree.subscript_fixes,
                            diagnostics=tree.diagnostics)

    broken = 'auto f(){return row(a).children(b, ;}\nint after(){return 2;}'
    tree = parser.parse(broken)
    expect(tree.diagnostics and tree.function('after').return_value().text=='2','recovery')
    results['recovery'] = dict(diagnostics=tree.diagnostics,retained='after')
    prefix = '\tauto f(){return foo("😀中文", '
    tree = parser.parse('// leading\r\n'+prefix+'bar());}\r\n').require_clean()
    n = tree.at(2,len(prefix)+1)[0]
    loc = n.record()['start']
    expect(n.kind=='NameId' and n.text=='bar' and loc==dict(
        line=2,column=len(prefix)+1,utf8=len(prefix.encode()),utf16=len(prefix.encode('utf-16-le'))//2),
        ('source map',loc))
    results['coordinates'] = loc
    return results
