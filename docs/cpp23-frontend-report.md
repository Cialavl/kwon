# Kwon C++23 前端进展报告

更新于 2026-12-18（Asia/Shanghai）

## 2026-12-18 词法矩阵复核（同 0.10.66）· P1949R7 标识符探针

新增 [tests/clangd/p1949.js](../tests/clangd/p1949.js) **5 项全部 PASS**，用 C++23 严格模式实测：

- 正例：NFC `é`、希腊 `α`、中文 `变量`、UCN `\u00E9x`、middle-dot（U+00B7）作后续字符；
- 反例：`e`+U+0301 非 NFC 报 `identifier is not in Unicode normalization form C (NFC)`；组合符 U+0301/middle-dot 作首字符报 `not allowed at the start of an identifier`；真实 emoji U+1F600 报 `unexpected character <U+1F600>`（注意测试文件不能把 emoji 误写成 ASCII `U0001F600`）。

P1949R7 矩阵暂仍为 Partial：本地 NFC+XID 核心正反例已验证，其余 UAX31 细则/上游 partial 状态仍未逐项关闭。二进制与正式包仍为 0.10.66。

## 2026-12-19 0.10.84 撤回 MSVC STL 兼容层（核心实现保留）

确认P1467为C++23可选特性，本机MSVC也未实现；用户决定不交付MSVC STL兼容层、代码保留。移除活动的xtr1common/limits overlay及安装副本，实验归档不打包；恢复库缺口探针8项与核心语义测试通过。VSIX [0.10.84](../build/mkvoc_type_probe/vscode/kwon-cpp-ifc-0.10.84.vsix) SHA-256 `198408e1a3f91d046a7729da4ad05818ffa38f17db2e22865d4d267eced75589`；patch `20558724…`。

## 2026-12-19 0.10.83 受控 xtr1common trait overlay 正式交付

受控分叉 `clang/lib/Headers/xtr1common`：保留原 `_Is_any_of_v` 判定，仅按宏追加扩展浮点，`#line` 映射回原版MSVC路径。官方STL [Wg8a3x](../build/dev/native/p3/dev-stl-regression-Wg8a3x/results.json) complete true failed0/3134；editor/357前端/68PCH EXIT0；账本 [final-audit66](iteration-20261217/final-audit66/report.json)108/25；P1467 traits正例通过；外部缺口降为7项。VSIX [0.10.83](../build/mkvoc_type_probe/vscode/kwon-cpp-ifc-0.10.83.vsix) SHA-256 `6e22fee99305cf25e6af178d6d092c7ffb6cb5ee0d30182dd84c28c12805bb07`；patch `94f85ea8…`。边界：仅traits；limits/cmath/complex/format/charconv/ostream与运行库未补。

## 2026-12-19 0.10.81 Float32/64/128 rank与functional-cast修正

修正ParseCXXSimpleTypeSpecifier类型映射（此前_Float32{}值初始化误成_Float16）；rank顺序改为 Half/Float16/BFloat16 < _Float32 < float < _Float64 < double < long double < _Float128；P1467隐式转换按目标rank高于源才widening，修复mixed标准/扩展、conditional、compound。最终dev clang `992cd8d1…`、clangd `d5bc9510…` 上editor/357前端/68PCH EXIT0、STL [uc0FU5](../build/dev/native/p3/dev-stl-regression-uc0FU5/results.json) 0failed/3134、账本 [final-audit64](../build/dev/native/p3/iteration-20261217/final-audit64/report.json)108/25、P1467探针PASS。VSIX [0.10.81](../build/mkvoc_type_probe/vscode/kwon-cpp-ifc-0.10.81.vsix) SHA-256 `495d926d6614444b46b998886c9895b2f2cb5ca8c21863daf78ac88321c652f6`。

## 2026-12-19 0.10.80 `_Float32/_Float64/_Float128` 真内建类型

新增独立BuiltinType Float32/Float64与Float128标准拼写；ASTContext语义/宽度/rank/P1467 narrowing；关键字/Specifiers/Parser/SemaType；f32/f64/f128字面量；StmtPrinter；PCH预定义ID75/76、NUM_PREDEF_TYPE_IDS531、Reader/Common；CodeGen float/double/fp128；Itanium DF32_/DF64_、Microsoft artificial tags；宏3个与stdfloat别名启用。候选clang `65e80cf3…`、clangd `fd91b97c…`：357前端+68PCH EXIT0、STL [E366zl](../build/dev/native/p3/dev-stl-regression-E366zl/results.json) 0 failed/3134、账本 [final-audit63](../build/dev/native/p3/iteration-20261217/final-audit63/report.json)108/25、editor及P1467探针PASS；PCH与obj生成通过。VSIX [0.10.80](../build/mkvoc_type_probe/vscode/kwon-cpp-ifc-0.10.80.vsix) SHA-256 `7d4d1891655137bd6376bbe6f12e84a50ce79d3f14f4d07798b26647635e0758`，patch `e4d859b4…`。边界：ABI运行时/varargs/complex/库层未全面验证。

## 2026-12-18 0.10.79 `_Complex __bf16` 正式支持（前端/Codegen）

删除旧native构建树后干净重建clang 3108目标成功，解除C1853。DeclSpec complex合法元素类型加入TST_BFloat16一行；候选增量重建3步成功；`_Complex __bf16` 声明/加法/乘法 syntax/codegen EXIT=0、obj1473字节、IR {bfloat,bfloat}、sizeof4。候选clang `12daa463…`、clangd `f9ecd760…` 上重跑357前端+68PCH PASS、STL [QFm18R](../build/dev/native/p3/dev-stl-regression-QFm18R/results.json) 0 failed/3134、账本 [final-audit62](../build/dev/native/p3/iteration-20261217/final-audit62/report.json) 108/25、editor.js PASS。patch/lock `d07a4f58…`；VSIX [0.10.79](../build/mkvoc_type_probe/vscode/kwon-cpp-ifc-0.10.79.vsix) SHA-256 `208ed4ae82b3bf3830930e944b73e560fadcfca551340a33c70d7d5c72b713cf`。边界：尚未专项ABI/varargs/库层验证，外部MSVC STL complex特化仍缺；Float32/64/128仍未实现。

## 2026-12-18 0.10.78 前台 AST worker -j=2→6

在冷请求取消合并基础上把 clangd spawn `-j=2` 调到 `-j=6`，以允许更多前台冷解析/前置模块并行；editor.js 增加 `-j=6` 强制参数断言并全部 PASS。VSIX [0.10.78](../build/mkvoc_type_probe/vscode/kwon-cpp-ifc-0.10.78.vsix) SHA-256 `c82c0c7738129007726549693bc8d46eedd9e81bfe1fdaf6091d0cd3ed29284e`。

## 2026-12-18 0.10.77 冷 Outline/Token 可取消延迟合并

基于0.10.76实时窗口诊断（20个冷AST/前置模块任务、取消仍占worker），新增coldWait 500ms仅对缓存未命中outline/tokens；transient tab取消在LSP前，stayed延迟后请求，缓存命中/位置查询/其他方法不延迟。debounce.js与editor.js通过；VSIX [0.10.77](../build/mkvoc_type_probe/vscode/kwon-cpp-ifc-0.10.77.vsix) SHA-256 `dd12dca27a9e09915c441988a618d62d07c0c03d5792d30c21fa234a88e0d322`。

## 2026-12-18 0.10.76 重开快照的 hover/definition 位置缓存

独立 `lookupCache` 仅对 `item.reopened` 干净快照、同 revision 按位置复用成功 hover/definition/declaration/implementation/type/references/usages 结果；普通活动文档不查，编辑失效，取消不写读。editor.js 验证重开 hover 缓存命中无新 LSP pending，全部 PASS。VSIX [0.10.76](../build/mkvoc_type_probe/vscode/kwon-cpp-ifc-0.10.76.vsix) SHA-256 `6d10a959333dcec48e0d5baf079a629672b252f5f2d6755b51e27f7d46bf2ae2`。

## 2026-12-18 0.10.75 Token 跨重启磁盘缓存

Outline/Token 均落盘 `.kwon/client-outline` / `.kwon/client-tokens`；editor.js 跨重启新 client 查询二者均无 LSP pending 且内容正确。VSIX [0.10.75](../build/mkvoc_type_probe/vscode/kwon-cpp-ifc-0.10.75.vsix) SHA-256 `57506964e5de523cf6f4a0e8706e4a13a4ae76e04c14d9ff174f8c67b4c5b881`。

## 2026-12-18 0.10.74 clangd 六个 retained AST

低峰重建完成 clangd `MaxRetainedASTs=6`（实测日志确认），editor.js、官方 STL [QaC815](../build/dev/native/p3/dev-stl-regression-QaC815/results.json) 0 failed、账本 final-audit61 108/25 通过；新 clangd `fefba41e…`、VSIX [0.10.74](../build/mkvoc_type_probe/vscode/kwon-cpp-ifc-0.10.74.vsix) SHA-256 `f229c2e1a41ce89cd2fe214774a35808c313d773b636b2a22f74a0a1c7afaf99`、patch/lock `5751866e…`。

## 2026-12-18 0.10.73 Outline 磁盘缓存跨重启

成功 Outline 结果按文件路径/版本/project fingerprint/文本哈希写入工程 `.kwon/client-outline/*.json`；重启后首开同内容文件可直接返回 Outline，编辑/配置变化自动失效；着色不落盘。VSIX [0.10.73](../build/mkvoc_type_probe/vscode/kwon-cpp-ifc-0.10.73.vsix) SHA-256 `337cd25ca708f413c101a3e49a5c621e3bd51d15446a029c56c3a02770d7b791`。

## 2026-12-18 0.10.72 干净文档 Outline/着色缓存扩展

缓存命中条件从关闭重开扩展到所有 `!item.dirty` 且版本/revision 未变文档；标签切换复用结果，不发 LSP/不等 AST，编辑后失效。editor.js 全部 PASS；VSIX [0.10.72](../build/mkvoc_type_probe/vscode/kwon-cpp-ifc-0.10.72.vsix) SHA-256 `38e1331bbbfdc4741b6a1689aae156e82dc07943dfb2260f7f08e8d537121f20`。

## 2026-12-18 0.10.71 Outline/着色关闭重开缓存

[clangd.js](../mkvoc_type_probe/vscode/clangd.js) 新增 clean 文档 outline/tokens 结果缓存（64项上限，revision+版本校验）；干净 release 关闭后重开同版本同内容直接命中扩展缓存，不发 LSP 请求、不等 AST；任意编辑使旧缓存失效，dirty 文档不读写。editor.js 新增缓存命中不产生 pending 请求的断言，全部 PASS。VSIX [0.10.71](../build/mkvoc_type_probe/vscode/kwon-cpp-ifc-0.10.71.vsix) SHA-256 `3d957b3f2a668e361dbf3c12c398a57d92c8ccb97a38405b14b8f2ad5c005b7d`。

## 2026-12-18 0.10.70 Outline/重开延迟第一阶段

**指标口径更正（22:13 发现并修正）**：`latencyAudit.js` 初版误把 `reply:textDocument/<method>(<id>) <duration> ms` 的请求 ID 当作耗时（取 m[2] 而非 m[3]），所以此前写的“0.10.70/0.10.76 成功请求全部<100ms、中位51ms”等是请求 ID 分布，不是真实延迟。已修正脚本并用正确 duration 复算：**0.10.70 真实**（同1346行日志）documentSymbol 24次18成功/6取消，成功中位796ms/P90 2506ms/最大3134ms（<100ms 2次、<500ms 7次、<1s 9次）；semanticTokens 26次21成功/5取消，中位418ms/P90 2428ms/最大59370ms（<100ms 5次、<500ms 11次、<1s 14次）；hover 19次11成功/8取消，中位1ms/P90 5ms/最大383ms（服务器取消等待最大47839ms）；definition 5/5中位1ms/最大46481ms。**0.10.76 实时窗口**（日志20261218T221243/.../output_logging_20261218T221245，2126行，PID51660，模块builtUnique0/reused160）：documentSymbol 25次8成功/17取消，成功中位1734ms/P90 10615ms/最大13935ms（0次<500ms）；semanticTokens 21次14成功/7取消，中位5402ms/P90 14602ms/最大21150ms（0次<100ms、1次<500ms）；hover 106次81成功/25取消，中位1ms/P90 2ms/最大3913ms（76次<100ms）；definition 35次16成功/19取消，中位0ms/P90 2331ms/最大4054ms（11次<100ms）。最长服务器取消回包 documentSymbol(92)56598ms、semanticTokens(93)56485ms，期间日志定位 `engine.cppm` 构建前置模块耗时56.29s；客户端慢取消记录 semanticTokens engine.cppm 7506ms。结论：**Outline/语义着色冷加载仍达1.7–21s，不能宣称交互延迟已整体解决**；hover/definition 多数毫秒级。0.10.76 的结果缓存仅在已有成功结果/重启磁盘缓存建立后生效，未解决首开与外部SDK源冷解析。

0.10.69 新进程虽 built=0/reuse=1055/lockWaits=0，但 documentSymbol 24次5成功19取消、成功中位6725ms/P90 7728ms/最大21361ms；semanticTokens 10次6成功4取消、中位1514ms/P90 17753ms/最大18610ms。0.10.70 在 [clangd.js](../mkvoc_type_probe/vscode/clangd.js) 增加干净关闭文档快照保留（release，有界6），[nativeNavigation.js](../mkvoc_type_probe/vscode/nativeNavigation.js) 关闭走 release；同版本同内容重开复用快照 AST，变化/ dirty 回退原关闭路径，editor.js 回归通过。C++ `MaxRetainedASTs=6` 因1413目标重建已中止并从源码恢复，当前 clangd 仍为1；后续低峰重建覆盖多标签切换。VSIX [0.10.70](../build/mkvoc_type_probe/vscode/kwon-cpp-ifc-0.10.70.vsix) SHA-256 `a4d3a533278711c2d073daa7967d1fed96f23009461ca99e5fc9400234d13e07`。



## 2026-12-18 P1467 后端 lowering 冒烟（同 0.10.69）

新增 [p1467Codegen.js](../tests/clangd/p1467Codegen.js)：用 dev clang `-std=c++23 -c` 将 `_Complex _Float16` 加法、`_Float16`/`__bf16` 加法与 `__bf16→double` widening 编译到目标文件，**PASS**（无错误、非空 obj）。这只验证已有 `_Float16`/`__bf16` 子集的后端 lowering，不代表 `_Float32/_Float64/_Float128` 或 complex bf16 已实现。

## 2026-12-18 矩阵再补充（同 0.10.69）· P2266R3 / P2448R2 / P0330R8

[cpp23Extra.js](../tests/clangd/cpp23Extra.js) 扩至 **12 项全部 PASS**：新增 `p0330-size-t-literal-suffix`（`1uz/1UZ` 类型为 `decltype(sizeof(int))`，`1z == 1`），连同 P2266R3/P2448R2 已并入回归。

[cpp23Extra.js](../tests/clangd/cpp23Extra.js) 扩至 **11 项全部 PASS**：新增 `p2266-simpler-implicit-move`（仅移动、禁用拷贝的类型 `M f(M&& x){return x;}` 与 `M g(){M x;return x;}` 可编译）和 `p2448-relaxed-constexpr`（constexpr 函数内非 constexpr static 局部定义允许，仅验证定义放宽，不等同运行期/常量求值语义）。缓存覆盖继续推进：最新审计 266/291（同一活动进程仍在首次构建剩余25个）；既有跨进程复用证据不变。

## 2026-12-18 0.10.69 前台响应优化

[clangd.js](../mkvoc_type_probe/vscode/clangd.js) 增加 `--background-index-priority=background`，降低首次模块预热时后台索引对前台 Outline/着色/hover/跳转的 CPU 抢占；resource-dir 稳定路径未变，升级不换缓存键。`editor.js` 新增强制断言并全部 PASS。VSIX [0.10.69](../build/mkvoc_type_probe/vscode/kwon-cpp-ifc-0.10.69.vsix) SHA-256 `99df78f3ec3491ee5b1b53defc2ef6c6200ce96ef1e7d997785c8bfd2d377fbc`；包内/dev clangd 仍 `83eba9e9…`；LLVM 补丁/lock 仍 `7f14442e…`。该低风险调整只缓解 CPU 抢占，模块首次构建的锁等待仍需后续让后台跳过/让出未缓存模块。

## 2026-12-18 矩阵补充（0.10.68 同包）· P2071R2 / P1169R4 / P2647R1 与稳定缓存实测

- [cpp23Extra.js](../tests/clangd/cpp23Extra.js) 扩充至 **9 项全部 PASS**：新增 `p2071-named-ucn`（命名 UCN 标识符 `\N{GREEK SMALL LETTER ALPHA}` 与字符串 `\N{GRINNING FACE}`）、`p1169-static-call-operator`（`static constexpr int operator()(int)` 与 `F{}(1)` 常量求值）、`p2647-static-constexpr-local`（constexpr 函数内 `static constexpr char x` 并 `static_assert(f()=='a')`）；
- 稳定缓存 0.10.68 已在实际 VS Code 会话验证进入 argv：`--resource-dir=%USERPROFILE%\Desktop\mkvoc\code\.kwon\toolchain\clang\23`，稳定目录内容 301 include/2 share 文件；该会话截至 19:27 日志 `Still waiting=0`，已构建 92 模块并复用 739 次；19:25–19:26 project closed 重启跨进程核对：重启前构建的 53 个唯一模块在重启后全部直接复用（`after_reused_prebuilt=53`），仅新增构建 82 个，证明稳定键缓存跨进程生效；剩余为新稳定键的首次冷完成，完成后重载/升级应直接复用；
- [editor.js](../tests/clangd/editor.js) 新增 hard assertion 锁定 clangd 必须收到工程稳定 `--resource-dir`，防止回归；
- [`p1467Semantics.js`](../tests/clangd/p1467Semantics.js) 由 20 扩至 **28 项全部 PASS**：新增条件运算结果类型（混合标准/扩展浮点）、列表初始化 narrowing 负例与 widening、用户定义转换选择（`operator _Float16()` vs `operator float()`）、`constexpr` 扩展浮点运算、复合赋值 widening/整数路径，以及 `long double` widening/混合算术结果类型（`decltype(1.0f16+1.0L)=long double`、`bf16+1.0L=long double`）、`_Float16`/`__bf16` 条件运算无序负例和 `_Complex _Float16` 声明/加法语法（`p1467Semantics.js` 现 30 项全 PASS；另实测 `_Complex __bf16` 被 Clang 拒绝，保留 complex bf16 缺口）；
- 实际会话 0.10.68 在 19:25–19:26 project closed 重启前后核对到 53 个重启前已构建模块全部复用、仅新增 82 个，证明稳定 resource-dir 缓存跨进程生效。

## 2026-12-18 矩阵复核（同 0.10.66）· P2280R4 探针与 P1467 外部库 trait 缺口

- P2280R4：新增 `p2280-unknown-reference-constexpr` 探针（按 GCC 测试补丁中 P2280R4 的 unknown reference 常量表达式用例：`array_size(param)` 对函数参数 `int const (&)[3]` 返回 3、`identity(2)`），当前 Clang 23.1.7 C++23 通过；[`tests/clangd/cpp23Extra.js`](../tests/clangd/cpp23Extra.js) 现 **6 项全部 PASS**；
- P1467R9 库层 trait：正确目标实测 `#include <type_traits>` + `#include <stdfloat>` 下 `std::is_floating_point_v<_Float16>`、`std::is_floating_point_v<__bf16>`、`std::is_floating_point_v<std::float16_t/bfloat16_t>`、`std::is_arithmetic_v<std::float16_t>` 均 static_assert 失败。检查 MSVC STL 14.52 `xtr1common` 第 205–211 行：`is_floating_point_v` 硬编码 `_Is_any_of_v<remove_cv_t<_Ty>, float, double, long double>` 且有 `_NO_SPECIALIZATIONS_OF_TYPE_TRAITS`；Clang 内建 `__is_floating_point(_Float16/__bf16)` 已为 true；
- 该 trait 缺口属于外部 MSVC STL，不通过覆盖 `type_traits` 或非法特化规避；保留在矩阵与 P1467 库层缺口。`<stdfloat>` 资源头仍为 0.10.66 的 16/bf16 别名实现，二进制/正式包未变。

## 2026-12-18 矩阵复核（同 0.10.66）· P2590R2 可用、P0533R9 外部库缺口

- P2590R2：新增 `p2590-start-lifetime-as` 探针，`#include <memory>` 下 `std::start_lifetime_as<S>(void*)` 在当前 MSVC STL/Clang 23.1.7 可解析；这只说明该库接口可用，不把官方 Clang C++23 状态页的 P2590R2 No 改写为编译器核心已实现；[`tests/clangd/cpp23Extra.js`](../tests/clangd/cpp23Extra.js) 现 **5 项全部 PASS**；
- P0533R9：按正确目标实测当前 MSVC STL + UCRT 的 `std::floor/ceil` 仍声明为普通 `_ACRTIMP` 函数，`constexpr double a = std::floor(1.5);` 报 `non-constexpr function 'floor' cannot be used in a constant expression`（`<math.h>` 原型）；这属于 MSVC STL/UCRT 库层缺口，不在 Clang 前端语法补丁范围，保留在矩阵 WP4；不将原先不适用于 C++23 的 `std::sqrt` 常量求值测试计入；此前用 `__builtin_sqrt` 等内建不能替代 `std::floor` 标准库声明检查；
- 其它 P2280R4/P1949R7 等工作项仍未完成，继续保留。

## 2026-12-18 P1467R9 前端子集（0.10.66）· 部分 `<stdfloat>` 标准名称

按 P1467R9 库层标准名称要求，为已实现扩展浮点类型补齐部分 `<stdfloat>`：

- 新增 Clang 资源头 [clang/lib/Headers/stdfloat](../third_party/llvm-project/clang/lib/Headers/stdfloat)，加入 [lib/Headers/CMakeLists.txt](../third_party/llvm-project/clang/lib/Headers/CMakeLists.txt) `core_files` 并同步到 dev/正式包 `lib/clang/23/include/stdfloat`；
- 仅 C++23 可用（C++20 包含报 `<stdfloat> is only available in C++23 and later`）；hosted 模式下先 `#include_next <stdfloat>` 交给系统库。实测 MSVC STL 14.52 的 `<stdfloat>` 虽存在但只声明空 `namespace std`，因此随后按编译器条件宏补充本机真正支持的类型别名：
  - `std::float16_t = _Float16`（`__STDCPP_FLOAT16_T__`）；
  - `std::bfloat16_t = __bf16`（`__STDCPP_BFLOAT16_T__`）；
- `std::float32_t / float64_t / float128_t` 不定义，因为相应扩展类型/宏尚不存在；负例 `std::float32_t x;` 诊断 `no type named 'float32_t' in namespace 'std'`；未来类型宏定义后头文件已预留对应 alias；
- 未将 `std::float16_t/bfloat16_t` 别名为 `float/double` 等标准类型，符合 P1467 禁止别名标准类型的要求；
- 新增 [tests/clangd/p1467Stdfloat.js](../tests/clangd/p1467Stdfloat.js)：**3 项全部 PASS**（16/bf16 别名与转换、`float32_t` 未定义负例、C++20 门控）；
- [`p1467Semantics.js`](../tests/clangd/p1467Semantics.js) 20 项、[`p1467.js`](../tests/clangd/p1467.js) 4 项通过；本批仅资源头/测试变化，二进制未变，沿用同二进制 `79bdac41…` 的官方 STL [quMDm3](../build/dev/native/p3/dev-stl-regression-quMDm3/results.json) `complete=true`、0 failed 与 133 账本 [final-audit59](../build/dev/native/p3/iteration-20261217/final-audit59/report.json) `108 passed / 25 failed`；
- **0.10.66 正式交付**：VSIX [kwon-cpp-ifc-0.10.66.vsix](../build/mkvoc_type_probe/vscode/kwon-cpp-ifc-0.10.66.vsix) SHA-256 `e3cb79c1d2b5c8c409f93fbd081046ff841298c192615c92739c8980902e0590`；资源头 `stdfloat` SHA-256 `9a1601d61f42d6671efd8a3a2a76523e1af88ce39ed423bad84cd035ca394ea4`；包内/dev clangd 仍为 `79bdac41…`，LLVM 补丁/lock `af0345d38873be0e72010e5bcd2dc3ecbb8777901a966a4eb9d92ffde4d2f2c0`；
- 仍缺：`float32_t/float64_t/float128_t` 真类型及别名、对应后缀/宏、完整标准库 <cmath>/<complex>/<format>/I/O/atomic 扩展重载、ABI/mangling/varargs。

## 2026-12-18 P1467R9 前端子集（0.10.65）· C++23 模式门控与 C++20 兼容

复核发现 0.10.63 的扩展浮点转换限制未限定语言模式，导致 C++17/20 下原本允许的 `_Float16 x=1.0f;`、`f16+bf16` 也被拒绝，超出 P1467R9（C++23）范围。修复：

- [ASTContext.cpp](../third_party/llvm-project/clang/lib/AST/ASTContext.cpp) 的 `isCXX23ExtendedFloatingPointType`、`areUnorderedExtendedFloatingTypes`、`isInvalidImplicitExtendedFloatConversion` 均先检查 `getLangOpts().CPlusPlus23`；非 C++23 模式返回 false，保留 Clang 原有转换/算术行为；
- C++23 下的 0.10.63 规范规则不变；`tests/clangd/p1467Semantics.js` 增加 `p1467-pre23-implicit-permissive`，在 `-std=c++20` 验证 `_Float16 x=1.0f` 与 `1.0f16+1.0bf16` 仍按旧行为通过（注意 `__bf16 y=1.0f16` 在改前 C++20 本就拒绝，未将其纳入兼容预期）；
- `p1467Semantics.js` 现 **20 项全部 PASS**；p1467.js 4 项通过；
- 官方 STL：[quMDm3](../build/dev/native/p3/dev-stl-regression-quMDm3/results.json) `complete=true`、`error=null`、0 failed（`watch 1327/1331/184`、`issue 105/1`、`guard 184/2`）；133 账本 [final-audit59](../build/dev/native/p3/iteration-20261217/final-audit59/report.json) `108 passed / 25 failed`；
- **0.10.65 正式交付**：VSIX [kwon-cpp-ifc-0.10.65.vsix](../build/mkvoc_type_probe/vscode/kwon-cpp-ifc-0.10.65.vsix) SHA-256 `f95cc7d5a2be1461782fe56c6044de238f791f0e5044093ba4c968bb21bde921`；包内/dev clangd `79bdac41d26a9fad2e24be78aec7176725ac99c7581ba270815e9bd577685a97`；dev/构建树 clang `cecd525755336d5aed0e0e7e253d8afaf2ecd10cf3c9042830ed2dcd07dd4075`；LLVM 补丁/lock `fd81d6f9efea52e44be7d39b0e3da56ef43291f197235a7bf22272b2eefae4d8`；
- 剩余缺口同 0.10.64：`_Float32/_Float64/_Float128`、f32/f64/f128、对应宏、完整 rank/subrank/overload、标准库、ABI/varargs/complex。

## 2026-12-18 P1467R9 前端子集（0.10.64）· 条件预定义宏与 bfloat16 字面量打印

- [InitPreprocessor.cpp](../third_party/llvm-project/clang/lib/Frontend/InitPreprocessor.cpp)：C++23 模式下且目标/类型可用时预定义 `__STDCPP_FLOAT16_T__=1`、`__STDCPP_BFLOAT16_T__=1`；`_Float32/_Float64/_Float128` 尚未实现，因此不定义对应 `__STDCPP_FLOAT32_T__/FLOAT64_T/FLOAT128_T`，避免库层误判能力；
- [StmtPrinter.cpp](../third_party/llvm-project/clang/lib/AST/StmtPrinter.cpp)：补齐 `BuiltinType::BFloat16` 的字面量后缀打印（`BF16`），防止 AST/Sema 诊断打印 bf16 浮点字面量触发 `llvm_unreachable`；`-ast-print` 实测输出 `constexpr __bf16 a = 3.BF16;`；
- [tests/clangd/p1467Semantics.js](../tests/clangd/p1467Semantics.js) 扩展至 **19 项全部 PASS**（新增预定义宏正反条件、bf16 字面量 AST 打印）；
- [tests/clangd/p1467.js](../tests/clangd/p1467.js) 4 项、[cpp23-frontend.js](../tests/clangd/cpp23-frontend.js) 357 项复测通过；
- 官方 STL：`sclALM` `complete=true`、`error=null`、0 failed（`watch 1327/1331/184`、`issue 105/1`、`guard 184/2`）；133 账本 [final-audit58](../build/dev/native/p3/iteration-20261217/final-audit58/report.json) `108 passed / 25 failed`；
- **0.10.64 正式交付**：VSIX [kwon-cpp-ifc-0.10.64.vsix](../build/mkvoc_type_probe/vscode/kwon-cpp-ifc-0.10.64.vsix)，SHA-256 `cb7520298dc62cfd59ecf7ba9d56caff7e2ec52cb84fe855c7d854e400d22fdb`；包内/dev clangd `98f1ec1beb70080fb1e16394e2240f96e1078a2d848d22dc49e7f1506c196fdf`；dev/构建树 clang `bedafa132be8270166d376b6b3523ff3591674439dbbc0aacb0eff91528df23c`；LLVM 补丁/lock `99e02aea805a8f46987158060f99e8f485bb4431b5b8302d711fd88c49626c1b`；
- 仍未完成：`_Float32/_Float64/_Float128` 类型与 f32/f64/f128 后缀、相应预定义宏、完整 rank/subrank 与精确 overload ranking、标准库 `<stdfloat>`/`std::floatN_t`、ABI/代码生成及 complex/varargs 组合。

## 2026-12-18 P1467R9 前端子集（0.10.63）· 隐式转换、常规算术与显式转换

依据 ISO C++23 P1467R9 的 `[conv.double]`、`[expr.arith.conv]`、`[expr.static.cast]` 规则，并参考 GCC 的 P1467 编译器 part，对已存在的扩展浮点类型 `_Float16`/`__bf16` 补齐转换语义（标准浮点 `float/double/long double` 之间保持原规则）：

- [ASTContext.h](../third_party/llvm-project/clang/include/clang/AST/ASTContext.h) / [ASTContext.cpp](../third_party/llvm-project/clang/lib/AST/ASTContext.cpp)：新增 `isCXX23ExtendedFloatingPointType`、`areUnorderedExtendedFloatingTypes`、`isInvalidImplicitExtendedFloatConversion`；
- [Sema.cpp](../third_party/llvm-project/clang/lib/Sema/Sema.cpp)、[SemaOverload.cpp](../third_party/llvm-project/clang/lib/Sema/SemaOverload.cpp)：标准→扩展浮点的隐式转换视为 narrowing 拒绝；`_Float16`↔`__bf16` rank 无序，双向隐式转换拒绝；扩展→标准浮点 widening 仍允许；
- [SemaExpr.cpp](../third_party/llvm-project/clang/lib/Sema/SemaExpr.cpp)：常规算术转换遇到无序扩展浮点对（`f16 + bf16`、比较等）返回 ill-formed，不再静默选择一边；与 `float/double/int` 的结果类型按 P1467 通过（`f16+float→float`、`f16+int→_Float16`、`bf16+int→__bf16`）；
- [SemaCast.cpp](../third_party/llvm-project/clang/lib/Sema/SemaCast.cpp)：按 `[expr.static.cast]` 允许任意浮点间显式转换，含标准↔扩展以及 `_Float16`↔`__bf16`；`clang -c` 生成目标文件验证后端可 lowering；
- 修复 Clang 自带资源头 [avx512fp16intrin.h](../third_party/llvm-project/clang/lib/Headers/avx512fp16intrin.h)：三个 `_mm*_setzero_ph` 返回的 128/256/512 位 `_Float16` 向量零初始化由 `0.0`（double narrowing，规范下非法）改为 `0.0f16`。此前标准规则使 clangd 在 MSVC `/std:c++23preview /permissive-` 编译全部 STL 时因该头失败，[回归 YvQSAJ](../build/dev/native/p3/dev-stl-regression-YvQSAJ/results.json) 暴露该回归；修复后同标志独立编译通过，[官方 STL QxMvAg](../build/dev/native/p3/dev-stl-regression-QxMvAg/results.json) 恢复基线结果。

### 验证

- 新增 [tests/clangd/p1467Semantics.js](../tests/clangd/p1467Semantics.js)：**17 项全部 PASS**（9 类隐式 narrowing/unordered 负例、扩展→标准 widening、标准/扩展双向显式转换含 f16↔bf16、函数实参/返回值 narrowing、常规算术结果类型、无序运算/比较负例、overload 歧义对照）；
- [tests/clangd/p1467.js](../tests/clangd/p1467.js) 4 项、[cpp23-frontend.js](../tests/clangd/cpp23-frontend.js) 357 项、[cpp23Extra.js](../tests/clangd/cpp23Extra.js) 4 项、[p2582Serialization.js](../tests/clangd/p2582Serialization.js) 68 项复测通过；
- 官方 STL：[QxMvAg](../build/dev/native/p3/dev-stl-regression-QxMvAg/results.json) `complete=true`、`error=null`、0 failed（`watch 1327/1331/184`、`issue 105/1`、`guard 184/2`）；133 账本 [final-audit57](../build/dev/native/p3/iteration-20261217/final-audit57/report.json) `108 passed / 25 failed`；
- **0.10.63 正式交付**：VSIX [kwon-cpp-ifc-0.10.63.vsix](../build/mkvoc_type_probe/vscode/kwon-cpp-ifc-0.10.63.vsix) SHA-256 `9054a08815ad093985986cfe29a3326120495819dcc885a8f36d53c7be36ab2f`；包内/dev clangd `a804b5266238aa7b386aee346dd304a969f0bc85f9f4a80ef313622305dbcd30`；dev/构建树 clang `97e4ab637ed7fc0d114cf42598d0514cf1eb2b6ebcbbbfc91ce2e5b04bf2a886`；LLVM 补丁/lock `e12431e4b2e51be2a0a249d0b3725f743f948c74ccd27d3f9e0886073b632ae0`；
- 仍未完成：`_Float32/_Float64/_Float128` 类型与 f32/f64/f128 后缀、`std::floatN_t`/`<stdfloat>`/库、完整 rank/subrank 表与精确 overload ranking、__float128/_Float128 ABI/mangling 与转换函数、complex/varargs 等组合；本轮只覆盖本机已有 `_Float16`/`__bf16` 的规范转换子集。

## 2026-12-18 P1467R9 前端子集 · bf16 字面量后缀（0.10.62）

按 ISO C++23 [P1467R9](https://www.open-std.org/jtc1/sc22/wg21/docs/papers/2022/p1467r9.html) 与 GCC 的编译器实现范围推进：先核对 GCC 文档/补丁与上游 LLVM PR #78503（open，未合入锁定基线），确认扩展浮点是类型系统、字面量、转换排名/重载、ABI、代码生成和标准库共同工程。本轮只落地可由规范条款和负例直接验证的 **bf16/BF16 字面量后缀**，不把部分支持冒充完整 P1467。

### 实现

- [LiteralSupport.cpp](../third_party/llvm-project/clang/lib/Lex/LiteralSupport.cpp) / [LiteralSupport.h](../third_party/llvm-project/clang/include/clang/Lex/LiteralSupport.h)：在数值字面量 parser 中增加 `isBFloat16`；仅浮点常量、且目标 `hasBFloat16Type()` 时接受 `bf16`/`BF16`（`b/B f/F 16`），拒绝整数常量 `1bf16`；非法/后缀截断仍走原诊断。
- [SemaExpr.cpp](../third_party/llvm-project/clang/lib/Sema/SemaExpr.cpp)：`isBFloat16` 字面量类型为 `Context.BFloat16Ty`（`__bf16`），与已有 `_Float16`/`f16`、`F16` 分支并列；保持其他浮点常量默认 `double` 等既有行为。
- 动态/常量语义：`constexpr __bf16 a = 1.0bf16;` 与 `2.0BF16` AST 均为 `FloatingLiteral ... '__bf16'`；`__bf16 add(__bf16,__bf16)` 语法检查通过；P1467 值保持转换允许 `double x = 1.0bf16;`。
- 新增 [tests/clangd/p1467.js](../tests/clangd/p1467.js) **4 项 PASS**：`_Float16` f16/F16 并存、`__bf16` bf16/BF16 正例、整数反例 `invalid digit 'b'`、bf16→double 值保持转换。

### 验证与边界

- [tests/clangd/cpp23-frontend.js](../tests/clangd/cpp23-frontend.js) 357 项、[cpp23Extra.js](../tests/clangd/cpp23Extra.js) 4 项、[p2582Serialization.js](../tests/clangd/p2582Serialization.js) 68 项复测通过；
- 官方 STL 定向回归：[results.json](../build/dev/native/p3/dev-stl-regression-TtYp85/results.json) `complete=true`、`error=null`、0 failed（`watch 1327/1331/184`、`issue 105/1`、`guard 184/2`）；
- 133 账本：[final-audit56/report.json](../build/dev/native/p3/iteration-20261217/final-audit56/report.json) `108 passed / 25 failed`；`moduleImplementation.js`、`nativeNavigation.js` 通过；
- 仍未实现：`_Float32`/`_Float64`/`_Float128` 关键字与类型、`f32/F32`、`f64/F64`、`f128/F128` 后缀、完整转换排名/重载规则（[GCC 编译器 part](https://gcc.gnu.org/pipermail/gcc-patches/2022-September/601850.html) 与 LLVM PR #78503 的其余部分）、`std::floatN_t`/`<stdfloat>` 标准名称、ABI/代码生成/库；继续作为跨类型系统/ABI/库层缺口保留。

### 0.10.62 正式交付

- 已打包安装：[kwon-cpp-ifc-0.10.62.vsix](../build/mkvoc_type_probe/vscode/kwon-cpp-ifc-0.10.62.vsix)，VSIX SHA-256 `f9ecea69ca1cf19000bb6fae48a60a59aa6eff657bd6cd3c6fe9dcc6b6116628`；
- 包内/dev clangd SHA-256 `f3fa271e5fde01348b8fa16b52d5f126898a233890c37166e6c53a91aeecac8f`；dev/构建树 clang `c8a30141640ebd9cfbe4db4ec35a13c4f9b751406674950fdd4e4e02895ce239`；
- LLVM 补丁与 lock `dc4888c1008c0e7d54099a99f8c5e7fea005c34c8632fc264c2d2ef563692533`，反向检查通过。

## 2026-12-18 接手复核 · 0.10.61 正式发布与 STL 崩溃修复

**判定基线**：P2582R1 的语义正确性以 ISO C++23 规范（[over.match.class.deduct] 与继承构造函数相关条款，参考当前草案文本 <https://eel.is/c++draft/over.match.class.deduct> 及其 C++23 对应措辞）为唯一裁判；MSVC、旧 Clang、LLVM PR #98788 的 `-verify` 期望和诊断措辞只作对照证据，不反向定义正确性。

在 GPT 接手完成第四批 dev 前端后，接手复核确认 [357 项前端检查](../tests/clangd/cpp23-frontend.js)、[PCH/AST 合并/命名模块导入 68 项](../tests/clangd/p2582Serialization.js) 均在当前源码通过；但用最终 dev clangd 首次运行官方 STL 定向回归时进程以 `0xC0000005` 崩溃（[失败原始结果](../build/dev/native/p3/dev-stl-regression-CMZrfm/results.json)，解析 `tuple:966` 的显式 guide 后刷新指引时触发）。

### 根因与修复

- 第四批在 `DeclareImplicitDeductionGuides` 的 Refresh 条件中直接调用 `Pattern->getTemplatedDecl()->getNumBases()`；`std::tuple` 主模板只有前向声明、由偏特化提供定义，其 `DefinitionData` 为空，解引用崩溃。
- 修复：Refresh 分支先取 `getDefinition()`；主模板无定义或没有直接基类时直接返回，不进入继承构造 refresh。改动位于 [SemaTemplateDeductionGuide.cpp](../third_party/llvm-project/clang/lib/Sema/SemaTemplateDeductionGuide.cpp)，同时清理诊断期间临时探针。
- 重建 `clang` 与 `clangd` 并用 `kwon-clang-dev` 同步 dev 副本后，[官方 STL 回归结果](../build/dev/native/p3/dev-stl-regression-Me0DXH/results.json) `complete=true`、`error=null`、0 failed（`watch passed=1327/pending=1331/review=184`、`issue 105/1`、`guard 184/2`）；357 项前端与 68 项跨文件检查复测通过；133 账本 [final-audit55/report.json](../build/dev/native/p3/iteration-20261217/final-audit55/report.json) 为 `108 passed / 25 failed`；`moduleImplementation.js`、`editor.js` 与实际工程 `nativeNavigation.js` 通过。
- 已同步 LLVM 补丁与 lock，重新打包安装正式版 **0.10.61**：

| 产物 | SHA-256 |
|---|---|
| 正式 VSIX `0.10.61` | `f63cdbea6436ed68dee05986b2610f1e9ebcef73c060976254631ccd146c830b` |
| 包内与 dev clangd | `42294b1312e1b38bee3547335f51477997b5ad20495ab4c779b672ebb669989b` |
| dev/构建树 clang | `6403629078ffd6a2645b82fe69695786ae4c762d0930a4b447516b86180d6610` |
| LLVM 补丁与 lock | `85fecdd17b11cd451e1ada786d41d086b17abdcd4f8625705a78fce02ce3f8bb` |

- 经验已写回 [工程复盘](engineering-lessons.md)：任何 Sema/推导指引改动即使前端与 PCH 全绿，也必须在最终 dev 二进制上先跑官方 STL 定向回归再打包。

### 后续前端补充：上游已实现特性的本地探针

新增 [tests/clangd/cpp23Extra.js](../tests/clangd/cpp23Extra.js)，对矩阵中“上游 Clang 已支持但本地尚未逐项验证”的 C++23 特性补最小探针，当前 **4 项全部 PASS**：

- P2589R1 `static operator[]`：`static constexpr int operator[](int)` 可通过对象调用并用于 `static_assert`；
- P0847R7 deducing this：`template<class Self> constexpr int f(this Self&&)` 在 constexpr 中调用通过；
- P2128R6 多维下标：`operator[](int,int)` 与 `M{}[1,2]` 通过；
- P2718R0 range-for 生命周期：临时聚合在 range-for 期间保持有效，析构函数将元素改写为 999 的运行时探针仍得到原值之和 3。

## 2026-12-18 GPT 第四批 · 等调用实参确定后再推导继承指引的返回类型

同一套[前端检查](../tests/clangd/cpp23-frontend.js)从 **330/357** 提升至 **357/357**，其中 355 项涉及 P2582R1。原有 306 项全部保留。新增的[跨文件检查](../tests/clangd/p2582Imports.js)单独计数，68 项通过，0 项跳过。范围限于 dev 前端，未运行 STL、F12、实际工程或 GUI，未改正式环境。

### 问题分析

[新增 51 个用例](../tests/clangd/p2582Dependent.js)中有 33 个正例和 18 个反例。用同一份源码、断言和诊断要求检查两个版本。[改前日志](../build/dev/native/p3/fe-dependent-results-20261218/known-original.log)和[逐项对照](../build/dev/native/p3/fe-dependent-results-20261218/assessment.csv)显示 27 项失败。

| 旧版表现 | 数量 | 能区分原因的检查 |
|---|---:|---|
| 过早淘汰候选 | 18 | 让 `A<U,sizeof(U)>` 匹配 `A<T,4>`，传入不同宽度的类型。覆盖成员类型、嵌套模板、别名、多层继承及默认实参 |
| 选中错误类型 | 5 | 4 处回退到未加 `const` 的类型，另 1 处误用派生类的默认值。用静态断言和 AST 同时检查 |
| 拒绝反例时误伤其他调用或缺失原因 | 4 | 1 处同时拒绝了应成功的调用，1 处漏掉约束不满足的说明，2 处漏掉缺少嵌套类型的说明 |

按[标准草案中继承构造函数和别名模板的推导规则](https://eel.is/c++draft/over.match.class.deduct)核对 [LLVM PR #98788 草案](https://lists.llvm.org/pipermail/cfe-commits/Week-of-Mon-20240708/598088.html)、[上游问题 #126489](https://github.com/llvm/llvm-project/issues/126489)和本地 LLVM 23.1.7。没有查到能在锁定版本直接启用并覆盖这批调用的配置或完整修复。早期推导结果缺失与实参相互冲突需要分开处理。

### 实现验证

- [推导指引生成](../third_party/llvm-project/clang/lib/Sema/SemaTemplateDeductionGuide.cpp)保留可直接推导的路径。对仍依赖实参的结果，用隐藏类模板的偏特化表达 `typename CC<R>::type`，交给 Clang 实例化和替换失败机制处理。同一个继承声明后续新增的指引可复用映射，不同继承声明分开处理。推导发生冲突时清空部分绑定，让原指引的默认实参有机会生效。
- 中间版本出现 20 次 AST 输出崩溃。语义检查可以成功，但占位符还保留辅助类型的别名，打印器需要实际类特化。[初始化处理](../third_party/llvm-project/clang/lib/Sema/SemaInit.cpp)在写入推导结果前还原实际类型。[进程检查](../tests/clangd/frontendProcess.js)能识别驱动转成普通失败退出码的崩溃。[同一组 41 份日志回放](../build/dev/native/p3/fe-dependent-results-20261218/crash-replay.log)在中间版本检出 20 次，最终版本 0 次。
- [最终前端日志](../build/dev/native/p3/fe-dependent-results-20261218/known-final.log)通过全部 357 项。新增反例要求只有一条错误且原因符合预期。正例要求静态类型断言成立，AST 能正常输出推导后的变量类型。

### 跨场景复测

正常回读预编译头和命名模块仍可能遗漏跨 AST 合并问题。[ASTMerge](https://clang.llvm.org/doxygen/ASTMerge_8cpp_source.html)按词法声明遍历，因此将辅助模板和偏特化作为隐藏声明一起保留。[AST 导入](../third_party/llvm-project/clang/lib/AST/ASTImporter.cpp)在比较同名函数模板之前先区分模板参数的数量和种类，避免合法重载触发错误的单一定义规则诊断。保留两个真实声明冲突反例。

[序列化脚本](../tests/clangd/p2582Serialization.js)中新增 20 次构建、42 次读回正反检查和 6 次独立对照。写入前先触发推导，导入后换实参重新推导，启用 `-Werror=odr`。[旧版](../build/dev/native/p3/fe-dependent-results-20261218/round-old.log)通过 15 项、失败 17 项、跳过 36 项。[最终版本](../build/dev/native/p3/fe-dependent-results-20261218/round-final.log)通过 68 项，失败和跳过均为 0。已有三组跨文件检查也通过。

### 交付和未决项

- [MSVC 14.52 与 dev 的 51 项对照](../build/dev/native/p3/fe-dependent-results-20261218/assessment.csv)有 39 项接受或拒绝一致。按 ISO C++23 规则而非 MSVC 结果归类：9 个正例本地按规范推导成功，MSVC 推导失败（显式类型仅证明目标可构造，不证明推导）；3 个反例 `width-fixed-miss`、`width-plus-miss`、`default-n-miss` 的基类非类型实参不匹配，按规范应拒绝，MSVC 仍接受属 MSVC 偏差。手写[独立偏特化对照](../build/dev/native/p3/fe-dependent-results-20261218/oracle.py)的默认参数、非类型参数和宽度检查[均通过](../build/dev/native/p3/fe-dependent-results-20261218/oracle.log)，支持本地行为。两编译器 12 处分歧保留记录，但不计作本地 P2582 语义缺陷。[上一批 23 处分歧](../build/dev/native/p3/fe-dependent-results-20261218/prior-23.csv)另行复测，接受结果、变量类型及选中的指引均未变化。
- [LLVM 草案的 Sema 原始检查](../build/dev/native/p3/fe-dependent-results-20261218/pr-final.log)有 99 条 note、5 条 error 匹配差异；[模块检查](../build/dev/native/p3/fe-dependent-results-20261218/imported/verify.log)有 4 条 note 差异。ISO C++23 不规定诊断 note/措辞或限定名的逐字形式，草案 `-verify` 期望也不是规范文本；按规范复核，test8 的固定 `Base<int>` + `using Base<T>::Base` 无法从引入 guides 反推 T，拒绝与规范例子及两套编译器一致，test10 仅限定名末尾 `::` 差异；其余差异属于草案快照/诊断文本匹配，不能据此把本地实现判为语义不通过。仍保留为诊断质量工作项：部分替换失败会显示内部 `__ctad_result_…` 名称，应改为用户可理解的规范措辞；这不改变 P2582R1 语义结论。
- 复用原 x64 构建树增量构建 `clang` 和 `clangd`。第四批当时的 dev Clang SHA-256 前缀为 `132febae`，dev clangd 为 `8a03e1aa`，补丁为 `e5cb6e78…`（批内快照，已被顶部 0.10.61 接手复核的崩溃修复与正式产物取代）。[LLVM 补丁](../third_party/patches/clangd-p3.patch)与[版本锁](../third_party/lock.json)现同步为 `85fecdd1…`，反向应用检查通过。
- [工程复盘](engineering-lessons.md)记录下次应提前检查的条件。先让改前版本重现漏检，再复用相同的用例、诊断要求和统计方式验证新版本。

## 2026-12-18 第三批 · 继承推导指引的语义和跨文件验证

同一套 [306 项前端检查](../tests/clangd/cpp23-frontend.js)，改前通过 244 项，改后通过 **306 项**。其中 P2582R1 相关检查从 242/304 提升到 **304/304**。另跑了 [PCH、AST 合并和命名模块导入](../tests/clangd/p2582Serialization.js)，均通过。没有跑 STL 回归、F12 全量测试或 GUI 测试，没有更新正式扩展。

[改前日志](../build/dev/native/p3/fe-p2582-complete-20261218/known-original.log) · [改后日志](../build/dev/native/p3/fe-p2582-complete-20261218/known-final.log) · [跨文件检查](../build/dev/native/p3/fe-p2582-complete-20261218/round-final.log) · [新增用例逐项对照](../build/dev/native/p3/fe-p2582-complete-20261218/compared.csv)

### 62 项变化如何计数

[新增的 113 项](../tests/clangd/p2582Guides.js)包含 84 个正例和 29 个反例，改前通过 52 项，改后通过 113 项。每项单独编译，不依赖库头文件。正例检查实际类型，关键用例还检查 AST 中被选中的指引。反例要求诊断匹配，崩溃或异常退出计为失败。

| 改前行为 | 数量 | 改后检查 |
|---|---:|---|
| 找不到可行的候选 | 28 | 检查基类别名、实参包装、默认值、偏特化、嵌套类、复制推导和多层继承 |
| 推导结果不符合类型断言 | 20 | 检查实参换序、固定实参、用户声明的指引、参数包和后声明指引 |
| 误判条件 `explicit` | 3 | 先替换基类和构造函数模板的实参，再计算条件 |
| 错误接受了初始化 | 1 | 后声明的指引使结果从 `B<int*>` 变为 `B<int>`，随后应当[拒绝用指针构造](../build/dev/native/p3/fe-p2582-complete-20261218/audit-final/p2582-guide-late-pack.err) |
| 原本也拒绝，但原因、阶段或来源有误 | 9 | 检查约束、复制指引来源、显式构造和最终构造失败 |
| 旧测试的约束诊断期望写反 | 1 | `Base<U,T>` 对应 `Base<Y,X>`，调用 `(char*, long*)` 绑定 `X=char, Y=long`，仍须因约束不满足而失败 |

旧的后声明指引测试同时接受 `const int *` 和 `int const *` 两种 AST 打印形式，保留类型断言。这一项改前与改后都通过，不计入提升数。

### 实现与验证边界

- [Clang Sema](../third_party/llvm-project/clang/lib/Sema/SemaTemplateDeductionGuide.cpp) 按[类模板实参推导规则](https://eel.is/c++draft/over.match.class.deduct)复用别名指引的参数生成和替换过程。移除了按名称和参数位置猜测对应关系的旧逻辑。反推派生类实参后，再代回完整的直接基类类型，防止把 `A<2,7>` 当成 `A<N,N+1>`。嵌套模板按层替换，`explicit(bool)` 用 [Sema::instantiateExplicitSpecifier](https://clang.llvm.org/doxygen/SemaTemplateInstantiateDecl_8cpp_source.html) 处理。
- [重载决议](../third_party/llvm-project/clang/lib/Sema/SemaOverload.cpp)保留用户指引的来源和复制候选身份。主模板的指引仍参与推导。项目原有的**偏特化构造函数扩展**也保留，使用 Clang 的模式匹配和偏序选择，不把扩展用例算作标准已要求的行为。
- [MSVC 14.52 对照](../build/dev/native/p3/fe-p2582-complete-20261218/compared.csv)中，90/113 项接受或拒绝结果一致。另 23 项 MSVC 报 C2641 共 18 项、C2607 共 4 项、C7602 共 1 项。[显式写出目标类型](../build/dev/native/p3/fe-p2582-complete-20261218/controls/controls.csv)后双方都能构造。分歧涵盖多层与后声明指引、默认值、模板实参匹配、嵌套类及偏特化扩展。显式构造仅验证目标类型及其构造函数可用，保留推导分歧。
- [LLVM PR #98788 草案](https://lists.llvm.org/pipermail/cfe-commits/Week-of-Mon-20240708/598088.html)的原始 `-verify` 未完全通过。[Sema 样例](../build/dev/native/p3/fe-p2582-complete-20261218/pr-final.log)有 99 条 note 和 5 条 error 匹配差异。test8 的直接基类是 `Base<int>`，`using Base<T>::Base` 不能使直接基类提供可推导的 `T`，本地在推导时拒绝两处调用。test10 的错误位置相同，类型名末尾相差 `::`。[模块样例](../build/dev/native/p3/fe-p2582-complete-20261218/imported/verify.log)另有 4 条 note 匹配差异。缺少 `U` 的反例按预期拒绝，导入后可追踪到基类构造函数和复制指引。保留草案预期和原始计数。
- 复用 LLVM 23.1.7 的 x64 构建树，增量构建 `clang` 与 `clangd`。dev Clang 从 `ce905b76…` 更新至 `b03da4a3…`，dev clangd 为 `3164fc05…`。[补丁](../third_party/patches/clangd-p3.patch)和[版本锁](../third_party/lock.json)同步，摘要为 `f552832b…`。这些结果覆盖本地测试范围，尚不能证明完整的 P2582R1 一致性。

## 2026-12-18 第二批 · 多层继承与后声明的指引

在同一套 [193 项前端测试](../tests/clangd/cpp23-frontend.js)上，改前通过 157 项，改后通过 193 项。原有 133 项均保持通过。[新增的 60 项](../tests/clangd/p2582Inherited.js)不依赖标准库，包含 44 个正例和 16 个反例。另测 [PCH 序列化与回读](../tests/clangd/p2582Serialization.js)，结果通过。

| 变化 | 数量 | 证据 |
|---|---:|---|
| 构造模板有额外参数的正例 | 18 | 对照直接继承和多层继承，检查依赖默认值、非类型参数、约束和参数重排。[实参重排 AST](../build/dev/native/p3/fe-inherited-20261218/final/shift.ast) 中 `(int, char, int)` 推导为 `C<char>` |
| 类模板带参数包的正例 | 6 | 覆盖类型、非类型、模板模板参数包，以及固定前缀和空尾包。[混合参数包 AST](../build/dev/native/p3/fe-inherited-20261218/final/mixed-pack.ast) |
| 新声明的模板推导指引 | 3 | 检查首次推导后新增指引、再次调用及约束过滤。[同一文件的三次推导](../build/dev/native/p3/fe-inherited-20261218/final/late-constraint.ast)分别得到 `B<int>`、`B<const int*>` 和 `B<char*>` |
| 被拒绝的原因得到修正 | 9 | 改前缺少候选，改后 8 项按约束拒绝，1 项按显式构造的复制列表初始化规则拒绝。这 9 项改前也未通过编译 |
| 其余新增对照 | 24 | 改前与改后均通过，包括直接继承、未继承构造函数、C++20 模式及显式指定类型的对照 |

[改前日志](../build/dev/native/p3/fe-inherited-20261218/known-before.log) · [改后日志](../build/dev/native/p3/fe-inherited-20261218/known-suite.log) · [60 项对照表](../build/dev/native/p3/fe-inherited-20261218/assessment.csv) · [PCH 日志](../build/dev/native/p3/fe-inherited-20261218/round-suite.log)

### 实现与边界

- [Clang Sema](../third_party/llvm-project/clang/lib/Sema/SemaTemplateDeductionGuide.cpp) 按[类模板实参推导规则](https://eel.is/c++draft/over.match.class.deduct)处理已有指引。中间指引将类和构造函数的模板参数放在同一层。先替换类参数，再依次重新绑定构造参数、默认值与约束。尾部参数包合并为一个模板实参，由 Clang 的 `SubstParmTypes` 展开函数形参。再次查找时按对应的继承声明和来源指引去重，新出现的指引走原有变换流程。
- 改前 dev Clang 为 `85f6a2ed…`，改后为 `ce905b76…`，目标为 x64 Windows MSVC。与 MSVC 14.52 比较编译接受或拒绝结果，60 项中 59 项一致。[唯一分歧](../build/dev/native/p3/fe-inherited-20261218/deep.cpp)为 `A → B → C → D`。Clang [选中的指引](../build/dev/native/p3/fe-inherited-20261218/final/deep.ast)返回 `D<int>`，MSVC [报 C2641](../build/dev/native/p3/fe-inherited-20261218/before/deep.cl)。[显式指定 D<int>](../build/dev/native/p3/fe-inherited-20261218/real-deep.cpp)两边均接受。此项保留编译器分歧。
- [LLVM PR #98788](https://lists.llvm.org/pipermail/cfe-commits/Week-of-Mon-20240708/598088.html) 缓存样例的 [原始 -verify 诊断](../build/dev/native/p3/fe-inherited-20261218/pr-final.log)与上一批相同，仍有 101 条 note 和 5 条 error 匹配差异。项目测试通过不代表上游用例完整通过。后声明指引的刷新范围仍限于参数写全、没有类参数包的直接基类。未验证任意偏特化组合或 ASTImporter 全路径。
- 已增量构建 Clang 和 clangd，dev clangd 为 `4177bd15…`。更新了 LLVM 补丁及版本锁。未跑 STL、编辑器或 GUI 测试，未变更正式扩展。

## 2026-12-18 第一批 · dev 前端

本次在原有 102 项探针基础上补了 31 项。使用同一批 133 项检查，改前通过 113 项，改后通过 133 项。其中 16 个正例修正了推导失败或类型错误，4 个反例原本也被拒绝，现在可以确认具体拒绝原因。其余 11 个新增对照项在修改前后均通过。另有独立 PCH 回读测试通过。这些数字只反映本批覆盖的场景。

| 问题 | 实现与检查 |
|---|---|
| 基类实参包含固定值、重复参数、指针或嵌套类型 | [推导指引生成](../third_party/llvm-project/clang/lib/Sema/SemaTemplateDeductionGuide.cpp)对完整提供实参的非参数包主模板复用 Clang 的模板替换。构造形参、模板头和约束使用同一组实参。保留偏特化和参数包原有路径 |
| 嵌套类、重复继承同一模板的不同特化 | 先代入外层实参，按直接基类分别处理构造函数。`using G::F::F` 与 `using F<U,T,int>::F` 均推导出 `G<char,bool>`，同名歧义和无关限定符作为反例 |
| 非模板指引改变推导结果、二次查找仍使用旧目标 | 从基类返回的特化反推派生实参，校验派生约束。在后续查找中补入新可见的非模板指引。[先后两次推导](../build/dev/native/p3/fe-conformance-20261218/common-non_later.cpp)分别得到 `B<int>` 与 `B<char>` |
| 自有构造与继承构造竞争、默认构造产生歧义 | 保留派生类假想默认指引。[候选排序](../third_party/llvm-project/clang/lib/Sema/SemaOverload.cpp)只比较显式传入的实参所对应的形参，同辈基类间仍可能歧义 |
| 多层继承丢失上层约束 | 对中间指引的模板参数与类参数对应的情况，继续代入已经变换过的签名和约束。正例检查最终类型，反例检查约束诊断 |

### 本次验证

- [前端脚本](../tests/clangd/cpp23-frontend.js)和 [PCH 脚本](../tests/clangd/p2582Serialization.js)默认使用 `build/dev/native/clangd/bin/clang.exe`，以 `-std=c++23` 检查，另保留 C++20 反例。PCH 写入前先触发推导，回读后用不同类型再推导。[改前](../build/dev/native/p3/fe-conformance-20261218/old-with-new-probes.log) · [改后](../build/dev/native/p3/fe-conformance-20261218/known-final.log) · [PCH](../build/dev/native/p3/fe-conformance-20261218/round-final.log)
- 改前使用 0.10.60 同构建树的 Clang 快照 `116e9f2f…`。原 dev 目录里的 `clang.exe` 摘要为 `50536cb4…`，与该构建树不一致，单独保留。最终 dev Clang 为 `85f6a2ed…`，clangd 为 `01bd468a…`。两者均来自增量构建。更新了 [LLVM 补丁](../third_party/patches/clangd-p3.patch)和[版本锁](../third_party/lock.json)，反向应用检查通过。正式 VSIX 未更新。
- x64 MSVC 14.52 与 dev Clang 对照了 [7 个独立源码](../build/dev/native/p3/fe-conformance-20261218/)（`common-*.cpp`）。MSVC 使用 `/Zs /TP /std:c++23 /permissive- /utf-8 /Zc:__cplusplus`。两边均接受两种基类拼写和后声明指引，均拒绝无继承声明、无法反推参数的固定基类和下述两次有争议的调用。未引入 STL 头文件。
- 改前与[第一版](../build/dev/native/p3/dev-stl-regression-ZxOpji/results.json)、[第二版](../build/dev/native/p3/dev-stl-regression-Oit63a/results.json)的 3,134 个 STL 定向位置逐项对比，位置、落点及状态均未变。1,331 项 pending、187 项 review，退出码 2。后续仅测前端，最终二进制未跑 STL。未跑 297,223 个位置的全量测试。

### 和上游的差异

对照 [P2582R1](https://www.open-std.org/jtc1/sc22/wg21/docs/papers/2022/p2582r1.pdf)、[标准条文](https://eel.is/c++draft/over.match.class.deduct)和 [LLVM PR #98788](https://lists.llvm.org/pipermail/cfe-commits/Week-of-Mon-20240708/598088.html) 的本地缓存用例。[原始 -verify 结果](../build/dev/native/p3/fe-conformance-20261218/pr-final.log)仍未通过。106 条差异中 101 条是 note 的匹配差异，另有 5 条 error 的匹配差异，集中在两组。

- 第 8 组的实际基类为 `Base<int>`，但写了 `using Base<T>::Base`。草案用例预期整型实参能推导，字符实参在实例化后报错。两套编译器都在推导阶段拒绝这两次调用。按基类列表推导时，固定的 `int` 无法反推 `T`。保留[整型](../build/dev/native/p3/fe-conformance-20261218/common-pr8-int.cpp)和[字符](../build/dev/native/p3/fe-conformance-20261218/common-pr8-char.cpp)的分歧记录，不据此扩大推导范围。
- 第 10 组均拒绝，诊断中的限定名相差末尾的 `::`。未调整期望文本。

仍需独立评估多层继承附带额外构造模板参数、参数包和后声明模板指引的组合，以及 ASTImporter 等路径。P1467、P1949 等其他特性不在本批实现范围。

> 下文保留 0.10.60 不同阶段的历史快照。此前的[复核说明](engineering-lessons.md#本次复核的数字和边界)对应本次修改前的文件。

## 1. 当前结果（0.10.60 快照）

锁定 Clang 23.1.7 的 C++23 前端仍未达到“完整支持”，但已落地并持续扩展 **P2582R1 继承构造函数 CTAD 的安全子集**。

- 源码改动：`third_party/llvm-project/clang/lib/Sema/SemaTemplateDeductionGuide.cpp`、`clang/include/clang/AST/DeclCXX.h`；
- 已支持：直接基类/依赖基类别名/嵌套依赖基类 `using Base<...>::Base`；类型、非类型、模板模板参数的同序与重排映射；参数包基类（含固定参数+尾部包、模板模板+尾部包）；默认/依赖型默认模板参数代入与重排递归重写；自有构造与继承构造并存、多直接基类；基类显式 guides（含约束、默认参数、模板模板参数、重排与去重）；
- 安全边界：非类型/模板模板参数包、非类型依赖默认值等未实现组合保持安全跳过，不生成错误 guide；不把子集宣称为完整 P2582R1；
- 验证：[tests/clangd/cpp23-frontend.js](../tests/clangd/cpp23-frontend.js) 共 **102 项探针全部通过**；官方 STL 回归 `0 failed`，133 账本 `108 passed / 25 failed`；0.10.34 快照上 `tests/clangd/syntax.py` 退出码 0（clangd navigation 19/19，日志 `build/dev/native/p3/frontend-audit/syntax-after-0.10.34.log`）；0.10.60 缓存迁移后另外通过 `index.js`、`editor.js`、`modules.js` 与官方 STL 回归。

## 2. 正反例与 AST 证据

新增测试脚本：[tests/clangd/cpp23-frontend.js](../tests/clangd/cpp23-frontend.js)，全部通过：

| 探针 | 预期/结果 |
|---|---|
| `B b{42};`（`B<T> : A<T>`，`using A<T>::A`，`A(T)`） | 通过，`decltype(b)==B<int>`；AST 出现 `auto (T) -> B<T>` 隐式 guide |
| `B b1{1}; B b2{1,2};`（多继承构造重载） | 通过，均推导为 `B<int>` |
| `PD p{1,2.0};`（两个模板参数同序） | 通过，推导为 `PD<int,double>` |
| `ED e = 5;`（显式基类构造） | 按标准失败，诊断明确提示 `explicit constructor is not a candidate` |
| `SD s{1,2.0};`（交换模板参数 `PB<U,T>`） | 通过：AST 生成 `auto (U,T) -> SD<T,U>`，推导为 `SD<double,int>` |
| `PD p{1,2.0};`（基类有额外默认模板参数 `U=double`，仅 `using PB<T>::PB`） | 通过：AST 生成 `auto (T, double) -> PD<T>`，推导为 `PD<int>` |
| `using Base=A<T>; using Base::Base;`（依赖基类别名） | 通过，`B b{42}` 推导为 `B<int>` |
| `A(T) requires HasX<T>` + `B<U,T=void> : A<U>`（重排映射下的基类构造约束） | 通过，`B b{X{}}` 推导为 `B<X,void>`；约束随参数重映射正确生效 |
| `A(int)` + `template<class T> A(T) -> A<T>` 的显式基类 deduction guide 被 `B : A<T>` 继承 | 通过：生成 `auto (T) -> B<T>`，`B b{42}` 推导为 `B<int>` |
| `template<class T> A(T) -> A<T> requires HasX<T>` + `B<U,T=void> : A<U>`（显式 guide 约束重映射） | 通过：约束重写为 `HasX<U>`，`B b{X{}}` 推导为 `B<X,void>` |
| `A(T,U)` + `A(T,U)->A<T,U>` 显式 guide + `B<T,U> : A<U,T>`（重排映射 + 去重） | 通过：不再与继承隐式 guide 重复产生歧义，`B b{1,2.0}` 推导为 `B<double,int>` |
| `A(T, U=void)` + `template<class T,class U=void> A(T)->A<T,U>` + `B<T,U=void> : A<T>`（显式 guide 额外默认模板参数） | 通过：`B b{42}` 推导为 `B<int,void>` |