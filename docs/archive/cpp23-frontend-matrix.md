# Kwon 锁定 Clang 23.1.7 的 C++23 前端一致性矩阵

日期：2026-12-17（Asia/Shanghai）

> 2026-12-18 更新（当前正式版 0.10.85；**延迟口径更正**：`latencyAudit.js` 初版误用请求ID作耗时，已修正并加自检 `latencyAuditSelf.js`；真实 0.10.76 实时窗口 Outline 成功中位1734ms/P90 10615ms、Token 中位5402ms/P90 14602ms，hover 中位1ms，详见 native-p3 顶部更正；** 下表前端语义基线自 0.10.66 保持，期间 0.10.67–0.10.76 为导航/缓存/clangd 性能与快照修复）。差异判定以 ISO C++23 规范条款为准；MSVC、LLVM PR #98788 草案 `-verify` 与诊断措辞仅作对照，不作为正确性裁判。前端通过 357 项检查（其中 355 项与 P2582R1 相关），[cpp23Extra.js](../tests/clangd/cpp23Extra.js) 12 项、[p1467.js](../tests/clangd/p1467.js) 4 项与 [p1467Semantics.js](../tests/clangd/p1467Semantics.js) 32 项 P1467 探针通过（含 C++20 兼容；新增类型独立性/内建 floating trait），PCH、AST 合并、命名模块导入 68 项通过；最新 clangd 二进制官方 STL 定向回归 [QaC815](../build/dev/native/p3/dev-stl-regression-QaC815/results.json) `complete=true`、0 failed，133 账本 [final-audit61](../build/dev/native/p3/iteration-20261217/final-audit61/report.json) `108 passed / 25 failed`。外部库 8 项缺口已由 [p1467LibraryGaps.js](../tests/clangd/p1467LibraryGaps.js) 复现。真实 `_Float32/_Float64/_Float128` 实现边界见 [设计记录](p1467-float32-design.md)。GPT 第四批重写、MSVC/LLVM 草案分歧与接手复核见[最新前端报告](cpp23-frontend-report.md)。下文各版本的能力边界与摘要按历史快照保留。

## 1. 结论先行

**当前锁定的 Clang 23.1.7 不能称为完整支持 C++23。** 官方 C++23 状态页总体仍为 `Partial`；本地实测也确认仍有前端/标准库缺口。本文件固定当前审计基线，逐项区分：官方状态、Kwon 本地实测、缺口层级（前端/库/ABI）与后续工作包。

本文件不把“已通过 Kwon 48+37 项语法样例和 MSVC STL 定向回归”写成完整 C++23 支持。

## 2. 官方状态与本机实测（Clang 23.1.7，commit 6532c21545b7）

| 特性 | 官方 C++23 状态 | 本地最小探针结果 | 归因/处置 |
|---|---|---|---|
| P2582R1 继承构造函数的 CTAD | No（上游）；**本地已实现安全子集** | `B b{42};`、多构造 `B b2{1,2}`、双模板参数 `PD p{1,2.0}`、显式构造反例、交换参数限制探针均符合预期；AST 显示生成了 `auto (T) -> B<T>` inherited guide | 在 `SemaTemplateDeductionGuide.cpp` 为直接基类且模板实参与派生参数同序的 `using Base<...>::Base` 从基类构造函数生成派生 guide；不支持的交换参数映射仍安全失败、不猜测。完整 P2582 仍需处理任意参数映射、基类显式 guide、依赖基类 using 等 |
| P1949R7 Unicode 标识符 NFC | Partial | [p1949.js](../tests/clangd/p1949.js) **5 项 PASS**：NFC 的 é/希腊 α/中文/CJK、UCN `\u00E9x`、middle-dot continue 通过；非 NFC 组合序列报 normalization form C，组合符/middle-dot 作首字符及真实 emoji `<U+1F600>` 拒绝 | 本地 NFC+XID 核心行为有定向探针；官方 partial 与其余 UAX31/DR 细则仍需逐项核对，暂记部分可用 |
| P1467R9 扩展浮点类型与标准名称 | No（上游）；本地已实现 `_Float16/__bf16/_Float32/_Float64/_Float128` 核心子集 | **0.10.80**：`_Float16`/`__bf16` 原有转换/算术/后缀/宏/部分 `<stdfloat>` 通过；新增独立 `BuiltinType::Float32/Float64` 与 `_Float128` 标准拼写（复用真 binary128 `Float128`），`f32/F32/f64/F64/f128/F128` 后缀、`sizeof` 4/8/16、类型独立性、宏 `__STDCPP_FLOAT32_T__/64_T__/128_T__`、`std::float32_t/64_t/128_t` 别名通过；P1467 扩展间 narrowing/widening 方向（`_Float32→_Float64` 允许、`_Float128→_Float64→_Float32` 及标准→扩展隐式 narrowing 拒绝）、显式转换通过；StmtPrinter F32/F64、PCH 预定义 ID75/76 与回读、Itanium DF32_/DF64_、Microsoft `__clang::_Float32/64/128`、LLVM float/double/fp128 Codegen、`-c` obj 生成通过；候选 clang 357前端+68PCH+STL0failed/3134+账本108/25。**边界**：`_Float128` 运行库/ABI/varargs、complex32/64/128、完整 overload 矩阵与外部 MSVC STL trait/limits/cmath/complex/format/charconv/ostream 缺口仍未完成；不能称完整 P1467。设计/证据见 [真类型设计记录](p1467-float32-design.md) 与 native-p3 顶部 | GCC/上游 P1467 完整实现仍需标准库与 ABI 全验证 |
| P0533R9 `constexpr <cmath>/<cstdlib>` | 原记录为 No；当前 MSVC STL/UCRT 未提供 | 正确目标 `std::floor/std::ceil` 实测：普通 `_ACRTIMP` 声明，`constexpr double a = std::floor(1.5);` 报 `non-constexpr function 'floor'`；[P0533R9](https://www.open-std.org/jtc1/sc22/wg21/docs/papers/2021/p0533r9.pdf) 列有 `std::floor`；原 `std::sqrt` 到 C++26 才要求常量求值，不能作判据 | 属于 MSVC STL/UCRT 外部库层，不属前端语法；保留跨层缺口 |
| P2590R2 显式生命周期管理 | No（官方表） | 本地 `#include <memory>` + `std::start_lifetime_as<S>(void*)` 通过，纳入 [cpp23Extra.js](../tests/clangd/cpp23Extra.js) 第 6 项；MSVC STL 已提供接口 | 不等于上游 Clang 完整特性状态，保留为库/工具链差异项；不纳入前端语法完成度 |
| P2071R2 命名通用字符转义、P2266R3 simpler implicit move、P2448R2 relaxed constexpr | Yes | 纳入 [cpp23Extra.js](../tests/clangd/cpp23Extra.js)：`p2071-named-ucn` 命名 UCN 标识符/字符串；`p2266-simpler-implicit-move` 仅移动类型 `M f(M&& x){return x;}` 与 `M g(){M x;return x;}`；`p2448-relaxed-constexpr` constexpr 函数内非 constexpr static 局部定义可通过 | 已支持并有回归探针；P2448 仅覆盖定义放宽，不等同常量求值语义 |
| P2589R1 `static operator[]`、P0847R7 deducing this、P2128R6 多维下标、P2280R4 unknown ref constexpr、P2718R0 range-for 生命周期、P2590R2 库接口、P2071R2 命名 UCN、P1169R4 `static operator()`、P2647R1 `static constexpr` 局部 | Clang 已支持 | 本地 [cpp23Extra.js](../tests/clangd/cpp23Extra.js) **9 项全部 PASS**（含 P2280R4 未知引用常量表达式、P2071R2 命名 UCN、P1169R4 静态调用运算符、P2647R1 常量求值静态局部、range-for 析构污染运行时检查、P2590R2 `start_lifetime_as` 语法检查） | P2280R4 当前仅补参考探针；P2590R2 仅证明 MSVC 库接口可用；其余矩阵项继续 |

官方状态来源：<https://clang.llvm.org/cxx_status.html#cxx23>（2026-12-17 读取）；P2582 上游 PR：<https://github.com/llvm/llvm-project/pull/98788>。

## 3. 本地探针文件

- `build/dev/native/p3/frontend-audit/p2582.cpp`：继承构造函数 CTAD，失败；
- `build/dev/native/p3/frontend-audit/p1467.cpp` / `p1467_single.cpp` / `p1467lib.cpp`：扩展浮点部分支持、标准名称缺失；
- `build/dev/native/p3/frontend-audit/p1949.cpp`：非 NFC 标识符，已报错；
- `build/dev/native/p3/frontend-audit/p2071_ok.cpp`：命名 UCN，通过；
- [tests/clangd/cpp23Extra.js](../tests/clangd/cpp23Extra.js)：P2589R1、P0847R7、P2128R6、P2280R4、P2718R0、P2590R2 库接口、P2071R2、P1169R4、P2647R1、P2266R3、P2448R2 最小探针（12 项通过）；
- [tests/clangd/p1467.js](../tests/clangd/p1467.js)：P1467R9 bf16/BF16 后缀、f16/F16 对照、整数后缀负例和值保持转换（4 项通过）；
- [tests/clangd/p1467Semantics.js](../tests/clangd/p1467Semantics.js)：P1467 隐式 narrowing/unordered 拒绝、widening、显式转换、常规算术、overload 对照、条件预定义宏、bf16 字面量打印、C++20 兼容、条件运算/列表窄化/用户转换选择/constexpr 算术/复合赋值/long double widening、条件运算无序负例、`_Complex _Float16` 算术（30 项通过）；
- [tests/clangd/p1467Stdfloat.js](../tests/clangd/p1467Stdfloat.js)：部分 `<stdfloat>` 的 `float16_t/bfloat16_t` 别名、`float32_t` 未定义负例与 C++20 门控（3 项通过）；
- [tests/clangd/p1949.js](../tests/clangd/p1949.js)：P1949R7 NFC/XID 标识符正反例（5 项通过）；
- [tests/clangd/p1467Codegen.js](../tests/clangd/p1467Codegen.js)：P1467 已有子集后端 lowering 冒烟（`_Complex _Float16` 加法、`_Float16`/`__bf16` 加法、`bf16` widening 到 double 生成目标文件，1 项通过）；
- `build/dev/native/p3/frontend-audit/p0533.cpp` 的 `constexpr std::sqrt` 探针失败。保留原观察，排除在 C++23 P0533R9 判定之外。
- `build/dev/native/p3/frontend-audit/p2590.cpp`：`std::start_lifetime_as`，通过（库层）。

## 4. 现有 Kwon 前端补丁的定位

当前补丁中的前端工作（`clang/lib/Parse`、`clang/lib/Sema`、`clang/lib/AST/ExprConstant.cpp`、`clang/lib/Headers/yvals_core.h` 等）是针对 MSVC 兼容和工程解析的定向修复，例如：嵌套类成员初始化器延迟解析、lambda 按值使用局部 constexpr、整数/字符串视图重载消歧、特定依赖成员语法恢复、MSVC 预定义宏/模块适配等。它们不等于 P2582R1、P1467R9 等 C++23 语言特性实现。

## 5. 工作包与验收条件

### WP1：P2582R1 继承构造函数 CTAD（前端，优先）

- 调研并评估回移上游 PR #98788 的 AST/Sema/TreeTransform/诊断/测试改动；
- 覆盖正例：单继承/多继承、模板继承、using 引入的显式/隐式 deduction guide、约束、默认实参、多候选消歧；
- 反例：歧义基类、不可推导模板参数、非继承普通构造、非模板类；
- 验收：`clang -std=c++23 -fsyntax-only` 正反例 + AST dump 检查 guide 返回类型与约束 + 现有 `syntax.py`/STL 回归。

### WP2：P1949R7 / UAX31 一致性核对（词法）

- 对照上游 Clang 测试补齐 NFC、标识符规范化、混合脚本/数字规则正反例；
- 已有非 NFC 拒绝诊断作为正例；若上游状态仍有缺口，再评估词法表更新。

### WP3：P1467R9 扩展浮点（类型系统/ABI/库，需独立设计）

- 0.10.59 复核：仅 `_Float16` 被解析接受；`_Float32`/`_Float64`/`_Float128` 报 unknown type name；标准名称、字面量后缀、ABI/重载/转换/库仍未实现。
- 先做目标支持矩阵：`_Float16` 已有，`_Float32/64/128`、标准名称、字面量后缀、ABI/重载/转换/库；
- 不以仅解析 token 冒充完整支持；若超出本地补丁范围，在报告中明确保留。

### WP4：库层 P0533R9 / P2590R2

- 归属 MSVC STL/运行库或 Clang 内建，不属于纯语法；单独验证与记录，不混入前端语法完成度。0.10.59 未修改该库层，保留缺口。

## 6. P2582R1 上游回移评估（本轮）

- 已下载上游 PR #98788 diff 到 `build/dev/native/p3/frontend-audit/p2582-upstream.diff`：14 个文件、约 1129 行新增；核心为 `SemaTemplateDeductionGuide.cpp`（576 行）、`SemaOverload.cpp`（77 行）、`DeclCXX.h`（47 行）及 ASTImporter/Serialization/诊断/测试。
- 该 PR 截至审计时仍是未合入的开放/停滞状态；直接 `git apply --check` 在 `DeclCXX.h`、`DeclCXX.cpp`、`ASTImporter.cpp`、`SemaTemplateDeductionGuide.cpp`、`SemaTemplateInstantiateDecl.cpp`、ASTReader/ASTWriter 等核心文件因版本 API 演进冲突，不能作为现成补丁直接回移。
- 已做最小本地试验（仅放开隐式继承构造遍历）：无法生成 guide，证明需要按提案完整实现 inherited-guide 映射、来源记录、序列化和约束处理；实验与临时 `--reject` 回移产物均已回退，工作树恢复原补丁状态。
- 后续实现拆分：AST 字段（SourceDeductionGuide/kind）→ inherited guide 生成与依赖基类 using 解析 → SemaOverload/诊断 → ASTImporter/Serialization → 上游风格正反例测试。
- 第二轮进一步核对：本地树**已经**有 alias template 用的 `SourceDeductionGuide` 字段及 ASTImporter/ASTReader/ASTWriter 传递（来自较新的 alias CTAD 重构），因此 PR 中对应旧基线的部分 AST/序列化冲突不需要整套重做；主要工作集中到 `SourceDeductionGuideKind` 增加 `InheritedConstructor`、`SemaTemplateDeductionGuide.cpp` 的 inherited-guide 生成/映射（需按本地 alias 重构后的函数签名手工适配）及 `SemaOverload` 诊断/约束。对本地 Sema 文件试套上游 diff：12 个 hunk 仅 3 个直接成功、8 个冲突，已回退，确认必须手工移植而非直接 apply。

## 6.1 已知边界（P2582 安全子集）

- 嵌套依赖基类 `using Outer<T>::template Base<T>::Base` 已在 0.10.26 支持：通过 `DependentTemplateName` 限定符解析成员类模板，并按基类模板深度重映射参数；`B b{42}` 推导为 `B<int>`。
- 基类显式 guides 的参数模板列表必须与基类模板参数数量一致且全为类型、非类型或模板模板参数；其他形式安全跳过。
- 显式参数包 guides（如 `template<class... Ts> A(Ts...) -> A<Ts...>`）已可继承并生成 `auto (Ts...) -> B<Ts...>`；若基类同时有接受单个参数的隐式构造 guide，重载决议选择与基类模板自身一致（例如选择 `B<>` 而非 `B<int>`），属标准重载排序而非继承缺陷。
- 参数包基类模板 `template<class... Ts> struct A { A(Ts...); }; template<class... Ts> struct B : A<Ts...> { using A<Ts...>::A; }; B b{1,2};` 已在 0.10.30 支持：解包 `PackExpansionType` 模板实参并按基类模板深度重映射，`B b{1,2}` 推导为 `B<int,int>`；固定类型参数+尾部包、模板模板参数+尾部包组合已在 0.10.34 验证通过。
- 已支持：非类型模板参数包继承构造（`PackExpansionExpr` 形式实参映射到派生参数包，0.10.36），以及模板模板参数包继承构造（`TTs<int>...` 构造参数包，`B b{X<int>{},Y<int>{}}` → `B<X,Y>`，0.10.36 追验）。
- 已支持：非类型模板参数的依赖型默认值代入及重排递归重写（`N=sizeof(T)`，0.10.37）。
- 已支持：模板模板参数的依赖型默认值代入及重排重写（`TT=X`、`TT<T>` 参数类型，0.10.38）。
- 已支持：显式 guides 的返回 specialization 参数重排（0.10.41）与类型变换（0.10.46，如 `A(T*)->A<T*>` 生成 `auto(T*)->B<T*>`，`B b{p}` → `B<int*>`）。

## 7. 当前状态

- 0.10.60：偏特化基类模式统一支持非类型模板参数包（`A<N, Ns...>` / `B<N, Ns...>`，AST `auto(IC<N>, IC<Ns>...)->B<N,Ns...>`，实例化 `B<3,4,5>`，空尾包 `B<3>`）；`tests/clangd/cpp23-frontend.js` 102 项探针通过；
- 0.10.59：继承显式 guides 保留基 guide 自身模板头约束（`template<Big T> A(T*) -> A<T>`，生成 guide 带 `requires Big<T>`；正例 `B<int>`、负例 `constraints not satisfied [T=char]`，修正此前错误成功）；`tests/clangd/cpp23-frontend.js` 102 项探针通过；
- 0.10.58：继承显式 guides 并入派生模板关联约束（`requires Small<T>`，正例 `B<char>`、负例 `candidate template ignored: constraints not satisfied [with T=long]`）；`tests/clangd/cpp23-frontend.js` 102 项探针通过；
- 0.10.57：继承显式 guides 也并入主模板基类关联约束（`requires Big<T>` 正反例）；constrained + 参数包偏特化组合（`A<T*, Ts...>`）正反例通过；`tests/clangd/cpp23-frontend.js` 102 项探针通过；
- 0.10.56：主模板基类关联约束传播到继承 guide（`requires Big<T>`，正反例通过）；返回非类型参数包 `A<Ns...>` AST/实例化验证；`tests/clangd/cpp23-frontend.js` 102 项探针通过；
- 0.10.55：偏特化基类模式统一支持模板模板参数及参数包（`A<TT, TTs...>`，AST `auto(TT<int>, TTs<int>...)->B<TT, TTs...>`，实例化 `B<X,Y>`）；`tests/clangd/cpp23-frontend.js` 102 项探针通过；
- 0.10.54：偏特化基类模式统一支持模板类型参数包（`A<T*, Ts...>` / `B<T, Ts...>`，AST `auto(T*, Ts...)->B<T, Ts...>`，实例化 `B<int>`；尾部包非空 `B<int,int,double>`）；`tests/clangd/cpp23-frontend.js` 102 项探针通过；
- 0.10.53：偏特化基类模式统一支持非类型模板参数及同构表达式 + 关联约束（`template<int N> requires (N>0) struct A<N>`，正例 `B b{42}` → `B<1>`、负例 `constraints not satisfied`）；`tests/clangd/cpp23-frontend.js` 102 项探针通过；
- 0.10.52：显式 guides 返回模板模板参数包 `TemplateExpansion` 重映射（AST `auto(double)->B<TTs...>` → `B<>`）；constrained-parameter 偏特化正反例通过；`tests/clangd/cpp23-frontend.js` 102 项探针通过；
- 0.10.51：偏特化基类关联约束重映射到派生 guide（`requires Big<T>`，`Big<int>` 正例通过、`Big<char>` 负例 `constraints not satisfied`）；`tests/clangd/cpp23-frontend.js` 102 项探针通过；
- 0.10.50：偏特化模式统一支持嵌套模板特化 `Wrap<T>` 与 cv 限定 `const T*`（`B b{42}` / `B b{p}` 推导为 `B<int>`）；`tests/clangd/cpp23-frontend.js` 102 项探针通过；
- 0.10.49：P2582R1 子集支持偏特化基类继承构造（解析偏特化并用简单类型模式统一，`template<class T> struct A { A(T); }; template<class T> struct A<T*> { A(T*); };` 派生 `B<T> : A<T*>` 时 `B b{p}` → `B<int>`，AST `auto (T *) -> B<T>`）；`tests/clangd/cpp23-frontend.js` 102 项探针通过；
- 0.10.46：显式基类 guides 的返回 specialization 支持类型变换（`template<class T> A(T*) -> A<T*>;` 派生 `B<T> : A<T>`，`B b{p}` → `B<int*>`，AST `auto(T*) -> B<T*>`）；`tests/clangd/cpp23-frontend.js` 102 项探针通过；
- 0.10.41 追加验证：显式返回重排 guide + 派生参数重排组合（`template<class U,class T> B<U,T> : A<T,U>`，`B b{1,2.0}` → `B<int,double>`，AST `auto(T,U)->B<T,U>` 实例化为 `auto(int,double)->B<int,double>`）通过；`tests/clangd/cpp23-frontend.js` 102 项探针通过；
- 0.10.41：实现继承显式 guides 的返回 specialization 重排映射（计算 guide 模板参数到派生模板参数映射，显式构造 `B<...>` 返回类型 `TemplateSpecializationType`）；`A(T,U)->A<U,T>` 派生 `B` 生成 `auto(T,U)->B<U,T>`，`B b{1,2.0}` 推导为 `B<double,int>`；`tests/clangd/cpp23-frontend.js` 102 项探针通过；
- 0.10.40：为继承的基类显式 guides 增加返回类型安全校验（返回类型须为基类模板 specialization 且参数为 guide 参数 identity 顺序或基类名序）；`A(T,U)->A<U,T>` 重排返回 specialization 当前安全跳过，不再错误生成 `auto(T,U)->B<T,U>`；`tests/clangd/cpp23-frontend.js` 102 项探针通过；
- 0.10.39 追加验证：显式 guides 的非类型依赖默认参数在重排派生 `B<M=0,T=void>` 下通过（`B<0,int>`）；模板模板依赖默认显式 guide 在 AST 中正确实例化为 `auto(int,X<int>)->B<0,int>`，调用时若与继承隐式构造 guide 竞争则按标准重载排序；`tests/clangd/cpp23-frontend.js` 102 项探针通过；
- 0.10.39：修复继承显式基类 guides 时参数类型与约束未接收非类型/模板模板默认表的问题（`BaseNonTypeDefaults`/`BaseTemplateTemplateDefaults` 传入显式 guide 的 `ExtractTypeForDeductionGuide` 调用）；`A(T,TT<T>)->A<T,TT>` 生成 `auto (T,X<T>)->B<T>`，`B b{1,X<int>{}}` 推导为 `B<int>`；非类型依赖默认显式 guide 同样通过；`tests/clangd/cpp23-frontend.js` 102 项探针通过；
- 0.10.38 追加验证：固定非类型参数 + 非类型参数包（`Derived<7,1,2>`）、固定模板模板参数 + 参数包（`B<X,Y,Z>`）通过；`tests/clangd/cpp23-frontend.js` 102 项探针通过；
- 0.10.38：P2582R1 子集支持模板模板参数的依赖型默认值代入与重排重写（`TT=X`、`TT<T>`，`B b{1,X<int>{}}` → `B<int>` / `B<0,int>`）；`tests/clangd/cpp23-frontend.js` 102 项探针通过；
- 0.10.37：P2582R1 子集支持非类型模板参数的依赖型默认值代入与重排递归重写（`N=sizeof(T)`，`B b{1,integral_constant<int,4>{}}` → `B<int>` 或 `B<0,int>`）；`tests/clangd/cpp23-frontend.js` 102 项探针通过；
- 0.10.36 追加验证：模板模板参数包继承构造（`template<template<class> class... TTs> A{A(TTs<int>...);}` + `B<TTs...> : A<TTs...>`，`B b{X<int>{},Y<int>{}}` → `B<X,Y>`）通过；`tests/clangd/cpp23-frontend.js` 102 项探针通过；
- 0.10.36：P2582R1 子集支持非类型模板参数包继承构造（`template<int... Ns> A{A(std::integral_constant<int,Ns>...);}` + `B<Ns...> : A<Ns...>`，`B b{integral_constant<int,1>{}, integral_constant<int,2>{}}` → `B<1,2>`）；`tests/clangd/cpp23-frontend.js` 102 项探针通过；
- 0.10.35：修复基类构造函数 trailing requires-clause 在重排映射下的非类型/模板模板参数重写（`ExtractTypeForDeductionGuide::TransformDecl` 将非类型与模板模板参数声明映射到派生参数，并在非构造模板基类约束路径使用）；`A<T,N>{ A(T) requires (N>0); }` 派生 `B<N=1,T=void> : A<T,N>` 时 `B b{42}` → `B<1,int>`，`N=0` 反例拒绝；`tests/clangd/cpp23-frontend.js` 102 项探针通过；
- 0.10.34 追加验证：基类构造模板 + 外层参数重排（`A{template<class V> A(T,U,V);}` + `B<U,T> : A<T,U>`，`B b{1,2.0,'c'}` → `B<double,int>`）通过；`tests/clangd/cpp23-frontend.js` 102 项探针通过；
- 0.10.34 追加验证：模板模板参数 + 尾部参数包（`B<X,int,double>`）通过；`tests/clangd/cpp23-frontend.js` 102 项探针通过；
- 0.10.34 追加验证：固定类型参数与尾部参数包混合（`A<T,Ts...>` → `B<int,double,char>`）通过；`tests/clangd/cpp23-frontend.js` 102 项探针通过；
- 0.10.34：P2582R1 子集支持重排映射下的依赖型基类默认模板参数递归重写（`A<T,U=T*>` + `B<N=0,T=void> : A<T>`，`B b{1,p}` → `B<0,int>`）；`tests/clangd/cpp23-frontend.js` 102 项探针通过；
- 0.10.33：P2582R1 子集在 identity 映射下支持依赖型基类默认模板参数（`U=T*`，`B b{1,p}` → `B<int>`）；`tests/clangd/cpp23-frontend.js` 102 项探针通过；
- 0.10.32 追加验证：显式 guides 的三路混合重排（`template<int N=0, template<class> class TT=X, class T=void> A(int)->A<TT,N,T>` → `B b{42}` 推导为 `B<0,X,void>`）通过；`tests/clangd/cpp23-frontend.js` 102 项探针通过；
- 0.10.32 追加验证：三路混合模板参数重排（模板模板 `TT`、非类型 `N`、类型 `T`：`A<TT,N,T>` → `B<N,TT,T>`，`B b{42}` → `B<0,X,int>`）通过；`tests/clangd/cpp23-frontend.js` 102 项探针通过；
- 0.10.32 追加验证：模板模板参数与类型参数重排（`A<TT,T>` → `B<T,TT=Y>`，`B b{42}` → `B<int,Y>`）已通过；`tests/clangd/cpp23-frontend.js` 102 项探针通过；
- 0.10.32：P2582R1 子集支持基类显式 guides 包含模板模板参数（`B b{42}` → `B<X,void>`）；`tests/clangd/cpp23-frontend.js` 102 项探针通过；
- 0.10.31：P2582R1 子集支持模板模板参数映射（`B<TT=X,T=void> : A<TT,T>`，`B b{42}` → `B<X,int>`）；`tests/clangd/cpp23-frontend.js` 102 项探针通过；
- 0.10.30：P2582R1 子集支持参数包基类模板继承构造（`template<class... Ts> A{A(Ts...);}` + `B<Ts...>`，`B b{1,2}` → `B<int,int>`）；`tests/clangd/cpp23-frontend.js` 102 项探针通过；
- 0.10.29：P2582R1 子集支持非类型模板参数重排映射（`A<T,N>` → `B<N,T>`，`B b{42}` → `B<0,int>`）；`tests/clangd/cpp23-frontend.js` 102 项探针通过；
- 0.10.28：P2582R1 子集支持基类显式 guides 模板参数列表包含 identity 非类型参数（`B b{42}` → `B<int,0>`）；`tests/clangd/cpp23-frontend.js` 102 项探针通过；
- 0.10.27：P2582R1 子集支持 identity 位置的非类型模板参数映射（`B<T,N=0> : A<T,N>`，`B b{42}` → `B<int,0>`）；`tests/clangd/cpp23-frontend.js` 102 项探针通过；
- 0.10.26：P2582R1 子集支持嵌套依赖基类模板继承构造（`Outer<T>::template Base<T>`），通过依赖模板名限定符解析并按基类模板深度重映射；`tests/clangd/cpp23-frontend.js` 102 项探针通过；
- 0.10.25：P2582R1 子集修复基类显式 guide 与等价构造函数生成重复 guide 的歧义；重排映射显式 guide 正例通过；`tests/clangd/cpp23-frontend.js` 102 项探针通过；
- 0.10.24：P2582R1 子集支持带 trailing requires-clause 的基类显式 guides，约束随模板参数重映射（`HasX<T>`→`HasX<U>`）；`tests/clangd/cpp23-frontend.js` 15 项探针通过；
- 0.10.23：P2582R1 子集支持继承基类显式 deduction guides（`A(int)` + `A(T)->A<T>` 时 `B b{42}` → `B<int>`，AST 生成 `auto (T)->B<T>`）；`tests/clangd/cpp23-frontend.js` 14 项探针通过；
- 0.10.22：P2582R1 子集支持基类额外非依赖默认模板参数代入，并验证依赖基类别名继承与重排映射下基类构造约束（`A(T) requires HasX<T>`）；`tests/clangd/cpp23-frontend.js` 13 项探针通过；
- 0.10.21：P2582R1 子集支持基类模板实参到派生模板参数的重排映射（`SD<T,U> : PB<U,T>` 时 `SD s{1,2.0}` → `SD<double,int>`，AST 显示 `auto (U,T) -> SD<T,U>`）；11 项探针通过；
- 0.10.20：P2582R1 子集支持派生类额外默认模板参数（`D<T,U=double>` 继承 `A<T>`，`D d{1}` → `D<int,double>`），并验证多直接基类继承构造与基类默认实参；`tests/clangd/cpp23-frontend.js` 11 项探针通过；
- 0.10.19：P2582R1 子集进一步支持派生类自有构造函数与继承构造函数并存（自有 `B(int)` + 继承 `A(T)` 时 `B b{42}` 推导为 `B<int>`）；`tests/clangd/cpp23-frontend.js` 9 项探针通过；
- 0.10.18：P2582R1 安全子集已落地，并补充基类额外默认模板参数的安全保护（不再生成引用未映射参数的畸形 guide）；正反例见 `tests/clangd/cpp23-frontend.js`；
- 已确认：完整 C++23 前端支持尚未达成；P2582R1、P1467R9 是明确缺口，P0533R9 属库层；
- 本次未保留任何未验证的 Sema 改动；补丁/lock/正式扩展仍对应已验证的 0.10.16（108/133 账本，官方 0 failed）；
- 下一步从 WP1 P2582R1 开始，按上游方案评估可回移范围，并以正反例与回归闭环推进。