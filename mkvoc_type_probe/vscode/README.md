# Kwon C++ AST / IFC

本机 Windows x64 扩展，内含 clangd 和资源头。打开受信任的本地 C++ 文件，可用 F12、鼠标悬停和 Ctrl+Space 查询源码符号。输入点号请求成员候选。模块接口扩展名包括 .ixx 和 .cppm。

## 源码版导航

在调用处按 F12 优先打开定义。没有定义时可打开声明。需要查看接口原型或前向声明时使用“转到声明”。“转到实现”只返回可定位的实现，找不到实现时返回空。命名空间可以在多处打开，clangd 会选择其中一处声明。`using` 引入点和实际类型可能同时显示。

源码版使用 clangd 原生 C++ 模块解析。首次打开工程时，前台查询和后台索引会按需构建并复用工程自己的 PCM。导入模块时只使用 Clang 允许访问的声明，模块内部定义的宏不会通过命名模块导入。保存接口后，关联的翻译单元自动更新。

## 0.10.88 接口内联函数定义跳转修复

clangd 正确命中接口内联函数（如 `annotation_layout.ixx:222 auto layout() { ... }`）时，不再被模块实现文本 fallback 用同名成员 `AnnotationWindow::layout` 覆盖。新增 `interfaceHitHasBody` 保护；moduleImplementation/importNavigation/editor 回归通过。

## 0.10.87 `import` 模块名跳转修复

clangd 对 `import voc.audio.wav;` 的段返回非空错误定义（namespace/局部变量）；provider 现在对 import/module 指令优先使用工程模块图，完整模块名解析到接口 `export module` 声明位置，不再被 clangd 启发式结果误导。独立回归 `tests/clangd/importNavigation.js` 通过（多模块各分段、keyword/未知模块/普通代码守卫、重复目标）；`moduleImplementation.js`/`editor.js` 通过。

## 0.10.86 Workbench 类定义跳转修复

修复模块实现 fallback 把析构函数 `Workbench::~Workbench()` 当作类定义：接口命中 class/struct/enum/concept/using/typedef/namespace 声明时保留 clangd 定义；文本扫描排除 `~Name(` 析构；`clangd.js` 记录 publishDiagnostics 供语义测试读取。moduleImplementation/editor 回归通过。

## 0.10.84 撤回 MSVC STL 兼容层，保留核心 Clang 实现

P1467 扩展浮点为 C++23 可选特性；按用户决定不交付 MSVC STL overlay（xtr1common/limits 均不随包），保留 Clang 真内建类型、complex 前端/Codegen 等核心实现。`native/lib/clang/23/include` 不含 xtr1common/limits/type_traits。

## 0.10.83 受控 MSVC STL traits 兼容（xtr1common）

在资源头分叉 `xtr1common`：保留原版浮点判定表达式，按 C++23 宏追加 `_Float16/__bf16/_Float32/_Float64/_Float128`，使 `std::is_floating_point_v/is_arithmetic_v` 识别真扩展类型；加 `#line` 将定义位置映射回原版 MSVC 路径。官方 STL 回归0 failed/3134、357前端+68PCH、账本108/25通过；`type_traits` 未分叉；limits/cmath/complex/format等仍未补。

## 0.10.80 `_Float32/_Float64/_Float128` 真内建类型

新增独立 `_Float32`/`_Float64` 内建类型与 `_Float128` 标准拼写；支持 f32/F64/F128 后缀、P1467 宏与 `<stdfloat>` 三个别名、P1467 narrowing/widening/rank、PCH 序列化、类型名/字面量打印、Itanium/Microsoft mangling、LLVM float/double/fp128 Codegen。验证：357前端+68PCH、官方STL 0 failed/3134、账本108/25、P1467语义/Codegen/Stdfloat探针 PASS。

## 0.10.79 `_Complex __bf16` 前端/Codegen 支持

干净重建的 Clang/clangd 在 complex 合法元素类型中允许 `__bf16`：`_Complex __bf16` 声明、构造、加法/乘法、`sizeof==4` 语法与 codegen 探针通过；LLVM IR 以 `{ bfloat, bfloat }` 表示并按 bf16→float 运算再截断。标准库 `std::complex<__bf16>` 特化/ABI/varargs 等仍需单独验证。

## 0.10.78 clangd 前台 worker 并发提升到 6

在0.10.77冷请求取消合并基础上，clangd 启动参数改为 `-j=6`（原2），减少旧冷解析/长前置模块构建占住全部worker导致新标签排队。内存阈值需按真实会话观察。

## 0.10.77 VS Code 冷 Outline/Token 500ms 延迟合并

Outline/Token缓存未命中时，请求先等待500ms；期间VSCode取消（快速切走的标签）则不发LSP、不启动冷AST。停留的请求延迟后正常发送；hover/definition和已缓存结果不增加延迟。

## 0.10.76 VS Code 重开后的 hover/definition 位置结果缓存

干净文档关闭后再打开（`reopened` 快照），之前成功的 hover/definition/declaration/implementation/type/references/usages 结果可按位置从内存结果缓存直接返回，不再发 LSP；普通活动文档、编辑后的 revision 或取消请求不走该缓存。Outline/Token 仍使用独立的全干净文档内存+跨重启磁盘缓存。

## 0.10.75 语义 Token 跨重启持久缓存

Outline 与语义 Token 的成功结果按内容/版本/project fingerprint 写入 `.kwon/client-outline` 与 `.kwon/client-tokens`；冷启动同内容文件可直接命中、无 LSP 请求；编辑/配置变化自动失效。

## 0.10.74 clangd 保留最近 6 个已解析 AST

clangd `MaxRetainedASTs=6`，多标签切换/重复请求时更不容易逐出近期 AST。

## 0.10.73 VS Code 冷启动 Outline 持久缓存

干净文件的成功 Outline 结果按文件内容/版本/项目 fingerprint 写入 `.kwon/client-outline/*.json`；VSCode 或扩展重启后首次打开同内容文件可直接返回缓存 Outline，无需先等 clangd AST；编辑或项目配置变化使 key 改变自动失效。语义着色仍走实时请求（内存结果缓存保留）。

## 0.10.72 VS Code 标签切换即时响应：缓存覆盖所有干净文档

Outline/语义 Token 结果缓存不再限于关闭后重开：同一 clangd 会话内所有未修改文档，只要版本和 revision 未变，再次请求直接返回扩展缓存，不再发 LSP 请求或等待 AST；任意编辑使缓存失效，dirty 文档不读写。`editor.js` 已验证缓存命中、dirty 编辑绕过以及共享取消/超时真实 LSP 路径。

## 0.10.71 VS Code 重开即时响应：Outline/着色结果缓存

干净文档关闭后保留快照；重开同版本同内容时，若 Outline 或语义着色之前已成功获取且期间无编辑（revision 一致），直接返回扩展缓存的符号/Token 结果，不再发 LSP 请求或等待 AST；最多缓存64项，任意编辑/版本变化失效，dirty 文档不参与。首次打开仍受 AST 解析冷启动限制。`editor.js` 已加入缓存命中不发 LSP 请求的回归断言。

## 0.10.70 VS Code Outline/重开延迟第一阶段：保留关闭文档快照

干净关闭的编辑器文档不再立即向 clangd 发送 didClose，而保留最多6个最近快照，重开相同版本/内容时复用已保留 AST；文件改动/版本变化或 dirty 文档仍按原路径关闭重开。注意 clangd 二进制当前仍为 `idle AST limit=1`（C++ 提升到6需要低峰重建），第一阶段只能保证最近1个 AST 常驻，其余保留快照在 AST 被逐出时仍会重建。`tests/clangd/editor.js` 通过。

## 0.10.69 VS Code 前台响应：后台索引 background 优先级

启动参数增加 `--background-index-priority=background`，降低首次模块预热期间后台索引对前台 Outline/着色/悬停/跳转的 CPU 抢占；resource-dir 稳定路径不变，升级不引入新缓存键。`tests/clangd/editor.js` 已断言该参数。

## 0.10.68 VS Code 前端缓存复用：稳定工程 resource-dir

修复扩展升级导致模块缓存键失效：0.10.68 将随包资源目录同步到工程 `.kwon/toolchain/clang/23`（按内容 SHA-256 标记，内容不变不复制），并给 clangd 传 `--resource-dir=<该稳定路径>`，模块编译命令哈希不再含 VS Code 版本目录；后续升级可复用 `.kwon/modules` PCM。0.10.67 切到稳定路径的首次重载仍需一次缓存键迁移构建，之后重载/升级才复用；`p1467Semantics.js` 32 项、`cpp23Extra.js` 9 项通过；实测 `editor.js` 的 clangd argv 与资源复制、Outline/取消/6 首读回归通过。

## 0.10.67 VS Code 前端加载/Outline 修复：Windows 模块锁残留

修复 Windows 上被终止 clangd 留下的模块缓存锁永不回收，导致所有 `documentSymbol`/语义着色/hover/跳转排队等待的问题。新 clangd 用 `OpenProcess`/`GetExitCodeProcess` 判定锁 owner 已退出并回收，同时兼容旧版写出的 `localhost <pid>` 锁；重编后实际 mkvoc 工程导航 4.793s 通过，Outline/编辑器回归通过，官方 STL 0 failed。

## 0.10.66 C++23 前端：部分 `<stdfloat>` 标准名称

Clang 资源头新增 `<stdfloat>`（C++23 门控），在系统库头之后按实际能力补充 `std::float16_t=_Float16`、`std::bfloat16_t=__bf16`；MSVC STL 14.52 的 `<stdfloat>` 仅空命名空间。尚未实现的 `float32_t/float64_t/float128_t` 不定义，也不允许别名到标准 float/double。`tests/clangd/p1467Stdfloat.js` 3 项 PASS。

## 0.10.65 C++23 前端：P1467 转换规则限定 C++23

P1467 隐式 narrowing/unordered 转换限制仅在 C++23 生效；C++17/20 保留原有宽松行为（如 `_Float16 x=1.0f;`、`1.0f16+1.0bf16` 在 C++20 下仍允许），C++23 的拒绝规则不变。`tests/clangd/p1467Semantics.js` 增加 C++20 兼容探针，当前 20 项 PASS。

## 0.10.64 C++23 前端：P1467 宏与 bf16 字面量打印

C++23 且目标支持时预定义 `__STDCPP_FLOAT16_T__=1`、`__STDCPP_BFLOAT16_T__=1`；未实现的 `_Float32/_Float64/_Float128` 不定义对应宏。补齐 `BuiltinType::BFloat16` 的字面量打印后缀 `BF16`，`-ast-print` 输出 `constexpr __bf16 a = 3.BF16;`。`tests/clangd/p1467Semantics.js` 19 项 PASS；P1467 后缀 4、前端 357 项及官方 STL 0 failed 通过。

## 0.10.63 C++23 前端：P1467 扩展浮点转换规则

对已有 `_Float16`/`__bf16` 补齐 P1467 转换规则：标准→扩展隐式 narrowing 与 `_Float16`↔`__bf16` 无序隐式转换/运算/比较均拒绝；扩展→标准 widening、与整数/标准浮点的常规算术结果类型正确；`static_cast` 允许扩展浮点与标准浮点任一方向显式转换（含 f16↔bf16）。同时修正 Clang `avx512fp16intrin.h` 的 `_mm*_setzero_ph` 使用 `0.0f16`，避免 MSVC C++23 模式包含 STL 时被新规则拒绝。新增 `tests/clangd/p1467Semantics.js` 17 项 PASS；前端 357、P1467 后缀 4、额外 C++23 4、PCH/导入 68 项与官方 STL 0 failed 通过。`_Float32/_Float64/_Float128`、f32/f64/f128、完整 rank/subrank/overload、标准名称/ABI/库仍未完成。

## 0.10.62 C++23 前端：P1467R9 bf16 字面量后缀

参考 GCC 的 P1467R9 实现范围，先补齐现有 `__bf16` 类型的字面量后缀：`constexpr __bf16 a = 1.0bf16; constexpr __bf16 b = 2.0BF16;` 可求值且 AST 类型为 `__bf16`；整数 `1bf16` 被拒绝，`double x = 1.0bf16;` 值保持转换可用；`_Float16` 的 f16/F16 继续通过。新增 `tests/clangd/p1467.js` 4 项 PASS，前端 357 项、PCH/导入 68 项、官方 STL 0 failed；`_Float32/_Float64/_Float128`、f32/f64/f128、标准名称与完整 ABI/库仍为缺口。

## 0.10.61 C++23 前端：继承 CTAD 第四批重写与 STL 崩溃修复

继承构造函数推导指引完成第四批重构：按标准替换基类和构造模板实参，支持依赖返回类型、后声明指引、多层继承、约束与参数包；显式/隐式指南的重载排序区分继承来源，`SemaInit` 与 `ASTImporter` 补齐 typedef 结果与模板参数种类处理。前端检查 **357 项全部 PASS**，PCH/AST 合并/命名模块导入检查 **68 项 PASS**。接手复核发现最终 dev 二进制对 `std::tuple` 前向声明主模板刷新指南时使用空 `DefinitionData` 崩溃；修复为先检查 `getDefinition()`，无定义主模板跳过继承刷新。官方 STL 定向回归 `complete=true`、0 failed，133 账本 `108 passed / 25 failed`，实际工程导航与编辑器回归通过。

## 0.10.60 C++23 前端：非类型参数包偏特化基类

偏特化基类模式统一支持非类型模板参数包：`template<int N, int... Ns> struct A<N, Ns...> { A(IC<N>, IC<Ns>...); };` 派生 `B<N, Ns...> : A<N, Ns...>` 生成 `auto (IC<N>, IC<Ns>...) -> B<N, Ns...>`；`B b{IC<3>{}, IC<4>{}, IC<5>{}}` 推导为 `B<3,4,5>`，空尾包 `B b{IC<3>{}}` 推导为 `B<3>`。

## 0.10.59 C++23 前端：继承显式 guides 的模板头约束

基类显式 guide 自身模板头关联约束（`template<Big T> A(T*) -> A<T>` 的 constrained parameter 或模板头 requires-clause）现经 guide→derived 参数映射并并入继承 guide：`B b{p}`（`int*`）→ `B<int>`；`char* q; B b{q}` 因 `Big<char>` 不满足被 `candidate template ignored: constraints not satisfied [with T = char]` 拒绝，不再错误推导并构造 `B<char>`。

## 0.10.58 C++23 前端：继承显式 guides 的派生模板约束

派生类模板自身的关联约束（requires-clause / constrained-parameter）现在同样并入从基类继承的显式 guides：`template<class T=char> requires Small<T> struct B : A<T>` 的继承 guide 带 `requires Small<T>`；正例 `B b(1.0)` → `B<char>`，负例默认 `T=long` 在 guide 推导阶段被 `constraints not satisfied [with T = long]` 排除。

## 0.10.57 C++23 前端：继承显式 guides 的主模板基类约束与约束+包组合

主模板基类的关联约束现同样并入继承的**显式** guides：`template<class T> requires Big<T> struct A { A(int); }; template<class T = int> A(double) -> A<T>;` 派生 `B<T> : A<T>` 时，生成的继承 guide 带 `requires Big<T>`；正例 `B b(1.0)` → `B<int>`，默认 `T=char` 负例因 `constraints not satisfied` 被排除。另验证 constrained partial specialization 与类型参数包组合：`requires Big<T> struct A<T*, Ts...>` 正例 `B<int>`、负例 `T=char, Ts=<>` 约束拒绝。

## 0.10.56 C++23 前端：主模板基类约束传播与非类型参数包返回

主模板（非偏特化）基类的关联约束现在同样经 `ExtractTypeForDeductionGuide` 重映射并合并到继承构造 guide：`template<class T> requires Big<T> struct A { A(T); };` 派生 `B<T> : A<T>` 的 guide 带 `requires Big<T>`，`int` 正例推导 `B<int>`，`char` 负例在重载/推导阶段即因 `constraints not satisfied` 被排除。同时用 AST 断言验证非类型参数包返回：`template<int... Ns> A(double) -> A<Ns...>;` 生成 `auto (double) -> B<Ns...>` 并实例化 `auto (double) -> B<>`。

## 0.10.55 C++23 前端：模板模板参数包偏特化基类

偏特化基类模式统一继续支持模板模板参数及参数包：`template<class> struct X; template<class> struct Y; template<template<class> class... TTs> struct A { A(); }; template<template<class> class TT, template<class> class... TTs> struct A<TT, TTs...> { A(TT<int>, TTs<int>...); };` 派生 `B<TT=X, TTs...> : A<TT, TTs...>` 生成 `auto (TT<int>, TTs<int>...) -> B<TT, TTs...>`；`B b{X<int>{}, Y<int>{}}` 推导为 `B<X,Y>`。

## 0.10.54 C++23 前端：模板参数包偏特化基类

偏特化基类模式统一支持模板类型参数包及其展开实参：`template<class... Ts> struct A { A(Ts...); }; template<class T, class... Ts> struct A<T*, Ts...> { A(T*, Ts...); };` 派生 `B<T, Ts...> : A<T*, Ts...>` 生成 `auto (T *, Ts...) -> B<T, Ts...>`；`int* p; B b{p}` → `B<int>`，`B b{p, 2, 3.0}` → `B<int,int,double>`。

## 0.10.53 C++23 前端：非类型偏特化模式与约束

偏特化基类模式统一支持非类型模板参数模式（直接参数及同构表达式）及其关联约束：`template<int N> requires (N > 0) struct A<N> { A(int); };` 派生 `B<N=1> : A<N>` 时生成带 `requires (N > 0)` 的 guide，`B b{42}` 推导为 `B<1>`；`N=-1` 默认时安全拒绝并报告 `constraints not satisfied`。

## 0.10.52 C++23 前端：返回模板模板参数包变换

显式 guides 的返回 specialization 支持 `TemplateExpansion` 重映射：`template<template<class> class... TTs> A(double) -> A<TTs...>;` 派生 `B<TTs...> : A<TTs...>` 生成 `auto (double) -> B<TTs...>` 并实例化为 `auto (double) -> B<>`；`B b(1.0)` 推导为 `B<>`。同时新增 AST 断言测试 `runAst`，并验证 constrained-parameter 偏特化 `template<Big T> struct A<T*>` 的正反例。

## 0.10.51 C++23 前端：偏特化基类约束重映射

P2582R1 偏特化基类继承构造支持约束：偏特化 `template<class T> requires Big<T> struct A<T*>` 的关联约束（requires-clause / constrained-parameters）经参数映射变换后并入生成 guide 的 trailing requires。`Big<int>` 时 `B b{p}` 推导为 `B<int>`；`Big<char>` 不满足时安全拒绝（`constraints not satisfied`），不再生成无约束的错误 guide。

## 0.10.50 C++23 前端：扩展偏特化模式匹配

P2582R1 偏特化基类继承构造继续扩展：模式统一支持嵌套模板特化与 cv 限定符。新增正例 `A<Wrap<T>>` 派生 `B<T> : A<Wrap<T>>`（`B b{42}` → `B<int>`）和 `A<const T*>` 派生 `B<T> : A<const T*>`（`B b{p}` → `B<int>`）；不匹配的限定符/模板模式安全跳过。

## 0.10.49 C++23 前端：偏特化基类继承构造

P2582R1 安全子集扩展：支持偏特化基类的继承构造函数，如 `template<class T> struct A { A(T); }; template<class T> struct A<T*> { A(T*); };` 派生 `B<T> : A<T*>` 使用 `using A<T*>::A`，解析偏特化 `A<T*>`、匹配其模式并映射偏特化模板参数到派生模板参数，生成 `auto (T *) -> B<T>`；`B b{p}`（`int* p`）推导为 `B<int>`。仅支持指针/引用/具体类型等简单类型模式的偏特化；更复杂模式安全跳过。

## 0.10.48 插件：调用处引用/调用点补全

实测在 `main.cpp:48` 等调用处触发 References/Usages 时 clangd 只返回该调用点自身，未带出 `.ixx` 声明和实现处引用。现在调用处引用结果只有 0/1 条时，会解析其定义位置并从定义处重查同一操作，与原始结果合并去重：

- 调用处 References → 包含接口声明/实现与全部调用处（如 `entry.ixx:5`、`main.cpp:48`）；
- 调用处 Usages → 返回调用处集合（排除声明）；
- 定义处引用查询本身已完整时不多查；定义文件按 clangd 现有文档版本或只读 `didOpen` 加入会话，保持原文档快照不变。

## 0.10.47 插件：模块实现跳转与 Ctrl+Click 定义优化

对实际 `mkvoc/code` 工程逐项测试 Go to Definition / Go to Implementation / 调用处 References / Ctrl+Click 后修复：

- clangd 对模块消费者只能看到 `.ixx` 接口声明，`textDocument/implementation` 为空；现对 `definition` 命中仅落在模块接口 `.ixx/.cppm` 时，以及 `implementation` 为空或仅命中接口时，按当前光标符号名在 CMake targets 中拥有该接口的源文件内查找真实定义（仅限 `.c/.cc/.cpp/.cxx`）；
- `voc_cli_main`、`run_realtime_check`、`run_desktop` 的调用处与接口声明现在：转到定义/Ctrl+Click/F12 直接到 `app/cli/entry.cpp:100`、`app/gui/testing/startup_hooks.cpp:14`、`app/gui/application.cpp:24`；转到实现同样命中对应 `.cpp`；转到声明仍到各自 `.ixx`；
- 调用处和实现处的 References/Usages 仍由 clangd 正常返回（如 `voc_cli_main` → `main.cpp:48`），接口内联定义无 `.cpp` 实现时保持原结果；
- 源文件文本按文件 mtime 缓存，扫描仅限拥有该接口的 target，避免每次查询遍历全工程；新增 `tests/clangd/moduleImplementation.js` 并保持 `editor.js` 通过。

## 0.10.46 C++23 前端：显式 guides 返回类型变换

显式基类 deduction guides 的返回 specialization 现在支持类型变换，例如 `template<class T> A(T*) -> A<T*>;` 派生 `B<T> : A<T>` 生成 `auto (T *) -> B<T *>`，`B b{&value}` 推导为 `B<int *>`；不再只支持 identity/重排返回参数。

## 0.10.45 插件：仅使用工程自己的 `.kwon` 缓存

插件不读取、不迁移、不沿用任何旧缓存（`<构建目录>/.cache/clangd` 或用户全局 clangd 缓存）。每个工程只使用自己根目录下的 `.kwon` 缓存；需要重建时在 `.kwon` 中重新生成。旧缓存不会自动删除或搬入，需手工清理。

## 0.10.42 插件：工程本地 `.kwon` 缓存

插件与 clangd 的缓存统一放到所属工程根目录的 `.kwon` 下，并按工作区文件夹隔离：

- 后台符号索引/分片：`<项目根>/.kwon/index`（不同目标/配置的散列子目录位于其下）；
- 原生 C++23 模块 PCM 缓存与锁：`<项目根>/.kwon/modules`；
- clangd PCH 临时缓存：`<项目根>/.kwon/pch/kwon-pch-*`，子进程退出后清理；
- 文件监视与候选源码扫描忽略 `.kwon`，不会因缓存写入触发重新配置或索引递归；
- 多根工作区各用各自工程目录的 `.kwon`；不再把工程缓存写到构建目录的 `.cache/clangd` 或用户全局缓存（仅在无显式工程时保留 clangd 原生回退）。

## 0.10.41 C++23 前端：显式 guides 返回 specialization 重排

P2582R1 安全子集继续扩展：继承基类显式 deduction guides 时正确重写返回 specialization 的模板参数重排/映射。如 `template<class T,class U> A(T,U) -> A<U,T>;` 派生 `B<T,U> : A<T,U>` 生成 `auto (T,U)->B<U,T>`，`B b{1,2.0}` 推导为 `B<double,int>`；返回类型无法由派生参数表示时仍安全跳过。

## 0.10.40 C++23 前端：显式 guides 返回类型安全校验

P2582R1 安全子集加固：继承基类显式 deduction guides 时校验其返回类型是否为基类模板且按基类参数顺序命名；对返回类型重排/变换（如 `A(T,U) -> A<U,T>`）且当前子集无法正确复现的显式 guide 安全跳过，不再生成返回类型错误的派生 guide。

## 0.10.39 C++23 前端：显式 guides 的依赖默认参数

P2582R1 安全子集修复：继承基类显式 deduction guides 时，参数类型与约束中的依赖默认模板参数也会代入并随重排重写。如显式 guide `A(T,TT<T>)->A<T,TT>` 中 `TT=X` 默认参数生成的派生 guide `auto (T,X<T>)->B<T>` 正确可用；非类型依赖默认 `N=sizeof(T)` 的显式 guide 参数同样正确。

## 0.10.38 C++23 前端：模板模板依赖默认参数

P2582R1 安全子集继续扩展：支持基类模板模板参数的依赖型默认值代入，并在参数重排下重写。如 `template<class T,template<class> class TT=X> struct A { A(T,TT<T>); };` 派生 `B<T>` 生成 `auto (T,X<T>)->B<T>`，`B b{1,X<int>{}}` 推导为 `B<int>`；重排派生 `B<M=0,T=void>` 推导为 `B<0,int>`。

## 0.10.37 C++23 前端：非类型依赖默认模板参数

P2582R1 安全子集继续扩展：支持基类非类型模板参数的依赖型默认值代入，并在参数重排下递归重写。如 `template<class T,int N=sizeof(T)> struct A { A(T,std::integral_constant<int,N>); };` 派生 `B<T>` 生成 `auto (T,std::integral_constant<int,sizeof(T)>) -> B<T>`，`B b{1,std::integral_constant<int,4>{}}` 推导为 `B<int>`；重排派生 `B<M=0,T=void>` 推导为 `B<0,int>`。

## 0.10.36 C++23 前端：非类型模板参数包继承构造

P2582R1 安全子集继续扩展：支持非类型模板参数包的继承构造，如 `template<int... Ns> struct A { A(std::integral_constant<int,Ns>...); };` 与 `B<Ns...> : A<Ns...>`，`B b{std::integral_constant<int,1>{}, std::integral_constant<int,2>{}}` 推导为 `B<1,2>`。

## 0.10.35 C++23 前端：重排后的构造约束与构造模板

P2582R1 安全子集修复：基类构造函数 trailing requires-clause 中的非类型/模板模板模板参数会随重排映射到派生类参数（如 `A<T,N>{ A(T) requires (N > 0); }` 派生 `B<N=1,T=void> : A<T,N>` 时 `B b{42}` 推导为 `B<1,int>`；`N=0` 时约束正确拒绝）。同时验证基类构造模板在外层参数重排下的继承。

## 0.10.34 C++23 前端：重排映射下的依赖型默认参数

P2582R1 安全子集继续扩展：依赖型基类默认模板参数会递归重映射到派生模板参数，不再要求 identity 位置。如 `A<T,U=T*>` 派生 `B<N=0,T=void> : A<T>` 时，`B b{1,p}` 生成 `auto (T,T*)->B<N,T>` 并推导为 `B<0,int>`。

## 0.10.33 C++23 前端：依赖型基类默认模板参数

P2582R1 安全子集继续扩展：identity 映射下支持基类依赖型默认模板参数（如 `template<class T,class U=T*> struct A{A(T,U);};` 与 `B<T> : A<T>`），生成 `auto (T, T*)->B<T>`，`B b{1,p}` 推导为 `B<int>`。

## 0.10.32 C++23 前端：显式 guides 的模板模板参数

P2582R1 安全子集继续扩展：基类显式 deduction guides 的模板参数列表可包含模板模板参数（`TemplateTemplateParmDecl`），如 `template<template<class> class TT=X, class T=void> A(int) -> A<TT,T>;` 的派生类 `B b{42}` 推导为 `B<X,void>`。

## 0.10.31 C++23 前端：模板模板参数映射

P2582R1 安全子集继续扩展：支持基类模板的模板模板参数映射（如 `template<template<class> class TT, class T> A{A(T);}` 与 `B<TT=X,T=void> : A<TT,T>`），`B b{42}` 推导为 `B<X,int>`。

## 0.10.30 C++23 前端：参数包基类继承构造

P2582R1 安全子集继续扩展：支持参数包基类模板的继承构造（如 `template<class... Ts> struct A { A(Ts...); };` 与 `template<class... Ts> struct B : A<Ts...> { using A<Ts...>::A; };`），通过解包 `PackExpansionType` 模板实参并按基类模板深度重映射，`B b{1,2}` 推导为 `B<int,int>`。

## 0.10.29 C++23 前端：非类型模板参数重排

P2582R1 安全子集继续扩展：基类模板的非类型模板参数支持重排映射（如 `A<T,N>` 派生 `B<N,T>`，`using A<T,N>::A`），通过引用表达式匹配派生非类型参数；`B b{42}` 推导为 `B<0,int>`。

## 0.10.28 C++23 前端：带非类型参数的显式 guides

P2582R1 安全子集继续扩展：基类显式 deduction guides 的模板参数列表可包含非类型模板参数（identity 位置），如 `template<class T,int N> A(int); template<class T,int N=0> A(T)->A<T,N>;` 的派生类 `B<T,N=0>` 中 `B b{42}` 推导为 `B<int,0>`。

## 0.10.27 C++23 前端：非类型模板参数继承构造

P2582R1 安全子集继续扩展：基类模板的非类型模板参数在 identity 位置可参与继承构造推导（如 `template<class T,int N> A{A(T);}; B<T,N=0> : A<T,N>` 时 `B b{42}` 推导为 `B<int,0>`）。

## 0.10.26 C++23 前端：嵌套依赖基类继承构造

P2582R1 安全子集继续扩展：支持嵌套依赖基类模板的继承构造（如 `Outer<T>::template Base<T>` 的 `using ...::Base`），通过解析依赖模板名限定符找到成员类模板并按基类模板深度重映射参数；`B b{42}` 推导为 `B<int>`。

## 0.10.25 C++23 前端：显式 guide 去重

P2582R1 安全子集修复：当基类显式 deduction guide 与某个基类构造函数的参数类型完全相同时，不再同时生成继承隐式 guide 与继承显式 guide，避免派生类 CTAD 出现重复候选歧义；新增重排显式 guide 正例验证。

## 0.10.24 C++23 前端：带约束的基类显式 guides

P2582R1 安全子集继续扩展：基类显式 deduction guides 的 trailing requires-clause 会随模板参数重映射转换到派生类 guide；例如 `template<class T> A(T)->A<T> requires HasX<T>` 在 `B<U,T=void> : A<U>` 中生成带 `HasX<U>` 约束的 guide，`B b{X{}}` 推导为 `B<X,void>`。

## 0.10.23 C++23 前端：继承基类显式 deduction guides

P2582R1 安全子集继续扩展：基类声明的显式 deduction guides 也会继承到派生类，按基类模板实参映射重写参数类型并返回派生类（如 `A(int)` + `template<class T> A(T)->A<T>` 时 `B b{42}` 推导为 `B<int>`）；新增 AST 与正例探针通过。

## 0.10.22 C++23 前端：基类默认模板参数代入

P2582R1 安全子集继续扩展：基类模板的额外非依赖默认参数会代入继承构造参数类型（如 `PB<T,U=double>` 的 `using PB<T>::PB` 生成 `auto (T,double)->PD<T>`，`PD p{1,2.0}` 推导为 `PD<int>`）；同时覆盖依赖基类别名 `using Base=A<T>; using Base::Base;` 正例。

## 0.10.21 C++23 前端：继承构造的参数重排映射

P2582R1 安全子集继续扩展：支持基类模板实参与派生模板参数的重排映射（如 `SD<T,U> : PB<U,T>` 继承 `PB<U,T>::PB` 时，`SD s{1,2.0}` 推导为 `SD<double,int>`）；不再局限于同序 identity 映射，新增 AST 与正反例探针通过。

## 0.10.20 C++23 前端：默认模板参数与多继承构造

P2582R1 安全子集扩展：派生类额外的默认模板参数不再阻止 inherited guide 生成（如 `D<T,U=double> : A<T>` 的 `D d{1}` 推导为 `D<int,double>`）；并覆盖多直接基类继承构造与基类构造默认实参的正例。

## 0.10.19 C++23 前端：自有构造与继承构造并存

P2582R1 安全子集继续修正：派生类同时声明自己的构造函数并通过 `using Base<...>::Base` 继承基类构造时，不再跳过 inherited guide 生成；自有构造与继承构造的 guide 并存并参与重载推导。新增正反例探针通过。

## 0.10.18 C++23 前端：继承构造函数 CTAD 安全加固

在 0.10.17 的 P2582R1 安全子集上补充基类默认模板参数保护：基类模板参数多于 `using Base<...>::Base` 显式实参时不再生成引用悬空模板参数的畸形 guide，而是安全保持未支持诊断；新增正反例探针全部通过。

## 0.10.17 C++23 前端：继承构造函数 CTAD 子集

包内 Clang 前端开始补齐 C++23 语言特性：对通过 `using Base<...>::Base;` 继承直接基类构造函数、且基类模板实参与派生模板参数同序的类模板，支持从继承构造函数推导派生类模板实参（P2582R1 安全子集）；交换参数映射等未支持情形保持失败而不猜测。完整 C++23 前端仍未完成，矩阵与限制见仓库 `docs/cpp23-frontend-matrix.md` 和 `docs/cpp23-frontend-report.md`。

## 0.10.16 审计后的 STL 导航

按归因审计回退未按实参类型筛选的 ADL `swap` 全局并集启发式；修复限定符别名/模板前向声明泄漏为成员定义、接收者 const 不可行重载、派生类名称隐藏等误报。133 条确认账本审计后为 108 通过 / 25 未决，官方 3,134 点定向回归 0 失败、187 个 review 位置已逐行分类。完整证据与未决项见仓库 `docs/stl-navigation-audit-20261217.md`。

## 0.10.15 MSVC STL 导航

更新包内正式 clangd：修正 `mdspan` 等受 `_Is_extents` 约束的模板参数中 `rank()` 导航多带同名成员的问题；STL 确认问题账本提升到 120 / 133，官方 3,134 点定向回归无失败断言。完整范围、证据与未决项见仓库报告 `docs/stl-navigation-iteration-20261217.md`。

## 0.10.14 模块导入导航

在 `import mkui;`、`import mkui:util;`、`export module` 等指令中把光标放在模块名上按 F12，如果 clangd 没有返回符号定义，扩展会使用工程模块图（CMake 和 MSVC 模块元数据）找到该模块的接口源文件，并定位到 `module` 声明处。安装的 SDK 接口在内容一致时优先打开本机源码映射；多个目标对应不同接口时不猜测。

## 0.10.13 转到定义

F12 的 Kwon 转到定义命令不再依赖编辑器的定义提供器上下文标记；当 VS Code 的命令返回值暂时为空时，会直接向当前工程的 clangd 查询定义并打开结果，同时在输出面板的 Kwon C++ 频道记录查询和返回数量，便于定位无响应问题。

## 0.10.12 MSVC C++23 STL 导航

继续完善在 MSVC STL 23 头文件内部跳转时的候选归属：依赖基类及其偏特化成员、分配器 traits 与作用域分配器、容器基类的 using 别名、受约束的 numeric_limits 特化、标准互斥量模型、optional/variant 内部成员转发、并行算法中间存储清理、flat 容器清理守卫、依赖调用的 ADL swap、ranges 限定名以及限定静态继承成员。

本次改进只覆盖已独立确认的 STL 导航问题的一部分；仍有 15 个已确认边界未解决，258 个定向回归位置进入候选复核。尚未重跑完整 STL 扫描，也不能据此宣称所有 C++23 或 MSVC STL 模板代码都已被完整支持。仓库迭代报告 `docs/stl-navigation-iteration-20261217.md` 记录了实际范围、证据和未决项。

使用 MSVC 和 CMake 时，请保留活动配置的编译数据库、模块映射和接口源文件。`import std;` 需要对应工具集的标准模块接口编译命令。只有 MSVC IFC 而没有接口源码时，clangd 无法由 IFC 生成 PCM。

## 0.10.10 大文件首次打开

大纲、着色和跳转等请求由编辑器控制取消，等待模块解析期间不再因固定的 15 秒超时而丢失结果。打开或关闭未修改的其他标签页不会强制重建当前文件的预编译头。修改或撤销草稿时依然更新相关文件。

## 0.10.9 编辑与导航

同一工程的 F12、转到实现、转到类型定义、查找引用、悬停、补全、大纲和语义着色共用一个 clangd。首次访问已建库文件时，可直接使用分片的导航请求会先查询索引。悬停等需要语法树的请求会触发按需解析。编辑功能没有 Python 回退，旧的导航后端和仅源码开关已移除。

只有手动查看文法树、查看构建分支或请求 MSVC 检查（含表达式类型检查）时才会调用 Python。日常编辑通过标准输入输出连接 clangd，不监听网络端口。

## 0.10.9 MSVC 模块索引

0.10.9 使用标准库头集合解析 `import std`，其中包含 `<cwctype>`。源码版已移除这一兼容方式，直接通过标准模块接口解析 `std::towlower`。对 CMake 生成的 MSVC 模块命令，clangd 会先处理作为外层方法默认实参的嵌套类成员初始化器。

当 `0` 或 `{0}` 同时匹配整数容器和字符串视图时，若字符串视图的字符指针构造与已删除的空指针构造产生歧义，clangd 可选中唯一可用的整数重载。此处理只影响索引和导航，保留原工程的编译命令和构建结果。

在没有默认捕获方式的 lambda 中，MSVC 允许调用函数时按值复制外层的局部 `constexpr` 对象。clangd 仅在平凡复制且可用作常量表达式时采用这一行为，取地址、引用绑定和运行时变量保留原有捕获检查。

## 0.10.8 首次建库

每个工程仍由一个 clangd 负责。收到 CMake 目标图后，clangd 根据物理核心数、源文件数和 Windows 启动时的可用内存分配 1 至 4 个后台工作线程。实际数值见输出中的 `Background index worker limit`。前台仍只允许同时构建一个前导。

clangd 优先索引被多个文件导入的模块接口。同等条件下优先启动导入项多的文件。模块映射中有 64 个及以上导入项的文件同时最多处理 1 至 2 个，其余线程可继续处理普通文件。引用已由有效分片保存时，后续编译单元可以省去这部分记录工作。所有目标的编译命令仍会进入索引检查。

## 0.10.7 接口跳转和首次打开

从接口声明查找实现时，clangd 会在当前目标和依赖都没有函数体时，继续检查依赖该接口的目标。只有符号 ID 和原声明位置都匹配的函数体才会列为候选。调用处仍按调用者的依赖关系查询。

对于工程索引已就绪且内容未改变的源文件，导航请求可以直接复用 Clang 在预处理和语义分析时记录的引用。未保存编辑、索引过期或位置不明确时，clangd 会按需解析。外部头文件按实际包含关系查询。首次建库仍需处理工程编译命令。Windows 下头文件的包含写法与磁盘文件名大小写不同时，索引和编辑中的草稿也能使用同一文件。

## 0.10.6 按 CMake 目标导航

同一个工作区文件夹仍只启动一个 clangd。扩展从 CMake File API 读取源文件归属和库依赖，结合编译清单和每个文件的 `.modmap` 解析模块。不同程序可以各自定义同名类型或导入同名模块。跳转优先使用当前源码的语义结果，寻找函数体时查询当前目标，再查询依赖库。共享声明对应多个合法实现时，编辑器可列出多个位置。

未设置构建目录时，同名配置优先选择有匹配 CMake 回执的构建树。如果一个文件由多组编译参数编译，前台默认使用第一组，可用 `kwon.cpp.target` 指定目标。扩展不会主动配置 CMake。缺少目标回执时，能恢复的关系取决于编译清单中的目标路径和已有模块映射。

## 0.10.5 外部库实现索引

使用 CMake 和 MSVC 模块的工程可以自动索引本机的依赖库实现。扩展读取构建缓存和包导出的模块信息，从 IFC 找到原接口，核对接口内容、配置、安装清单和原工程的编译数据库。匹配到唯一目标后，扩展把该目标的实现命令交给当前工程的 clangd，保留原来的工作目录和编译选项。已安装的公共接口只索引一次。无需把依赖库加入工作区，也不会修改原来的编译数据库。

选择单个应用目标时，需要该目标构建生成的 `.modmap`。输出面板的 **Kwon C++** 频道显示原工程目标和新增命令数。如果只有二进制库，或者接口版本不符、找不到唯一的原工程目标，扩展会保留应用自身的命令。此时查询结果可能只有声明。

## 0.10.4 外部模块导航

打开工程目录之外的模块时，扩展会检查当前工作区的编译清单和本机 `source_roots.json` 映射。能确定唯一所属工程时，复用该工程的 clangd。已安装接口和本地源码内容一致时，F12 优先打开本地源码。未找到函数体时返回空结果。无需在工作区中重复添加库目录。

## 0.10.3 单进程工程索引预览

同一个工作区文件夹使用一个 clangd，所有目标共用一个后台索引线程。同一源文件的不同编译命令分别建立索引，默认用第一条命令解析打开的文档。可通过 `kwon.cpp.target` 指定目标。重复生成内容相同的编译清单或响应文件时，继续已有任务。输出面板的 **Kwon C++** 频道显示进程号、源文件数、编译命令数和后台队列状态。

打开多个文档时，clangd 每次只构建一个文档前导。MSVC 模块源码模式会补入实现单元隐式导入的主接口。大型语法树下会跳过部分导入接口中普通函数的 `auto` 返回类型推断，这些接口作为主文件时仍解析函数体。依赖这些类型的跳转可能暂时没有结果。

首次启动时后台索引编译单元，再次打开复用当前工程的分片。默认在对应工程根目录的 `.kwon/index` 读写（模块缓存 `.kwon/modules`、PCH 临时目录 `.kwon/pch`），多根工作区各自独立。没有数据库时按工作区内发现的源码建立候选清单。可用 `kwon.cpp.buildDirectory`、`kwon.cpp.configuration` 和 `kwon.cpp.target` 选择构建。

输出面板的 Kwon C++ 频道记录索引覆盖和服务错误。模块源码解析暂不能替代 MSVC IFC 读取。

## 0.9.4 模块发现和工作台背景

本地工程按工作区目录选择构建配置、发现模块和刷新索引。只有留存的测试副本使用快照模式。工程移动或重新生成构建目录时，请检查手动指定的 `kwon.cpp.buildDirectory` 是否仍有效。

开启 Kwon 工作台图片背景后，滚动条轨道和分隔区透出底图，顶部固定的命名空间、类和函数保留分层底色及悬停提示。关闭背景时继续使用当前主题。

## 0.9.3 编辑器 AST 和条件跳转

运行 **Kwon: 查看 C++23 文法树 (N4950)**，选择 **编辑器 AST**。首行列出实际解析器。快速语法树有诊断时，Kwon 会在构建入口和源码可以核对、Clang 没有错误时使用该入口的 AST。多个目标保留各自的节点。符号绑定仍沿用原索引。

本次构建没有覆盖的文件可使用本机附加的 C++ 或 Objective-C 源码文法。此时视图会标注“仅源码语法”，并保留缺少头文件、预处理报错等上下文信息。分支视图只表示对语法的检查。它无法确认是否启用，也不能证明缺少 SDK 的平台可以编译。未安装附加文法或新树仍有错误时保留原诊断。

F12 会逐个核对生效目标和实际包含次数。生效目标都指向同一处时直接跳转，只有部分目标启用该行时仍可在 **查看当前行的构建状态** 里查看目标名。多个真实落点仍保留为候选。

## 0.9.2 直接打开头文件

从源文件按 F12 进入头文件时沿用原入口。直接打开时优先采用已打开且能确认的唯一包含者。没有这样的入口时，Kwon 会尝试核对 CMake 编译命令、Ninja 构建记录和 MSVC 包含日志。多个入口同时包含该文件时，命令会显示所选的代表入口、入口总数和构建目标。显示的状态仅适用于该入口。需要另一组宏时，请从相应的源文件跳转。

完整记录里没有的文件会标为本次构建未观察到。缺少可靠证据时显示无法确认。无保护的头文件在同一入口反复展开时，只有每次都跳过的分支才会标为排除，随展开变化的行单独标出。F12 会合并重复落点，多个不同定义保留为候选。证据不全时会提示候选只来自一次展开。

## 当前构建与条件分支

在受信任的 C++ 工作区，右键选择 **Kwon: 查看当前行的构建状态**。这条命令始终读取构建配置，不执行编译。它区分生效、排除、条件指令、仅部分目标生效和无法确认。若头文件缺少入口，可从包含它的源文件按 F12 进入。切换目标时通过 `kwon.cpp.target` 指定 CMake 目标名。

常规模式从编译命令和打开的源文件重放包含顺序、宏定义及取消定义。F12 不会从已确认排除的分支跳到其他分支的同名声明。生效目标不一致时会显示目标名。独立打开没有唯一包含者的头文件、缺少生成头、无法可靠分析的重复包含和没有编译配置的文件可能显示无法确认。缺少编译命令不等于文件未参与构建。插件不会读取基准测试数据库。

与源码平级的 `build` 下会按 CMake 缓存中的源码目录查找唯一匹配的构建树，最多再查两层。存在多份配置时可设置 `kwon.cpp.buildDirectory`。选择纯源码导航后，F12 继续遵守该模式的隔离规则。

## 0.9.0 仅使用项目源码导航（已移除）

0.10.9 起由 clangd 统一处理导航与悬停。

## 0.8.9 头文件与条件编译导航

普通 C++ 文件里，F12 优先使用当前位置的语义绑定，减少同名局部变量和成员调用的误跳。前向声明和类体的编译器符号标识相同，且能核对源码位置时，优先打开类体。只定义宏、没有 include 的头文件也会建立索引。

没有编译数据库时，代码本身位于简单条件分支内也可以查找候选。对于由 `||` 连接的简单条件，会分别尝试单个宏，并在状态栏提示能够得到该落点的条件。推测结果不会改变活动宏和正式索引。生成头缺失时，仍可能找不到宏本身的声明。

切换到非活动分支遇到解析失败时，每份文档对相同分支只尝试一次，在后端记录错误后继续其他查找。编辑文档后重新尝试。

## 0.8.8 源码索引

在受信任的本地工作区打开 C++ 文件后，Kwon 可以直接从源码查找头文件。没有编译数据库时，后端会索引工程目录，读取可确定的 CMake 路径和宏，按 include 的完整后缀反推搜索路径。同名头文件无法唯一确定时，F12 可以显示多个候选。实际构建元数据出现后，优先使用对应编译单元的参数。

普通解析找不到符号时，后端可以单独检查由简单条件宏控制的头文件。状态栏的“条件编译候选”会显示假设的宏值，提示当前构建尚未确认启用该功能。这个检查不会修改项目或当前文档的活动宏。分析器只读取 CMake 中支持的静态声明，不运行构建脚本。动态生成的路径、文件和复合条件仍可能需要真实构建信息。

## 0.8.5 的设置分组

在“扩展 → Kwon C++ AST / IFC”下选择“Kwon 代码分析”或“Kwon 背景”。代码分析分组原名中的加号会导致部分 VS Code 版本在切换分类时渲染出错。改名不影响已有的 `kwon.cpp.*` 和 `kwon.background.*` 设置。

## 可选图片背景

初始关闭。在受信任的桌面窗口按 F1，搜索 **Kwon 背景**，选择图片文件夹或单张图片。确认有效路径后自动开启，取消选择时保留原设置。也可以执行“下一张图片”和“开启或关闭图片背景”。无需更换颜色主题。

打开用户设置，搜索 `kwon.background`。

| 设置 | 初始值 | 作用 |
| --- | --- | --- |
| Enabled | 关闭 | 关闭后停止轮换并移除背景样式，保留路径 |
| Scope | workbench | 整个工作台共用一张图片，editor 只覆盖编辑区 |
| Folder | 空 | 本机文件夹或单张图片的绝对路径 |
| Opacity | 12 | 图片不透明度为 0–100%，推荐 8–18%，0 隐藏图片 |
| Interval Seconds | 300 | 单位为秒，0 仅手动切换，1–4 按 5 秒处理 |
| Transition Ms | 800 | 手动切图和自动轮换时交叉淡化，时长 0–3000 毫秒，0 立即切换 |
| Order | sequence | 按文件名自然排序，shuffle 每轮打乱顺序 |
| Fit | cover | 等比铺满，contain 完整显示 |

在用户设置里搜索 `kwon.background.transitionMs` 可以单独调整过渡时长。首次显示、重复显示同一张图片和关闭背景时不播放过渡。

支持单张不超过 24 MiB 的 PNG、JPEG 和 WebP，只读取所选目录的直接文件。图片在本机读取，不上传。关闭状态下不扫描目录。图片配置只取用户设置，项目不能指定图片路径。

整窗模式覆盖标题栏、活动栏、侧栏、标签、编辑区、底部面板和状态栏。在浅色和深色主题下，资源管理器顶部固定的目录共用一层半透明背景，底部面板标题栏里的筛选框和下拉框在聚焦时加深底色。高对比度主题、展开的菜单、选中行和拖放提示沿用原有样式。原生系统对话框、独立 Webview 内容和部分自行绘制背景的控件仍由各自的界面控制。

实现依赖桌面版 VS Code 当前的装饰样式和内部界面结构，升级后可能失效。扩展不修改 VS Code 安装文件。遇到显示异常可关掉 Enabled，或在用户设置中将 `kwon.background.enabled` 设为 `false`。

## 0.8.2 的直接初始化与系统头文件

在直接初始化的变量名上按 F12 可进入唯一选中的构造函数。变量使用处仍定位定义。系统头文件按翻译单元恢复包含目录，支持 CMake 配置记录、有序目录、响应文件、强制包含和生成文件更新。主题列表只保留全新的 Kwon Tide。

## 0.8.1 的模块和头文件索引

首次解析大型头文件时，状态栏会显示当前查询文件。扩展共享分析进程的响应计时，排队的请求不再单独中止进程。

打开入口文件后，F12 可以直接定位到子目录中的模块接口。没有构建产物时先扫描当前源码目录。已有 CMake 目标时，按目标和配置读取依赖，跟踪编译命令、模块映射、IFC 和接口源码的变化。未保存内容优先。对头文件名按当前编译单元的搜索路径跳转。

同一份源码用于多个目标时，可在工作区设置中指定 `kwon.cpp.target`、`kwon.cpp.configuration` 和 `kwon.cpp.buildDirectory`。配置项默认留空。只在受信任的本地文件中启用。本机扩展调用 Kwon 仓库内的 Python 后端，VSIX 不包含本机 SDK 和解析服务。

## 0.7.7 的标准库跳转

Kwon 现会在完整翻译单元中追踪类外实现，按模板定义位置过滤后来声明的重载，并识别内部断言参数和跨层成员。对于未确定实参的表达式，可提供本机 SDK 索引实际观察到的模板实例候选。自定义分配器、策略类以及其他编译选项可能产生不同的候选。索引没有可用证据时仍可能无法跳转。

在受信任的窗口中激活 Kwon 后，直接打开 MSVC 安装目录里的无扩展名头文件会自动进入 C++ 模式。此行为不改变文件的只读设置。离线索引依赖此工作区的后端、缓存和匹配的 SDK，VSIX 内不含编译器或索引。

在 MSVC 标准库内部按 F12，可从宏展开位置跳到当前预处理分支里的定义。对宏限定的名称，优先使用编译器的引用关系，缺少引用时再按实际展开的命名空间查找。依赖模板调用仍有多个可行重载时，保留候选列表。该功能依赖本机的 libclang、C++23 索引配置和工具集，优先复用带预处理记录的标准库预编译头。其他工具集首次打开会解析对应头文件。未保存的源码不套用磁盘上的旧位置。

## 外部源码只读预览

在受信任的本地 C++ 编辑器里按 F12，项目文件正常打开。外部文件使用当前编辑器组最右侧的原生预览标签，连续跳转复用该位置。工作区外的文件以及 vendor、third_party、external 等依赖目录中的文件会作为外部源码处理。已经打开的目标直接激活，新打开的项目文件排在外部标签前面。原有的项目预览会先保留，避免被覆盖。多个候选或同文件跳转沿用原生导航。

外部源码默认使用 VS Code 的会话只读。双击标签或使用“保留打开的编辑器”会保留标签，文件仍然只读。需要编辑时，在编辑器右键菜单或命令面板中选择 **Kwon: 解除外部源码只读并保留标签（当前会话）**。此操作只撤销本次会话的保护。已有未保存修改的文件不自动加锁，文件系统和用户设置的只读限制仍然有效。

扩展不修改磁盘只读属性、用户设置或全局打开顺序。最右侧插入依赖 VS Code 的内部打开命令。缺少该命令的版本会回到普通预览位置。若关闭 VS Code 的预览标签功能，原生预览复用也会受影响。

## 0.7.3 的大纲目标行

从原生大纲跳到符号时，目标行会显示整行底色和 4 像素左边条。移动光标、编辑文档或切换编辑器时标记消失。标记沿用下文的命令识别条件，行在视口中间时也会显示。可以在 workbench.colorCustomizations 中分别覆盖 kwon.outlineTargetBackground 和 kwon.outlineTargetBorder。

## 0.7.2 的定义跳转和边缘居中

使用原生大纲选中当前可视区上下边缘的符号时，扩展会将目标行移到窗口中间。VS Code 的选择事件没有单独的大纲标志。扩展只响应落在最新文档符号名称起点的单光标命令，并排除鼠标、键盘和刚刚返回的定义或实现目标。其他命令恰好满足这些条件时也可能居中。

类外定义的前置返回类型在外层作用域查找，形参仍可访问类内别名。签名匹配识别命名空间别名。mkvoc 已保存的声明如有经过验证的同一类型完整定义，F12 优先进入定义，详细的复查方法见 voc_f12.md。

## 0.7.1 的配色和模板导航

使用 2017 Dark (Visual Studio - C/C++) 时，Kwon 为 C++ 提供语义颜色默认值。成员方法为浅黄，自由函数为杏色，字段为浅蓝，参数为粉色，命名空间为淡紫，构造函数使用类型色。可以在用户设置的 editor.semanticTokenColorCustomizations 中覆盖这些默认值。扩展不会改写设置文件。更新扩展后，在原来的窗口执行 Developer: Reload Window。

对 mkvoc 的已保存版本，F12 可以显示导入方实际实例化的多组目标、宏形参或拼接后的函数。没有实例化证据的泛型 lambda 只在同文件存在完全相同的已绑定写法且有多个可选成员时给出候选。候选不参与类型推导。

## 原生大纲与语义着色

在语言模式为 C++ 的本地文件中，资源管理器的大纲、面包屑和 Ctrl+Shift+O 共用文档符号。大纲保留模块声明、命名空间、类型、枚举值、字段、构造函数、重载和类外定义，默认省略函数体里的局部变量。类外定义带限定名，点击后选择函数名。参数和返回类型显示在详情中。编辑未保存的文档时使用内存版本。

着色区分类、结构体、枚举、枚举值、命名空间、类型别名、模板参数、方法、函数、字段、参数、变量、宏、运算符和概念。声明、定义、只读、静态和局部属性通过语义修饰符传给主题。语法着色仍负责关键字、注释和字符串。

可从“首选项 → 颜色主题”选择 **Kwon Tide**。扩展不会切换现有主题或改写设置。继续使用原主题时，颜色取决于主题对语义标记的支持和编辑器语义着色开关。可用“开发人员 → 检查编辑器标记和作用域”查看实际分类。

部分反射标注可以附着到类和成员的源码范围，不单独列为函数。该处理未接入 UBT 或 UHT，不能代替引擎生成代码。已保存的 mkvoc 文件还可使用本机辅助索引，依赖过期或编辑后回到源码分析。生成和复查方式见后端 voc_f12.md。

## 0.6.1 的跨目录实现导航

- 在函数调用上按 F12 查看定义，使用“转到声明”查看接口，按 Ctrl+F12 查找函数体。在模块接口的函数声明上按 F12 可跳转到独立实现，反向也可以。
- 对只有接口的 SDK，后端读取 Kwon 目录下的 mkvoc_type_probe/source_roots.json。仅当相对路径相同、接口文本一致时，才使用对应源码树的 CMake 源文件列表。跟踪函数的模块、限定名和签名。对虚函数暂不枚举所有派生类的重写。

## 0.6.0 的宏展开和错误恢复

在 **Kwon: 查看 C++23 文法树 (N4950)** 中选择 **宏展开后的文法树**。即使只选择一段代码，预处理也从当前文档开头开始，使用本机预处理配置。展开后的记号旁显示宏名，能够定位到原实参的记号还会标明“参数”。位置仍按当前文档的物理行列计算。

遇到部分声明无法解析时，文法树保留诊断，并用 `error-declaration` 标出该段。错误恢复只用于浏览。头文件仅提取受支持的宏，不展开整个 SDK 或读取任意系统头文件。预处理跟踪改变记号、超出状态预算或存在活动的 `#error` 时会说明失败原因。

## 0.5.0 的 C++23 文法树

选择源码，右键执行 **Kwon: 查看 C++23 文法树 (N4950)**。没有选区时，从命令面板打开该命令，范围为当前文件。
