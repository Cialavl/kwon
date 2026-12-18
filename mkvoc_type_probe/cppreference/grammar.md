# Kwon 的 C++23 文法树与编辑器 AST

## 怎么看一段代码

本机 [VSIX 0.6.0](../../build/mkvoc_type_probe/vscode/kwon-cpp-ifc-0.6.0.vsix) 提供 **Kwon: 查看 C++23 文法树 (N4950)**。选中 `decltype(make(Spec<int>{}))` 后选“编辑器 AST”，可查看用于绑定的 `DecltypeSpecifier` 子树。再选 `decltype-specifier` 查看同一段源码的文法推导。要查看参与展开的宏，选择“宏展开后的文法树”。扩展使用本机后端、当前文档版本和原文坐标。

| 想看的语法 | 推荐入口 |
| --- | --- |
| `panel["hint"_id]`、`grid[i, j]` | `expression` 或 `postfix-expression` |
| `decltype(make())::View` | `type-id` |
| `using View = decltype(make())::View;` | `alias-declaration` |
| `Box<Box<int>>` | `simple-template-id` |
| `requires(T t) { { t.f() } -> C; }` | `requires-expression` |
| `export module ui.layout:detail;` | `module-declaration` |
| 带预处理指令的原文 | `preprocessing-file` |
| 已预处理的 C++ 翻译单元 | `translation-unit` |

在仓库根目录也可从命令行查询。`--at` 采用从 1 开始的行号和 Unicode 码点列号。`--dump` 展开整棵树并附带父索引。默认使用编辑器 AST。`--expand` 解析宏展开后的整个翻译单元。`--recover` 允许保留带诊断的声明。

```powershell
$python = 'C:\No_Install_Apps\python\.pixi\envs\default\python.exe'
$parser = 'mkvoc_type_probe/cpp_ast.py'
'panel["hint"_id]' | & $python -E -s -B -X utf8 $parser - --production expression --dump
& $python -E -s -B -X utf8 $parser build/cppreference/controls/nested_views.cpp --production translation-unit --at 3 15
& $python -E -s -B -X utf8 $parser build/cppreference/controls/macro_origin.cpp --expand --dump
& $python -E -s -B -X utf8 $parser build/cppreference/src/ex_2efee82d80695c6e.cpp --expand --recover --dump
& $python -E -s -B -X utf8 mkvoc_type_probe/cppreference/project.py grammar
```

## 实现与边界

- [文法加载器](../cpp23_grammar.py)读取 [N4950 附录 A](https://timsong-cpp.github.io/cppwp/n4950/gram) 的固定 HTML，路径为 `build/cppreference/n4950-gram.html`。SHA-256 为 `aa88de2e795c08c008a28a79bc117e19d2539c5890c8124e57fbd0ca3db2a2f1`。357 个定义块合并同名定义、拆分枚举式选项后，有 351 个非终结符、1,074 个候选分支。编号属于本地快照。附录是资料性文法汇总，词法和语义仍有正文规定的限制。
- [记号处理](../cpp23_tokens.py)和[按需解析器](../cpp23_chart.py)使用字符或记号输入。规则支持可选项、空推导、左递归和相互递归。相同名称与区间只保留一条推导。有歧义时，文法树无法代替名称查找。例如 `T<U<V>` 中的 `U<V` 可以读作关系表达式。`--alternative` 只约束最外层分支。内部词法记号可用对应的词法入口继续拆解。
- [编辑器适配](../cpp23_phases.py)把变参类型实参、拼接字面量和行指令映射回原文。`#line` 记录逻辑行号和文件记号，位置查询仍使用物理行号。预处理支持部分本地宏和 MSVC 配置，无法模拟任意宏展开、头文件副作用或标准库实现。
- [源码树接口](../cpp_ast.py)提供 `Parser.parse_production`、`Tree.production` 和 `Parser.parse_source`。[编辑器服务](../semantic_server.py)支持 `editorAst`、`grammarEntries`、`grammar` 和 `expandedAst`。`sameRange` 仅表示源码范围重合。文法查询不会修改普通索引或 F12 目标。编辑器每次严格分析限制为 350,000 个状态，离线检查为 600,000 个。错误恢复另外使用同等上限。
- [展开位置映射](../cpp23_projection.py)调用同一 WASM 前端，比较普通输出与带位置标记的输出。只有去掉标记后记号对应才采用映射。宏体生成的节点落在调用处，可识别的实参保留实参区间。`Node.text` 保留原文，`Node.expanded` 可读取记号的展开拼写。一个调用可以产生多个共享物理区间的记号。[指令处理](../cpp23_directives.py)记录活动定义、逻辑文件名和行号。未重建任意嵌套宏的完整展开栈，也没有展开完整标准库头文件。
- [声明级错误恢复](../cpp23_recovery.py)在严格解析失败后按声明边界重新分析。无法恢复的范围产生 `error-declaration` 节点，保留诊断。恢复不能证明代码合法，未配对的括号可能使恢复区间包含多条声明。

## 怎样复现和解释数字

[交互报告](../../build/cppreference/report.html)末尾可以按名称查看各分支样例和失败源码。`project.py grammar` 复用编译记录和文法缓存，独立于普通编辑器分析。修改编辑器代码后先用 `project.py analyze` 刷新原始样例分析。

| 证据 | 结果 | 检查内容 |
| --- | ---: | --- |
| [手写片段](grammar_cases.py) | 351 / 351 | 每个入口单独解析，检查父子关系和范围 |
| [组合片段](check_grammar.py) | 1,074 / 1,074 | 为每个根分支填入手写子片段，检查实际根分支 |
| 错误片段 | 36 / 36 | 拒绝缺失分隔符、不合法字面量、指令等 |
| 嵌套片段 | 23 / 23 | 不指定分支，检查名字归属、数值后缀、转义和字面量子树 |
| 集成检查 | 18 / 18 | 选区、UTF-16、宏参数、记号拼接、行控制、恢复和状态上限 |
| [独立编译对照](controls.py) | 37 / 37 | MSVC 接受且编辑器树满足样例要求，含兼容语法 |
| 编辑器 AST | 3,179 / 3,183 | 原文获 MSVC 接受，且 Kwon 无语法诊断。其中 3,173 份同时无头文件诊断 |

原文编辑器检查保留 4 项诊断，分别是 [NULL 重定义](../../build/cppreference/src/ex_1372c4bd62767816.cpp)、[动态异常说明](../../build/cppreference/src/ex_cb7f0f438c1a5611.cpp)、[enum class 用于变量声明](../../build/cppreference/src/ex_d24e5e0d9bc06f15.cpp)和[带函数体的纯说明符](../../build/cppreference/src/ex_f7a1e8679d20136f.cpp)。MSVC 是否接受不能单独判定标准合法性。

[独立文法实验](grammar_corpus.py)另有两组结果。预处理文法接受 5,542 / 5,552 份原文。另 10 份涉及不换行空格、多翻译单元片段、未闭合注释或跨行 include。翻译单元检查从 MSVC 通过的 3,183 份中单列含其他指令的 170 份。实际检查 3,013 份，其中未处理的 478 份通过 470 份，仅把 include 行替换为空格的 2,535 份通过 2,529 份。合计 2,999 份通过，14 份拒绝。该实验没有执行完整预处理，失败中包含需要宏展开的 `va_arg`、`PRId64`、编译器接受的扩展和示错代码。没有修改原文件。

### 宏展开后的检查

第三组覆盖所有 3,183 份 MSVC 接受的样例。先前跳过的 170 份全部严格通过，先前拒绝项中另有 5 份通过。合计 3,174 份严格通过，9 份保留诊断和错误节点。没有映射失败或超出状态预算。三组归档输入共观察到 753 个不同分支，按名称和编号去重。

| 严格文法保留的差异 | 份数 |
| --- | ---: |
| `C<{42}>` 的实参不在 [N4950 的模板实参文法](https://timsong-cpp.github.io/cppwp/n4950/temp.names) 中，编辑器保留 MSVC 兼容结构 | 1 |
| `4s.count()`、`0xE+foo`、`1.0_E+2.0` 等记号边界示例 | 4 |
| 显式对象参数上带默认实参 | 1 |
| `throw(X...)`、`enum class E y`、带函数体的纯说明符 | 3 |

编辑器全部 4,721 份无语法诊断的输入通过物理范围、父子包含、空节点和 `NameId` 拼写检查。省略声明符时记录 `omittedDeclarator`，不返回伪造的空声明符。组合片段只能证明相应分支可达。上述检查没有逐节点与独立编译器比对，也不测 F12、重载决议、模板实例化或概念求值的正确率。

[定向结果](../../build/cppreference/grammar-coverage.json) · [文法实验逐文件记录](../../build/cppreference/grammar-corpus.json) · [编辑器分析对照](../../build/cppreference/coverage.json)
