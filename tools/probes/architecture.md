# Kwon 的 AST 从哪里来，F12 怎样找到定义

以 `studio.show()` 为例，**语法树**记录“对对象 `studio` 调用成员 `show`，没有实参”。**符号绑定**找出 `studio` 对应哪个声明、它是什么类型、可见的 `show` 有哪些。**导航**把选定的声明或定义换成编辑器能打开的文件、行和列。

## 架构图

下图按默认工作区模式画出。实线表示主要数据流，虚线表示按条件使用的输入或替代视图。

```mermaid
flowchart TB
    VS["VS Code 扩展<br/>extension.js"] -->|"文档版本、源码、光标位置"| S["Kwon 语义服务<br/>semantic_server.py"]
    S --> A["Kwon 预处理和语法适配<br/>cpp_ast.py · cpp23_syntax.py"]
    CFG["构建目标、包含路径、宏<br/>头文件的包含者、模块依赖"] --> A
    A --> W["第三方 cxx-frontend 1.1.27<br/>worker.cjs 调用 parse 和 getAST"]
    W --> R["Kwon 还原原文件位置<br/>补充扩展语法节点"]
    R --> B["绑定树<br/>u.binding_tree"]
    B --> I["声明、作用域、类型和重载<br/>cpp_symbols.py · ifc_bindings.py"]
    I --> F["F12 等语义查询"]
    CFG -.-> C["libclang 构建上下文<br/>活动分支和逐位置绑定"]
    C -.-> F
    M["模块源码、可用的 MSVC IFC"] -.-> I
    B -->|"初始共用"| V["编辑器树<br/>u.tree"]
    C -.->|"合格的构建内视图"| V
    T["Tree-sitter 源码文法<br/>C++ 或 Objective-C"] -.->|"构建未覆盖且能完整解析"| V
    V --> E["查看编辑器 AST<br/>editorAst"]
    S -->|"显式请求文法树"| G["Kwon 独立文法解析器<br/>cpp23_chart.py · N4950"]
    G --> D["查看原文或宏展开后的文法推导"]
```

### 这三种树分别回答什么

| 对象 | 由谁生成 | 用来回答 | 入口 |
| --- | --- | --- | --- |
| 绑定树 `u.binding_tree` | 第三方前端生成基础节点，Kwon 适配并还原位置 | 代码里有哪些声明、作用域和表达式 | [worker.cjs](ast_frontend/worker.cjs) · [Unit](cpp_symbols.py) |
| 编辑器树 `u.tree` | 初始与绑定树共用。条件满足时切换到 libclang 或 Tree-sitter 视图 | 查看当前文件或选区的语法结构时展示哪棵树 | [选择视图](cpp_live_branches.py) · [切换视图](cpp_context_tree.py) · [构建外语法](cpp_source_tree.py) |
| N4950 文法树 | Kwon 的独立文法解析器按选定规则推导 | 这段字符或记号怎样满足一条 C++ 文法规则 | [规则加载](cpp23_grammar.py) · [文法推导](cpp23_chart.py) · [宏位置映射](cpp23_projection.py) |

绑定树与编辑器树起初指向同一个对象。更换 `u.tree` 后，原绑定索引仍引用 `u.binding_tree` 中的节点。若获得更精确的调用约定宏，Kwon 可以单独重建绑定索引，并保留已经确认的编辑器视图。libclang 还有另一项用途，它能为特定源码位置提供已解析的符号链接，F12 可以直接使用这些链接。

## 流程图一 · 打开文件，按 F12

下面追踪普通成员调用。假定光标在第 17 行的 `show` 上，代码来自第 63 课。这里演示解析路径，不声称已测得某个具体落点。

```cpp
Mk::Window<Studio> studio(Mk::Floating{}.size(1280, 790));
studio.show();
```

把这行语句的主要节点展开，就能看到“识别出调用”和“找到被调用的函数”之间还差什么。以下省略了中间节点和位置字段。

```text
CallExpression                  调用，实参列表为空
└─ MemberExpression             成员访问 studio.show
   ├─ baseExpression → studio   要查它在哪声明、是什么类型
   └─ memberId       → show     要在这个类型中查找的名字
```

即使把 `show` 改成一个不存在的成员名，这棵树的结构仍可以完全正确。只有查过类型和成员表，才知道能否跳转。

```mermaid
flowchart TD
    A["打开文件或编辑未保存内容"] --> B["扩展同步当前文档与版本"]
    B --> C{"已有可复用的索引吗？"}
    C -->|"否"| D["确定编译目标、宏、包含链和模块"]
    D --> E["快速解析并索引声明<br/>记录 studio 的声明和成员调用"]
    C -->|"是"| F["在 show 上按 F12"]
    E --> F
    F --> G{"本行在当前目标中<br/>确定被排除吗？"}
    G -->|"是"| Z["不返回当前目标的定义"]
    G -->|"否或未知"| H{"有适用的逐位置绑定吗？"}
    H -->|"有"| K["取得实际文件位置"]
    H -->|"没有"| I["查找 studio 的声明<br/>类型为 Mk::Window&lt;Studio&gt;"]
    I --> J["在该类型和基类里找 show<br/>检查模板实参和空参数列表"]
    J --> K
    K --> L{"去重后有几个有效落点？"}
    L -->|"一个"| O["打开对应文件并定位"]
    L -->|"多个"| P["显示候选位置与条件"]
    L -->|"零个"| Q["无可用定义"]
```

同一文件如果参加多个目标，会分别检查各目标生效的分支。头文件被重复包含时，同一行也可能产生多个不同的实体。多个落点有时是正确结果。

这条流程不要求每次按 F12 都重新构建项目。若开启 `kwon.cpp.sourceOnlyNavigation`，定义、悬停和类型查询改用 [纯源码服务](cpp_source_navigation.py)，仅查看项目源码与本地 CMake 文本。独立的 MSVC `/Zs` 检查也有自己的命令入口。

### 对着源码跟一遍

| 想确认的环节 | 代码位置 |
| --- | --- |
| VS Code 怎样传入光标位置 | [registerDefinitionProvider](vscode/extension.js#L437) → [Project.request](semantic_server.py#L470) |
| 文本变化后怎样重新解析 | [Project.change](semantic_server.py#L183) → [Parser.parse](cpp_ast.py#L265) → [parse_subscripts](cpp23_syntax.py#L150) → [WASM 前端](ast_frontend/worker.cjs#L17) |
| 构建信息怎样影响落点 | [条件分支和多目标](cpp_live_branches.py#L215) → [查询分派](semantic_server.py#L523) → [头文件绑定](cpp_header_index.py#L305) |
| 为什么换了编辑器树仍能访问原索引 | [activate](cpp_context_tree.py#L111) 更新 `u.tree`，[Unit.node_at](cpp_symbols.py#L331) 在 `u.binding_tree` 中查找节点 |
| 查看文法树走哪条路径 | [请求分派](semantic_server.py#L523) 区分 `editorAst`、`grammar` 和 `expandedAst`。后两者分别从[原文选区](cpp_ast.py#L213)和[预处理后的翻译单元](cpp23_projection.py)进入文法推导 |

## 流程图二 · 为什么同一个文件能出现两组诊断

```mermaid
flowchart TD
    P["快速解析完成"] --> B["绑定树保留自己的诊断"]
    B --> I["符号索引使用这棵树"]
    B --> A{"编辑器需要补充视图吗？"}
    A -->|"不需要"| F["继续使用绑定树"]
    A -->|"需要"| C{"有实际编译入口或包含者吗？"}
    C -->|"有"| L["用 libclang 按目标解析<br/>核对文件、包含链和诊断"]
    C -->|"已确认构建未覆盖"| T["按源码文法解析<br/>检查错误和缺失节点"]
    C -->|"尚未确定"| F
    L --> OK{"补充视图符合条件吗？"}
    T --> OK
    OK -->|"是"| V["仅替换编辑器视图"]
    OK -->|"否"| F
    F --> O["editorAst 统计当前视图的诊断"]
    V --> O
```

**一个真实的宏例子**　[connectedcomponents.cpp 第 372 行](../codebuild/modules/imgproc/llvm/connectedcomponents.cpp#L372)先定义宏，再在[第 434 行](../codebuild/modules/imgproc/llvm/connectedcomponents.cpp#L434)包含一段函数体。[片段第 15 行](../codebuild/modules/imgproc/llvm/ccl_bolelli_forest.inc.hpp#L15)只有一个宏名。

```cpp
// 包含者先定义的宏
#define ACTION_4 img_labels_row[c] = img_labels_row_prev_prev[c];

// 被包含的片段
ACTION_4

// 在这个包含位置，解析器应该读到的赋值语句
img_labels_row[c] = img_labels_row_prev_prev[c];
```

分号属于宏定义，片段里的标签和 `goto` 还依赖外层函数。把片段当独立源文件解析，可能在第一个标签处就出错。正确处理需要恢复包含位置之前生效的宏和外层语法，再把展开后的节点映射回原文件。F12 还需要区分宏定义位置与展开后名字对应的声明。

当前工作区的[指令回放](cpp_fast_directives.py)会按编译入口查找首次生效的包含位置，只继承该位置之前的宏。[片段解析](cpp_context_tree.py)为语句提供外层函数，然后把节点区间还原到片段原文。同一片段如果在不同宏环境下多次展开，第一次展开只能代表其中一种情况，查询所有目标仍需要[重复包含记录](cpp_expansion_links.py)。

在 [fast094c 快速解析记录](../build/opencv-5.1.0/f12/fast094c.sqlite3)中，这四个片段的诊断合计从 5,294 条降到 0。这里检查的是 [Project.change 后的绑定树](benchmarks/opencv_fast.py)，尚未请求编辑器替代视图，也没有按每个名字核验 F12。

| 片段 | 0.9.3 绑定树诊断 | fast094c 快速解析诊断 |
| --- | ---: | ---: |
| `ccl_bolelli_forest.inc.hpp` | 3,286 | 0 |
| `ccl_bolelli_forest_lastline.inc.hpp` | 1,399 | 0 |
| `ccl_bolelli_forest_firstline.inc.hpp` | 426 | 0 |
| `ccl_bolelli_forest_singleline.inc.hpp` | 183 | 0 |

## 怎样读之前的测试结果

### 为什么分支样例全通过，打开项目仍会报错

[组合样例脚本](cppreference/check_grammar.py)调用 `parse_production(src, name, alternative=rule.number)`，事先指定要检查哪条根规则。脚本还会核对返回的分支编号。打开普通文件时，Kwon 只拿到一份文档和可能不完整的工程信息，需要先判断哪些代码生效，再从整份文档识别结构。

```mermaid
flowchart TB
    A["构造的短片段<br/>已知规则名和根分支编号"] --> B["parse_production<br/>独立 N4950 文法推导"]
    B --> C["核对分支编号、节点和范围<br/>分母是文法分支数"]
    D["实际项目源码<br/>依赖头文件、宏和构建目标"] --> E["Parser.parse<br/>快速解析与 Kwon 适配"]
    E --> F["检查绑定树和编辑器树<br/>分母是文件数"]
    E --> G["查询符号、比对文件及行列<br/>分母是可核对的引用位置"]
```

### 测试记录

| 历史测试 | 当时测到的结果 | 能说明的范围 |
| --- | --- | --- |
| [N4950 组合片段](cppreference/grammar.md) | 1,074 / 1,074 | 独立解析器的每个根分支都有可通过的构造样例 |
| [cppreference 编辑器样例](cppreference/grammar.md) | MSVC 接受的 3,183 份里有 3,179 份无语法诊断 | 未逐节点比对独立编译器，也没有验证每个 F12 |
| [OpenCV 0.9.3 全量记录](benchmarks/opencv_093.md) | 2,701 个文件，初始 145,068 条，绑定树重试后 142,997 条，最终编辑器视图 0 条 | 三个观察点。编辑器视图来自快速路径 1,819 份、libclang 534 份和 Tree-sitter 348 份 |
| [同轮 OpenCV F12](benchmarks/opencv_093.md) | 987,338 个可核对的项目内位置，986,410 个单一落点匹配，928 组多落点另核 | 只统计有可靠参照的位置。构建外、外部库和无可靠参照的位置另计 |

上表的 0 只指 Kwon 的 `editorAst` 返回值。该轮仍单列了 268 条缺失头文件和 48 条预处理 `#error` 提示。诊断条数、出问题的文件数和 F12 失败次数不能互换。回归脚本把逐次结果存进 [SQLite 历史库](f12_history.md)，用于复查旧样例。

### 单独检查快速解析路径

[fast094c](../build/opencv-5.1.0/f12/fast094c.sqlite3) 在同一份 OpenCV 5.1.0 快照上重新读取了全部 2,701 个文件。它在 [Project.change](semantic_server.py#L183) 返回后立即读取 `u.binding_tree`，并检查此时 `u.tree` 仍指向同一对象。旧列取自 0.9.3 上一轮全部查询结束后的绑定树，两次的采集时点不同。

| 范围 | 文件数 | 旧绑定树诊断 | 本轮快速解析诊断 | 本轮仍有诊断的文件 |
| --- | ---: | ---: | ---: | ---: |
| 直接编译 | 1,141 | 105,077 | 151 | 24 |
| 被包含的头文件和片段 | 584 | 16,341 | 180 | 28 |
| 本次构建未覆盖 | 976 | 21,579 | 5,997 | 270 |
| 合计 | 2,701 | 142,997 | 6,328 | 322 |

记录中没有文件的诊断条数增加。旧版有诊断的 877 个文件中，555 个在本轮已无诊断。构建外的 5,997 条中包含 268 条缺失头文件和 48 条 `#error`，未从总数中扣除。该批次没有调用 `editorAst` 或逐点查询 F12，不能据此更新编辑器和跳转正确率。
