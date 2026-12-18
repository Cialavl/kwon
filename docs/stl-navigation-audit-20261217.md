# Kwon MSVC C++23 STL 导航归因审计报告

日期：2026-12-17（Asia/Shanghai）

## 1. 审计目的与结论

本轮不再以继续增加 `XRefs.cpp` 启发式、追求 133/133 为目标，而是按用户提出的问题重新审计：**这些改动究竟是在实现 Clang 缺失的 C++23 语言特性，还是在修补 clangd 对合法代码的导航行为？**

结论分三层：

1. **Clang 前端层：** 现有补丁中确实包含此前完成的 Clang/MSVC 兼容实现，分布在 `clang/lib/Parse`、`clang/lib/Sema`、`clang/lib/AST/ExprConstant.cpp` 等文件（例如嵌套类成员初始化器延迟解析、lambda 对局部 constexpr 的按值使用、整数/字符串视图重载消歧、MSVC 扩展模式恢复等）。这些属于前端语义工作，不应与本轮 `XRefs.cpp` 改动混为一谈。
2. **本次 133 条账本与官方回归：** 所有失败都表现为 clangd 的定义候选集合缺失或多余，没有一条被证据证明是 Clang 前端缺少某项 C++23 语法、Sema 或常量求值能力；`tests/clangd/syntax.py` 的 C++23 语法/AST/导航检查退出码为 0，官方 STL 定向回归 `complete=true`、0 failed。
3. **本轮在 `XRefs.cpp` 的工作：** 绝大多数是 clangd 的解析/排序/模型证据修补，其中一部分是通用解析缺陷，另一部分是面向 MSVC STL 内部实现的启发式模型。后者不能称为“实现 C++23 特性”，且已在审计中确认存在过拟合和误报，必须降级、收窄或回退。

## 2. 审计后最终指标

| 指标 | 审计前（0.10.15） | 审计后（本次） |
|---|---:|---:|
| 133 条确认账本通过 | 120 | **108** |
| 账本失败 | 13 | **25** |
| 官方回归失败断言 | 0 | **0** |
| 官方回归 review 位置 | 260 | **187** |
| review 新增候选记录 | 425 | **176** |
| review 移除候选记录 | 169 | **169** |
| 最终 dev clangd SHA-256 | `38e5ec67…` | `bcbc5ba37c1597daf000852c925dbcf3ab38b74d54874e38565e89d8704fca16` |

- 最终账本审计：[final-audit15/report.json](../build/dev/native/p3/iteration-20261217/final-audit15/report.json)
- 最终官方回归：[results.json](../build/dev/native/p3/dev-stl-regression-h5ADaZ/results.json)
- 逐行 review 审计表：[review187-audit.csv](../build/dev/native/p3/iteration-20261217/review187-audit.csv)
- 回归判定单测：`node --test tests/clangd/stlRegression.test.js` 3/3。

官方最终计数：`watch/passed=1327`、`watch/pending=1331`、`watch/review=184`；`issue/passed=105`、`issue/review=1`；`guard/passed=184`、`guard/review=2`；全部 `failed=0`。187 个 review 中 157 个原 pending、30 个原 passed。

## 3. 本轮实际处置

### 3.1 回退 ADL swap 并集启发式（账本 120 → 108）

原实现在 `LibraryEvidence::SwapOverloads` 中收集 `list/shared_ptr/unique_ptr/optional/tuple/vector/basic_string` 的全部 `std::swap`，并无条件并入每个类型依赖的无限定 `swap` 调用。审计确认：

- 账本 170073 等条目的 `basis` 明确写着“只按对应实参核对，不能把所有实例的并集当作每次查询的必选集合”；
- 该实现让 39 个 review 位置额外出现容器 swap 重载，属于对实参类型未做可行性筛选的候选膨胀；
- 因此删除 `SwapOverloads` 字段、收集逻辑与 `locateSymbolAt` 附加逻辑。

代价：12 条 ADL swap 账本重新失败（`expected:86/560/601/1450`、`variant:1092`、`tuple:847/856`、`utility:503/504`、`optional:438`、`queue:153`、`stack:137`）。这 12 条保留为未决，不再计入通过数；正确做法需要按每个调用的实参类型/ADL 关系筛选可行重载。

### 3.2 修复限定符别名/类型泄漏（review 中的明确误报）

审计发现多处把 `using _Traits = ...` 等限定符别名或模板前向声明当成成员名定义返回：

- `chrono` 的 `locate_zone`/`default_zone`（14 行）多带 `chrono:2463:15`（`_Traits` 别名）；
- `compare` 的 `_Shifted_sign_mask`/`_Sign_shift` 等（12 行）多带 `compare:432/539`（`_Traits` 别名）；
- `numeric` 的 `_Maximum_value`/`_Minimum_value`（2 行）多带 `type_traits:2542:8`（`_Floating_type_traits` 前向声明）；
- `variant` 的 `_Visit`（1 行）多带 `variant:572:8`（`_Variant_raw_visit1` 前向声明）。

在 `locateASTReferent` 中记录与当前标识符名字不同的类型/模板/别名结果；当同一结果集合中已经存在与当前标识符同名的真实成员时，移除这些限定符泄漏项。修复后上述位置只保留正确成员，官方回归无 failed。

### 3.3 接收者 const 可行性筛选

`array<T,0>` 显式特化的 `back()` 有 const/非 const 两个重载；原基类/偏特化补充逻辑把两个都加到非 const 接收者 `_Current.back()` 上。现按接收者 const 限定筛选，保留主模板非 const `array:548` 与 `array<T,0>` 非 const `array:727`，不再添加不可行的 `array:735`（3 行 review 收敛）。

### 3.4 派生类成员隐藏筛选

`_Atomic_integral_facade<_Ty&>` 自己声明了 `fetch_add`，未用 using 引入基类重载；原基类补全错误加入了 `_Atomic_integral` 的 4 个基类特化。现仅当派生类存在自身同名 `CXXMethodDecl` 且没有 using 声明时，跳过基类同名成员补全；同时保留 `using _Base::fetch_add` 的主模板行为，避免误伤 span 的 `using _Mybase::_Mydata/_Mysize`。修复 8 行 atomic review 误报。

### 3.5 失败尝试与回退

- 尝试按别名目标记录过滤所有限定调用，导致 62 个 watch 失败（`construct`/`destroy`/`max_size`/`is_always_equal`/`select_on_container_copy_construction` 等，误过滤 `_Normal_allocator_traits`/`_Default_allocator_traits` 基类），已完整回退。
- 尝试对所有存在同名成员的派生类都跳过基类补全，导致 24 个账本修复回退（span 的 using 引入基类成员被误伤），已收窄为“有自身方法且无 using”后通过验证。

## 4. 剩余 25 条账本的归因

| 类别 | 数量 | 归因 | 是否 Clang 前端 C++23 缺失 | 处置 |
|---|---:|---|---|---|
| 格式化/字符/区域设置 | 8 | clangd 依赖调用/重载可见性与模型证据缺口（`_Fmt_write`、`_On_dynamic_width/precision`、`do_in`、`parse`） | 无证据 | 保留未决；需要按依赖可调用体与重载可行性建模 |
| 限定名/迭代器约束 | 1 | clangd 未按外层 concept 约束选择 `subrange::begin` | 无证据 | 保留未决；应在约束/候选排序层处理 |
| `mdspan stride` | 1 | clangd 当前实例化接收者类型/成员解析缺口 | 无证据 | 保留未决；需修接收者类型与当前 mapping 关联 |
| `ppltasks` | 2 | clangd 对 `_GetImpl()` 返回类型与完成事件接收者的追踪不足 | 无证据 | 保留未决；需通用返回类型追踪 |
| 反向迭代器 | 1 | clangd 对 `auto` 返回类型（`adjacent_find`）与 `.base()` 的解析/排序不足 | 无证据 | 保留未决；需通用 auto 返回类型解析 |
| ADL swap | 12 | 已确认原并集启发式为过度近似并回退；需要逐调用实参可行性 | 无证据 | 保留未决；不再用全局并集伪造通过 |

## 5. 187 个 review 位置的逐行归因

`review187-audit.csv` 为每个位置给出 `classification`、`confidence`、`disposition`，汇总如下：

| 置信度/类别 | 数量 | 说明 |
|---|---:|---|
| 高：账本已确认修复 | 23 | `_Bitcopy_*`、`_Calculate`、`_Flush`、`_Dismiss`、`_Exts`、`_Acc`、`_Map`、`_Allocate*`、`length`、`seed`、`rank`、flat clear |
| 高：通用解析修复 | 100 | pointer_traits 基类成员 21、依赖基类偏特化字段 24、variant 值类别 6、equal_to 5、numeric_limits 8、string_view 重载 8、基类/派生/接收者筛选等 |
| 中：模型扩展（分配器） | 47 | `scoped_allocator_adaptor`、`_Crt_allocator` 等 `allocate/deallocate/construct/destroy` 候选；语义上可能，但仍是模型并集，需按具体接收者类型筛选 |
| 中：模型扩展（锁/atomic 特化） | 9 | `shared_mutex` 的 `lock/try_lock*` 7 行；`atomic<shared_ptr/weak_ptr>` 特化 2 行 |
| 低：待核实 | 8 | `regex` 的 `imbue/getloc` 2 行、`inout_ptr` 的 `get` 1 行；`xmemory` allocate 移除/新增 5 行；不宣称正确，保留待类型可行性验证 |

高置信度行不等于已进入上游测试；中置信度模型扩展不应宣传为语言特性实现；低置信度行应作为后续清理对象。

## 6. 对当前 `XRefs.cpp` 补丁的分类意见

- **可保留的通用修复：** 依赖基类/偏特化成员补全、接收者别名与值类别、限定名命名空间过滤、接收者 const 筛选、派生类名称隐藏、限定符泄漏过滤、约束读取（`_Is_extents` 原始文本）等；这些解决的是 clangd 对合法 C++ 代码的解析/排序缺陷。
- **应标记为启发式模型、不能称为 C++23 前端实现的改动：** `libraryRequirement` 中的 `unique_lock`/互斥量、`scoped_allocator_adaptor`、`char_traits`、随机引擎 seed、`_Allocate` 策略、allocator traits 模型、atomic 显式特化、flat 容器清理等。它们可能改善候选，但依赖 MSVC STL 私有结构和类型并集，需继续以接收者实际类型/约束筛选，并补可复现单测。
- **已回退：** ADL swap 全局并集；无约束接收者基类遍历；宽泛别名目标过滤。
- **前端结论：** 本轮没有确认到需要新增 C++23 解析/Sema/常量求值实现的新问题；若后续发现真实前端缺口，应按最小 C++23 复现、`clang -fsyntax-only`/AST dump 和上游回归测试另行处理，不应继续塞入 `XRefs.cpp`。

## 7. 下一步（按优先级）

1. 对中/低置信度 64 行逐组做接收者类型可行性验证，能通用化的进入 `HeuristicResolver`/`FindTarget`/约束层，不能辩护的回退。
2. 为通用解析修复补 clangd 上游风格单测（限定符泄漏、const 接收者、名称隐藏、依赖偏特化字段）。
3. 用最小 AST dump 审核剩余 13 条非 swap 账本，确认是否可在通用 clangd 层修复；不把模型并集作为语言实现。
4. 补丁、lock、正式扩展与报告保持一致后再发布下一版。
