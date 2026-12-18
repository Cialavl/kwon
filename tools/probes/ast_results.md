# mkvoc 源码 AST 与 MSVC IFC 联合查询

本文记录第一阶段的 AST 命令行版本。后续的作用域索引、调用候选和 VS Code 扩展见[本机预览版](semantic_results.md)。

第一版可以解析内存中的 C++ 源码、按位置查找节点，再把选定表达式交给已有的 IFC 推导器。仅在本机的 mkvoc 快照上做过定向验证。没有重编 mkvoc，没有运行应用或项目测试，也没有改动 VS Code。当前接口是 Python 和命令行，尚无编辑器插件。

## 先看一个能跳转到哪里的问题

[main_layout.ixx 第 87 行](../build/mkvoc_type_probe/llvm/main_layout.ixx#L87) 有下面这条声明。

```cpp
using View = decltype(layout())::View;
```

第 7 列的 `View` 是该行声明的别名。第 34 列的 `View` 是 `NameId`，属于一个带 `DecltypeNestedNameSpecifier` 的类型。探针先求出 `layout()` 的结果，再在这个类型的 IFC 作用域里查直接成员别名，核对别名展开结果，得到 `mkui-builder` 模块中的 `Mk::ui::BoxSpec::View`，IFC 记录位置为 `builder.cppm:168`。这里返回的是文件名和行号，尚未实现 VS Code F12 或任意符号的定义查找。

在本机 PowerShell 中可以这样使用。

```powershell
Set-Location -LiteralPath '%USERPROFILE%\Desktop\kwon\mkvoc_type_probe'
$pythonExe = 'C:\No_Install_Apps\python\.pixi\envs\default\python.exe'
$source = '..\build/mkvoc_type_probe\src\main_layout.ixx'
& $pythonExe -E -s -B -X utf8 .\cpp_ast.py $source --at 87 34
& $pythonExe -E -s -B -X utf8 .\ast_demo.py --definition 87 34
& $pythonExe -E -s -B -X utf8 .\ast_demo.py --query 'window["status"_id]["totals"_id]'
```

最后一条查询返回 `Mk::wg2::Label<"totals",void>&`。向 `ast_demo.py --stdin --query ...` 的标准输入写入一份完整的 UTF-8 编辑缓冲区，可以重算 `statusUI()` 中指定调用的参数列表。外部文本和换行约定要和基准源文件一致。其他位置改动会被拒绝。

## 解析器与输出

- [cpp_ast.py](cpp_ast.py) 提供 `with Parser() as parser`、`parser.parse(text, path)`、`tree.at(line, column)`、`tree.function(name)`、`node.walk(kind)` 和 `tree.dump()`。仅做语法解析不需要 IFC。命令行省略选项输出摘要，用 `--dump` 导出树，用 `-` 读取标准输入。
- [worker.cjs](ast_frontend/worker.cjs) 在一个 Node 进程中复用开源 [cxx-frontend](https://github.com/robertoraggi/cplusplus) 的 WebAssembly 实例。本机 [锁文件](ast_frontend/package-lock.json) 固定 npm 版本 1.1.27，包标注 MIT 许可。本地探针没有发布，也未另行指定开源许可。
- [cpp23_syntax.py](cpp23_syntax.py) 为部分前端缺口提供源码映射。普通翻译单元里有 `import` 时，worker 会用临时模块头重新解析并移除临时节点。其他适配包括显式保留 lambda 前置属性、初始化语句里的类型别名、`[[assume]]` 的条件、非空分隔符的原始字符串、中文标识符和多参数下标。修改只存在于解析缓冲区，范围会映射回输入文本。MSVC 的 `__declspec` 及部分调用约定以不透明节点保留。
- [ast_ifc.py](ast_ifc.py) 使用调用、成员访问、参数包展开、字面量、下标和 `decltype` 等节点。类型求值仍由已有 IFC 解释器完成。[ast_demo.py](ast_demo.py) 和验证脚本指定 mkvoc 的文件、模块、工厂和查询点，语法适配层不依赖 MKUI 名称。
- [ast_sample.json](ast_sample.json) 是 `form_with_results.ixx` 的 220 个节点。节点按先序排列，`parent` 是父节点在数组中的零基下标，`slot` 是其在父节点中的角色，叶子附有 `spelling`。范围左闭右开，`line` 和 `column` 从 1 开始，列按 Unicode 码点计算。`utf8` 和 `utf16` 分别为行内从 0 开始的字节数和 UTF-16 代码单元数。VS Code 行号需要减 1。

## 定向验证

[验证记录](ast_evidence.json) 包含输入摘要、源码哈希、各文件诊断、用例、类型和耗时。使用 `../build/mkvoc_type_probe/` 下已有的 10 份模块接口、3 份普通源文件和 85 份 IFC，未覆盖整个 mkvoc 仓库。

| 检查 | 本次结果 |
| --- | --- |
| 源码树 | 13 份均生成，共 33,601 个节点，包含候选解释和占位节点 |
| 导入 | 77 处，与快照中的导入语句逐条一致 |
| 模块接口函数定义 | 153 个普通函数或方法按名称、行、UTF-8 列与 IFC 对上，10 个构造函数按所属类名和 IFC 的构造函数位置对上 |
| 诊断 | 12 份无诊断，`rvc_conversion.cpp` 有 1 条 `<cmath>` 缺失诊断 |
| 源码范围 | 所有子节点范围落在父节点内，141 个无有效位置的 `Declarator` 保留零宽占位 |
| 二义性 | 28 条形如 `visit(help);` 的语句有声明和调用两种候选，保留为 `AmbiguousStatement`，调用候选放在 `expressionAlternative` |
| 定向语法检查 | 46 个语法片段、1 个残缺输入和 1 个混合坐标用例均通过 |
| 编辑新 ID | `latencyLive_7Q93` 在基准源码及 85 份 IFC 的文本和已解码数组常量中都未找到。新增后可查到 `Label&`，同 ID 换控件得到 `Button&`，改名后旧 ID 查询失败 |
| 跨模块 | 更改 `formWithResults` 的单条返回表达式，两处消费者的返回类型、外层布局、根字段和下标查询同步更新。6 个无关调用保持缓存。两种不完整编辑均撤销旧结果，恢复源码后结果与原 IFC 一致 |

[语法用例](ast_cases.py) 的选题参考了 [Clang 的 C++23 功能表](https://clang.llvm.org/cxx_status.html#cxx23)。检查包括显式对象参数、`if !consteval`、静态 lambda、模板嵌套、约束、协程、模块分区、用户定义字面量、`a[i,j]` 与 `a[(i,j)]`、空下标、花括号参数和参数包。语法片段不需要链接，也不能用作标准符合性证明。命名转义等用例只验证字面量节点，不验证常量值。

### 本机热进程耗时

每项预热 5 次，再记录 40 次。解析为整份文件重新建树，跨模块路径只重算跟踪的依赖。时间包含进程间通信和 Python 建树，不含进程冷启动、首次读取 IFC 或编辑器开销。

| 操作 | P50 | P95 |
| --- | ---: | ---: |
| 解析 `form_with_results.ixx` | 1.58 ms | 2.45 ms |
| 解析 `main_layout.ixx` | 6.74 ms | 7.74 ms |
| 同 ID 切换 Label / Button 并查询 | 13.38 ms | 14.90 ms |
| 编辑模板并重算两个消费者的根类型 | 4.18 ms | 5.15 ms |
| 上一项再加两个下标查询 | 9.41 ms | 10.47 ms |

### 复现与限制

在上面的 PowerShell 目录中运行以下命令可导出树和重放本次检查。`--save` 会更新本目录的验证记录和样例树。去掉它只打印摘要。

```powershell
& $pythonExe -E -s -B -X utf8 .\cpp_ast.py ..\build/mkvoc_type_probe\cross_src\form_with_results.ixx --dump
& $pythonExe -E -s -B -X utf8 .\ast_verify.py --save
```

依赖已经在 `../build/mkvoc_type_probe/ast/node_modules`。仅在首次安装到空目录时需要将 `ast_frontend/package.json` 和 `package-lock.json` 复制到该目录的父目录 `ast`，然后在 `ast` 中使用 Node 的 npm 执行 `npm ci --ignore-scripts --no-audit --no-fund --cache ./npm-cache`。不需要全局安装。

这版尚未覆盖完整 C++23 或 MSVC 语义。前端未加载项目的全部头文件搜索路径、宏配置和标准库模块定义，能生成 `import std;` 节点并不意味着已展开标准库。二义性还需要作用域和名称查找，部分源位置由适配层恢复。现有 IFC 推导只覆盖已实现的表达式、实例化和调用关系。任意模板签名变化、复杂控制流、通用重载决议、概念求值、完整常量求值、增量语法树和 VS Code 集成仍需独立实现与验证。
