# 微软 STL 的 C++23 前端验证

## 2026 年 12 月 17 日的结果

在 Windows x64 上用 MSVC 19.52.37029、工具集 14.52.37025、项目 dev Clang 23.1.7 复测。只更新开发构建，正式版扩展和运行配置保持原样。

### 原始源码直接对照

两个编译器分别从同一份 [full.cpp](../../../build/dev/native/p3/stl-full/dev-direct-174b/full.cpp) 开始预处理。脚本从原始头文件清单和 [features.cpp](features.cpp) 构造入口，未把 MSVC 展开文件交给 Clang。下表对应 dev 174。

| 项目 | 结果 | 证据 |
| --- | --- | --- |
| C++23 语法与导航 | 编辑器示例 48 项、C++23 示例 37 项、模块控制项、导航 19 项均通过 | [语法日志](../../../build/dev/native/p3/stl-full/dev-native-174/syntax.log) |
| 标准库特性 | 对照 C++20、C++23 和五种数学选项组合。C++23 默认有 209 个库功能宏，开启 `/Zc:cmath` 后 210 个，值全部一致。相比 C++20 新增或升级 58 个 | [实测值](../../../build/dev/native/p3/stl-full/dev-direct-174b/macros.json) · [58 项预期](msvc23.json) |
| 原始 STL 编译和运行 | 两边输出一致。Clang 完整语义检查和 AST 保存均为 0 错误、0 警告。重载后记录 573 条引用，对生命周期、数学、成员指针、范围、协程等关键调用检查声明和类型 | [原始对照](../../../build/dev/native/p3/stl-full/dev-direct-174b/result.json) · [AST](../../../build/dev/native/p3/stl-full/dev-direct-174b/full.ast) · [引用表](../../../build/dev/native/p3/stl-full/dev-direct-174b/full-bindings.csv) |
| 不同入口的文件覆盖 | 主入口 MSVC 命中 268 项，Clang 命中 250 项。Clang 会用资源头替代部分内建头。独立验证普通头、原生 intrinsic 和替代头，合计 272/272 个清单文件均能在相应 AST 重载后定位 | [逐文件记录](../../../build/dev/native/p3/stl-full/dev-ast-174/coverage.csv) · [各翻译单元](../../../build/dev/native/p3/stl-full/dev-ast-174/units.json) |
| 标准库模块 | 直接编译工具集中的 `std.ixx` 和 `std.compat.ixx`。两个编译器在 C++20、C++23 中都能构建、导入、链接和运行。Clang 校验 PCM 序列化标记，防止误收预处理文本 | [模块对照](../../../build/dev/native/p3/stl-full/dev-modules-174/result.json) |
| 语言服务 | dev clangd 使用相同的编译命令读取原始文件，检查前导、AST、索引和高亮，0 错误 | [检查日志](../../../build/dev/native/p3/stl-full/dev-direct-174b/clangd-check.log) |

### 判定范围

- [direct.py](direct.py) 检查本机 STL 的实际功能宏、编译期正反例、运行输出、AST 和语言服务。清单覆盖按物理文件计，宏值一致和文件可恢复都不能证明所有模板实参、ABI 与 C++23 语言特性完全一致。此次没有重新计分 297223 个 F12 位置。
- [cmath.cpp](cmath.cpp) 针对 float、double 和 long double 检查编译期运算，含带输出指针的 `frexp`、`modf`、`remquo`、负零、不同精度的 `nexttoward` 和单次舍入的 `fma`。7 个无效常量表达式、4 个内建函数反例两边均拒绝。常量求值复用 [LLVM APFloat](https://llvm.org/doxygen/APFloat_8h.html)，修改限定在 dev Clang 的 MSVC 兼容 C++23 路径。
- [compare.py](compare.py) 保留严格逐字节比较。六组正例均编译并运行，五组输出相同，`builtin_members` 的 union 结果依然不同，故脚本返回 1。[原始记录](../../../build/dev/native/p3/stl-full/dev-compare-174/result.json) 与标准判定分开保存。另用公开接口 `std::is_corresponding_member` 复现了相同的差异，详见下文。
- Windows 下 dev Clang 在 C++23 中检查解码后的标识符是否为 NFC。分解形式的 UTF-8、通用字符名、韩文和宏名四个反例均被拒绝，本机 MSVC 均接受。C++20 对照和有效标识符、字符串保留原有行为。见 [P1949](https://wg21.link/P1949R7)。

### 早期基线（dev 170）

| 阶段 | 结果 | 本机记录 |
| --- | --- | --- |
| MSVC 确认输入 | 以 C++20 为对照，C++23 下新增或升级 58 个库功能宏。包含 268 个清单文件。原始用例编译运行、展开文件重新检查均通过 | [配置和文件清单](../../../build/dev/native/p3/stl-full/dev-msvc23-170b/verified.json) · [宏值](msvc23.json) |
| 同一份展开文件交给 dev Clang | 完整语义检查 0 错误、435 警告。保存前实例化模板，生成 AST 时 0 错误、348 警告。重载后记录 565 条引用，编译运行与 MSVC 输出一致 | [报告](../../../build/dev/native/p3/stl-full/dev-msvc23-170b/clang.json) · [物理输入](../../../build/dev/native/p3/stl-full/dev-msvc23-170b/full.ii) · [AST](../../../build/dev/native/p3/stl-full/dev-msvc23-170b/clang.ast) · [引用](../../../build/dev/native/p3/stl-full/dev-msvc23-170b/clang-bindings.csv) |
| Clang 自己预处理 | 通过普通入口、原生 intrinsic 入口和替代头等多个翻译单元，合计保存并重载 272 个清单文件，常规用例核对 528 条引用 | [逐文件覆盖](../../../build/dev/native/p3/stl-full/dev-ast-170/coverage.csv) · [各入口](../../../build/dev/native/p3/stl-full/dev-ast-170/units.json) |
| 两边分别处理原始代码 | 共同功能、数学边界和生命周期内建操作通过，4 组反例均被拒绝。公开生命周期接口、可常量求值的数学函数及 union 对照有差异 | [直接对照](../../../build/dev/native/p3/stl-full/dev-compare-170/result.json) |

上表的 58 项是本机 `<version>` 在这两种模式之间发生变化的宏。它们不等于全部标准提案或模板实例。没有启用 C++26，也没有强制改写 SDK 的功能宏。

微软的 [`/Zc:cmath`](https://learn.microsoft.com/en-us/cpp/build/reference/zc-cmath) 默认关闭。这里显式开启它，MSVC 选择 `__msvc_math.hpp`、`__msvc_stdlib.hpp`、`__msvc_inttypes.hpp`，因此这一条包含链没有经过 UCRT 的 `math.h`、`corecrt_math.h`、`stdlib.h`、`inttypes.h`。不把互斥实现塞进同一个翻译单元。

## 验证方法

当前优先运行语法示例，再运行 [direct.py](direct.py)、[modules.py](modules.py)、[compare.py](compare.py) 及清单覆盖。早期的 [microsoft.py](microsoft.py) 只用于独立检查同一份预处理输出，直接输入验证不依赖该步骤。

1. 在 x64 MSVC 开发者环境下复用现有构建树。CMake 目标 `kwon-clang-dev` 生成隔离的 clang.exe、libclang.dll 和 clangd-dev.exe。它不参与 VSIX 打包。
2. [microsoft.py](microsoft.py) 用 `cl.exe /std:c++23 /permissive- /Zc:__cplusplus /Zc:preprocessor /Zc:cmath /MT /EHsc /utf-8` 预处理本机原始 STL 和 [用例](features.cpp)。以清单、宏值、原生声明及 MSVC 重新解析为前置检查。保留预处理输出和 SHA-256。再次测试使用相同输入并指定新标签。
3. MSVC 的 `/P` 输出仍保留 `__pragma`。Clang 使用 C++ 输入模式处理这些预处理运算符，脚本检查输入中不再有包含、宏定义和未选择的条件分支。不要使用会禁用这些运算符的 `c++-cpp-output` 模式。语义检查、AST 保存、重新读取和执行结果分别记录。只要任何一步失败，就不报告完整通过。
4. [inspect_ast.py](inspect_ast.py) 从重载的 AST 读取实际引用、类型和被引用声明。用 `#line` 恢复原文件和行。宏展开后列号可能改变，不能直接作为原文件中的 F12 列号。[compare_bindings.py](compare_bindings.py) 仅对原文件和展开文件均能唯一定位的标识符作坐标比较，不修改历史答案。
5. [compare.py](compare.py) 在两个编译器分别读取原始头文件时执行对照。任何差异均返回非零，包括有依据的行为差异。原始分数与手工语义审核分开。

在仓库根目录运行下列 PowerShell 命令。示例目录使用未占用的开发运行名。

```powershell
$py = 'C:/No_Install_Apps/python/.pixi/envs/default/python.exe'
$root = 'build/dev/native/p3/stl-full'
cmake --build build/native/kwon-x64 --target kwon-clang-dev
& $py -E -s -B -X utf8 tests/clangd/syntax.py
& $py -E -s -B -X utf8 tests/clangd/stl23/direct.py "$root/dev-direct-new"
& $py -E -s -B -X utf8 tests/clangd/stl23/modules.py "$root/dev-modules-new"
& $py -E -s -B -X utf8 tests/clangd/stl23/compare.py "$root/dev-compare-new"
& $py -E -s -B -X utf8 mkvoc_type_probe/benchmarks/stl_ast_coverage.py "$root/dev-round44-170" --out "$root/dev-ast-new"

# 可选的旧基线复现
& $py -E -s -B -X utf8 tests/clangd/stl23/microsoft.py "$root/dev-msvc23-new"
& $py -E -s -B -X utf8 tests/clangd/stl23/microsoft.py "$root/dev-msvc23-new" --replay second
& $py -E -s -B -X utf8 tests/clangd/stl23/compare_bindings.py "$root/dev-msvc23-new/clang.ast" "$root/dev-round44-170/eligible-unresolved.csv"
```

## 仍需区分的情况

- 本机 SDK 在 `__clang__` 下省略部分接口。见 [Microsoft STL #6169](https://github.com/microsoft/STL/issues/6169) 和 [LLVM #100013](https://github.com/llvm/llvm-project/issues/100013)。dev Clang 通过资源头启用微软 `<memory>` 的原有声明，补充两个成员指针函数。开启 `/Zc:cmath` 时先以 Clang 身份载入依赖，再仅在读取微软 `<cmath>` 正文时暂存并取消定义 `__clang__`，避免旧 UCRT 兼容重载与新头文件冲突。返回调用方前恢复该宏。未修改 SDK 或全局取消编译器标识。
- 在同一个 union 的同一数据成员上，MSVC 的 `__is_corresponding_member` 返回真，dev Clang 返回假。[标准条文](https://eel.is/c++draft/meta.member)限定两个类型均为标准布局的 struct。单独调用这两个内部判断并传入运行期成员指针时，本机 MSVC 还会因内部辅助符号未解析而链接失败。见 [链接日志](../../../build/dev/native/p3/stl-full/dev-msvc23-168/170-ms-builtin_members.log)。标准库常量表达式对照保留原始结果。
- 原生数学内建名分别使用 float 和 long double 参数转换。覆盖有符号零、次正规数、无穷和 NaN 在内的 24 组分类与 192 对比较。生命周期处理参考 [LLVM #196502](https://github.com/llvm/llvm-project/pull/196502)，使用 Clang 自有隐式生命周期判断和对象重用时的优化屏障。显式测试标准函数和底层内建函数的长度参数求值差异。
- 早期 MSVC 展开文件的 435 条警告包括 291 条未知属性、87 条单一展开文件中的 pragma once、30 条保留字面量后缀、22 条属性忽略和 5 条弃用。部分 Microsoft 属性没有相同语义。
- 若只生成 AST 而跳过实际实例化，可能漏掉错误。修复过程中曾出现保存时报 3 条、完整语义检查报 5 条的差异。当前脚本强制检查两项，使用实际程序作交叉验证。
