# 工程复盘与通用排错方法

更新于 2026-12-20。先查同类问题的经验，再对照模块报告中的版本和证据。项目约定以 [AGENTS.md](../AGENTS.md) 和当前任务为准。

## F12 先固定预期，再判定结果

修改前按位置记录以下三类预期，保留原始返回值和判定依据。复测使用同一份清单。

- **应跳转**。记录目标声明和选区。模板定义中已确定的名称不需要等待实例。依赖实际类型的名称按同一使用位置的实例收集目标，同时核对缺失和多余候选。
- **应为空**。例如没有源码声明的内建运算符，或参数类型只能由调用决定、却从未调用的泛型 lambda 成员。任何猜测的同名目标都算误跳。用相邻的可跳位置做对照，见 [qualifiedNavigation.js](../tests/clangd/qualifiedNavigation.js)。
- **证据不足**。缺少编译命令、模块或调用方时先补上下文，不能把空结果自动判成失败或通过。区分索引需要处理的编译命令数与实际请求的 F12 位置数。

## 先区分源文件缺命令和头文件缺包含上下文

1. 固定主编译数据库和用例，按源文件、模块接口、头文件与包含片段分组。单独记录只在可选配置中存在的目标，以及根本没有加入目标的源文件。补充命令后逐项核对主命令和变体是否保持原样。
2. 模块接口声明自身与导入分开判定。接口名称和命名空间重名时，不允许跳到命名空间。实现单元可能有隐式导入，按 Clang 实际加载的接口核对。
3. 头文件独立 AST 中的依赖表达式也可能来自缺失的类型。先看真实包含方对该位置的绑定，再看实际实例化。用 `target.field = source.field` 逐侧检查两个不同类型，防止同名候选互相污染。
4. 如果存在编译命令仍报模块不可见，保留原始失败。用内存草稿只补缺失的导入做因果对照，另列对照结果。头文件 F12、独立 AST 诊断和索引任务的完成状态各自计数。

## 模板导航要同时核对使用点、实例化位置和实现文件

定向复测可以减少 F12 请求，但裁剪编译命令会改变可见的实例和实现。沿导入关系向上找实际调用方，再补齐它的依赖和原先正确目标所在的实现文件。只选直接导入者会漏掉经中间模块调用的模板，缺少实现文件时也可能只能跳到声明。

- 按文件、拼写偏移、成员名和实际声明核对全部候选。相同文本出现在另一个未调用的泛型 lambda 中时，保留原始空结果并单列。不能挪用其他位置的实例。
- 用两个调用方和无关同名成员验证候选集合。修改其中一个调用方后，分别检查增量更新、重启恢复是否移除了过期候选。用例见 [instantiatedNavigation.js](../tests/clangd/instantiatedNavigation.js)。
- 语义着色命中磁盘缓存时，前台 AST 可能尚未调度。分别记录 F12 和辅助请求的异常，保留首次请求就查询符号信息的用例，避免预热掩盖问题。

## MSVC STL traits 覆盖层：先验负结果与受控分叉正结果

- **尝试**：资源头 `type_traits` 用宏预改名 MSVC 的 `is_floating_point_v/is_floating_point/is_arithmetic_v/is_arithmetic`，`include_next` 后用 `__is_floating_point` 重建；手动探针（单头/vector/string/complex/format）EXIT=0，可让扩展类型 trait 为 true。
- **结果**：官方 STL 定向回归出现20项失败（watch 16、issue 3、guard1；如 `_Unwrapped` 轨迹因新 trait 参与 MSVC 内部模板而变化），不能合入正式资源头；已完整撤销 overlay，保持0.10.82基础STL 0 failed/3134。
- **结论**：MSVC STL trait 兼容层不能只靠宏改名近似替换；若要做需整套受控 STL overhaul 并重审全部账本。

## 手动增量构建 clangd 必须带 `/utf-8` 等效环境

- **触发条件**：直接 `cmake --build ... --target clangd` 重编 `ClangdServer.cpp` 时出现 `CodeComplete.h(85): error C2001: 字符串字面量中的换行符`。
- **原因**：clangd 源含 UTF-8 字符（如 `•`）；root target `kwon-clangd` 设置 `_CL_=/Y- /utf-8`，手动直接构建若把 `_CL_` 清空，MSVC 按系统代码页解析导致失败。
- **处理**：用 `_CL_='/Y- /utf-8'` 重建；若已有无该标志编译出的 clangDaemon 对象，清仅生成的 `obj.clangDaemon.dir` 再编，不要误判为源码回归。

## 延迟审计先验证单位/捕获组，再引用数字

- **触发条件**：从 clangd 日志 `reply:textDocument/<method>(<id>) <duration> ms` 聚合延迟，或以新脚本替代临时脚本后对外汇报。
- **本次教训**：临时的 `latency.js` 用 `\(\\d+\) (\\d+) ms` 正确捕获耗时；固化的 `latencyAudit.js` 改成分别捕获 id/duration 后误用 `m[2]`（请求 ID）作耗时，导致把成功请求误报为全部<100ms。实际 0.10.70 Outline 成功中位796ms、Token 中位418ms；0.10.76 实时窗口 Outline 成功中位1734ms/P90 10615ms，Token 中位5402ms/P90 14602ms。
- **识别办法**：看原始日志 reply 的耗时是否与统计最大值相符；脚本对样例行做自检（id与duration不同值），并区分成功/服务器取消回包/客户端取消等待。
- **下次提前做**：延迟数字必须同时给样本量、成功/取消、成功中位/P90/最大、取消等待最大；工具修改后先用合成日志断言解析字段，再重算并更正受影响文档。不能把请求 ID 分布当延迟结论。

## VS Code 前端加载慢 / Outline 空：Windows 模块锁残留

- **触发条件**：前台打开/切换模块工程文件后 Outline 空白、着色/hover 慢、跳转很久不返回；输出日志出现 `Still waiting for module lock ... after Ns`。
- **识别办法**：先看最新 `%APPDATA%/Code/logs/<时间>/window1/exthost/output_logging_*/1-Kwon C++.log`，把 `documentSymbol`/`semanticTokens` cancelled 耗时与 `Still waiting for module lock` 对照；再读 `工程/.kwon/modules/.locks/<hash>.lock` 的 `host pid`，用进程表核实 PID 是否存活。0.10.66 上实测 `BC6AEE55FAB73761.lock` 为 `localhost 45972`，PID 已不存在，`documentSymbol` 等 49,428ms 后被取消。
- **根因**：LLVM `LockFileManager::processStillExecuting` 只在 Unix 检查 owner 存活，Windows 恒 true；clangd 被终止/取消留下 `.lock` 后，所有共享该模块源的 AST worker 永久等锁，不是 Outline 渲染或索引内容本身错。
- **上游与修复**：采用上游 [PR #236327 / commit `516a9d40…`](https://github.com/llvm/llvm-project/commit/516a9d40b3717d7ef8fcf9bf0ef076f6748691d0)（Windows `OpenProcess`/`GetExitCodeProcess` + 计算机名 host ID），[LockFileManager.cpp](../llvm/llvm/lib/Support/LockFileManager.cpp) 另兼容旧版本 `localhost <pid>` 本机锁；不要靠不断重启或手动删锁当根治。
- **验证**：重编 `kwon-clangd-dev`、同步 `kwon-clang-dev` 后，在真实 `mkvoc/code` 运行 `node tests/clangd/nativeNavigation.js` 4.793s 通过，旧 `BC6…lock` 被自动回收；`node tests/clangd/editor.js` 原共享 Outline/取消检查 PASS；官方 STL [6eezcB](../build/dev/native/p3/dev-stl-regression-6eezcB/results.json) `complete=true`、0 failed。中断实验构建后残留的 17 个旧窗口 `.obj` 导致 `LNK2011 未链接预编译对象`，按时间戳确认是生成物后仅清理这些对象、增量重编恢复；保留此识别以免把链接错误误判成锁修复。
- **下一步提前做**：修改锁/缓存生命周期后，必须用“残留锁文件 + 初次实际导航/Outline”验证，不只跑临时目录测试；发行前核对包内 clangd 哈希并让用户 `Developer: Reload Window`。

### 升级后模块缓存不复用：resource-dir 带版本目录

- **触发条件**：每次扩展升级/重装后首次打开大型模块工程，旧 `.kwon/modules` 明明有 `.pcm` 却大量 `Built module`，CPU/内存长时间高；同一次运行内随后大量 `Reusing module`。
- **识别办法**：日志统计 `reused_without_build`；查 `.kwon/modules/std.ixx-...` 下有多份命令哈希目录；检查日志 argv/编译命令中的 `-resource-dir=C:\Users\...\.vscode\extensions\kwon-local...-<版本>\native\lib\clang\23`。缓存键包含完整命令，版本目录一变全部失配；同时查 `Still waiting module lock` 的 owner PID，若等于当前 clangd 则是同进程后台索引/前台 AST 竞争，不是死锁。
- **修复**：[clangd.js](../extension/clangd.js) `stableResourceDir` 复制随包资源到工程 `.kwon/toolchain/clang/23`，内容 SHA-256 标记避免重复复制，向 clangd 传 `--resource-dir=<稳定路径>`；0.10.68 首次切换需一次键迁移，之后版本目录变化不影响缓存。验证 `editor.js` clangd argv 与资源副本（303 文件）；大工程二次重载后应看 `reused_without_build > 0`。
- **下次提前做**：涉及工具链升级的缓存必须检查 key 中是否有版本化安装路径/绝对路径；优先把缓存依赖的路径稳定到工程或内容寻址目录，避免每次补丁版本都重建数GB PCM。

## 2026-12-18 接手 GPT 第四批：最终 dev 二进制必须先过官方 STL

- **触发条件**：改动 `SemaTemplateDeductionGuide.cpp` / 推导指引生成或重写继承构造函数逻辑；前端探针（357 项）与 PCH 序列化（68 项）可能全绿，但 STL 头文件中存在只有偏特化、没有主模板定义的类模板（如 MSVC `std::tuple`）。
- **漏检现象**：对 GPT 第四批最终 dev clangd 首次运行 `node tests/clangd/stlRegression.js` 时，解析 `tuple:966` 后以 `0xC0000005` 崩溃；直接 `clang -std=c++23 -fsyntax-only` 包含 `<tuple>` 同样复现。[失败原始结果](../build/dev/native/p3/dev-stl-regression-CMZrfm/results.json)保留。
- **根因与识别**：Refresh 条件直接调用 `Pattern->getTemplatedDecl()->getNumBases()`，而前向声明的主模板没有 `DefinitionData`。今后读取模板定义属性前先 `getDefinition()`，对无定义主模板不进入继承构造 refresh；最小复现是只包含 `<tuple>` 的 C++23 文件与显式 guide 附近 token。
- **验证闭环**：修复后重建 build/llvm 的 `clang`、dev clangd，并用 `kwon-clang-dev` 同步 dev `clang.exe`/`libclang.dll`；[官方 STL 结果](../build/dev/native/p3/dev-stl-regression-Me0DXH/results.json) `complete=true`、0 failed，357 前端、68 跨文件检查通过，然后才打包安装正式 0.10.61。
- **下次提前做**：把 `node tests/clangd/stlRegression.js` 作为任何 Sema/推导指引修改发布前的第一道门；不能以前端/PCH/MSVC 结果替代。保留失败原始目录并记录崩溃 token 与源码行。

### P1467R9 类型扩展先按标准/GCC拆子集，不把字面量通过写成完整支持

- 触发条件：为 `_Float16`/`__bf16`/`_Float32`/... 增字面量后缀、关键字或转换规则。
- 识别办法：先核对 ISO P1467R9、GCC 编译器 part 范围与本地 Target 的 `hasFloat16Type()`/`hasBFloat16Type()`；字面量只改 Lexer flag + Sema 类型选择，别混同完整内建类型/ABI/库。
- 本轮事实：参考 GCC/上游 PR #78503 后先落地 `bf16`/`BF16`（`isBFloat16` → `BFloat16Ty`），保留 `f16/F16`；整数 `1bf16` 拒绝，bf16→double 值保持转换可用；`_Float32/_Float64/_Float128`、f32/f64/f128、标准名称/ABI/库仍是缺口。定向探针 [p1467.js](../tests/clangd/p1467.js) 4 项通过，发行后仍需官方 STL 回归。
- 下次提前做：新增后缀必须覆盖上下大小写、整数负例、类型保持转换和旧后缀回归；同时运行前端 357、额外 12（含 P2266/P2448/P0330、P2280R4、P2071/P1169/P2647、P2590R2 库接口）、PCH/导入 68 与官方 STL。
- 0.10.66 续：补 `<stdfloat>` 时不能假设“资源头无同名文件就代表库无此头”：MSVC STL 14.52 已有 `<stdfloat>`，但对 Clang 只声明空 `namespace std`。做法是先 `include_next <stdfloat>`，再仅按真正预定义的 `__STDCPP_FLOAT16_T__/__STDCPP_BFLOAT16_T__` 补别名；未实现类型不定义，不别名标准 float/double；负例验证 `std::float32_t` 不存在、C++20 包含报错；发行前核对包内 `native/lib/clang/23/include/stdfloat` 摘要与开发副本一致。库层还要单独核实 traits：MSVC STL 14.52 的 `std::is_floating_point_v/is_arithmetic_v` 在 `xtr1common` 硬编码标准三种浮点且禁止特化，对 `_Float16/__bf16` 为 false；Clang 内建 `__is_floating_point` 为 true 不代表标准库 trait 可用，不要改外部 SDK 或以非法特化绕过。词法探针注意用 `String.fromCodePoint(0x1F600)` 生成真实 emoji，避免 JS 把 `\U...` 写成普通 ASCII；P1949 正例只放 NFC 组合，`e`+U+0301/UCN 组合符应作为非 NFC 负例（`p1949.js` 5 项）。
- 0.10.65 续：新增标准模式规则必须同时验证适用语言版本边界；0.10.63 曾把 P1467 的 narrowing/unordered 限制无条件用于 C++17/20，导致旧模式下原本允许的 `_Float16 x=1.0f`、`f16+bf16` 回归。修复为 ASTContext 三个谓词先检查 `getLangOpts().CPlusPlus23`；探针增加 `-std=c++20` 兼容用例（注意基线本就拒绝 `__bf16 y=1.0f16`，不要把它写成兼容预期）。
- 0.10.64 续：C++23 P1467 预定义宏只在目标能力与已实现类型存在时定义（`FLOAT16_T/BFLOAT16_T` 为 1，未实现 32/64/128 不定义）；并补齐 `StmtPrinter` 的 BFloat16 后缀 `BF16`，避免 `-ast-print`/诊断打印 bf16 字面量触发 unreachable。对应探针加入 `p1467Semantics.js`（当前 19 项）。
- 0.10.63 续：按 P1467 限制标准→扩展隐式 narrowing 与 `_Float16`↔`__bf16` 无序运算后，Clang 自带 `avx512fp16intrin.h` 的 `_mm*_setzero_ph` 用 double `0.0` 初始化 `_Float16` 向量触发合法错误，导致 clangd 在 MSVC `/std:c++23preview /permissive-` 下编译 STL 失败而直接 `clang -std=c++23 -fsyntax-only` 仍通过。识别办法：语义限制发布前必须用 clangd 同款 MSVC 标志编译完整 STL `all.cpp`，不能只跑前端语法；自带头应使用明确后缀 `0.0f16`。修复后官方 STL 恢复 `1327/1331/184` 基线并 0 failed；新增 `p1467Semantics.js` 17 项。

## 阶段结束时，把发现变成下一步检查

每个阶段只记录会改变后续做法的发现。下表来自[前端报告](cpp23-frontend-report.md)中的继承构造函数推导案例，也适用于其他需要分阶段生成、保存和读取结果的程序。

| 阶段 | 容易漏掉什么 | 下次提前做什么 |
|---|---|---|
| 问题分析 | 在输入尚未完整时淘汰候选，普通回退结果看起来仍然合法 | 固定同一份输入，分别让晚到的条件成立和不成立。检查最终选中的对象与被排除的对象，尤其是两个分支都能成功的情况 |
| 实现验证 | 反例预期失败，程序崩溃或误拒同文件的正确调用也可能返回相同的退出码 | 要求反例报出预期原因，核对错误数量和发生位置。单独检查同文件的正确调用，用[进程检查](../tests/clangd/frontendProcess.js)排除异常终止和崩溃。分开检查计算和输出，避免把打印阶段的崩溃归给解析 |
| 跨场景复测 | 当前进程能查到对象，换一个读取入口后，依赖声明没有一起导入 | 在写入前先生成结果，读回后再换一种输入。分别覆盖同上下文回读、跨上下文导入和模块导入。检查正常使用、应拒绝的请求、重复使用及不同来源的同名对象 |
| 交付 | 成功退出仍可能伴随错误警告，前置构建失败也可能掩盖未执行的检查 | 用未修改版本、合法重载和真实冲突各做一组对照。对正在排查的警告启用严格检查。按[跨文件检查](../tests/clangd/p2582Imports.js)的做法，分列通过、失败和跳过。保留旧分、重判依据和未决项，核对交付物是否来自实际测试过的构建 |

后续出现相似问题时，先用表中能区分原因的最小用例验证。若检查已自动化，引用脚本和结果即可。若检查漏报，先补上能触发漏报的条件，再修改实现。

## 接到一批问题，先做什么

先用一句话写出可被推翻的判断。例如，“如果是缓存串用了工程，切换到同名文件、不同配置的第二个工程后，返回的符号会来自第一个工程。”据此选择能区分原因的最小检查。仅仅重复观察到同一个错误，无法区分原因。

| 环节 | 容易犯的错 | 下一步动作 |
|---|---|---|
| 接手 | 从上次聊天、一个目录或最新文件名推断现状 | 对照交接文档、最近的变更记录、实际产物、原始结果和运行中的任务。先确认谁在写、哪批已完成、哪些输入变了，只续做缺的部分 |
| 定义问题 | 把用户看到的症状直接归给最底层组件 | 保留真实请求和输入快照，逐层比较输入与输出。找到首次偏离预期的位置，再决定修改哪一层 |
| 核对预期 | 将旧结果、同一实现的两个接口或当前测试脚本当作独立裁判 | 对照需求、适用版本的规范、独立实现或人工构造的反例。检查预期本身能否被反驳。旧分、重判理由和新分分别保存 |
| 划定范围 | 修好一个例子就推广到全部输入 | 冻结整批清单，按原因分组。每组带上原问题、同类用法、只改变一个条件的反例，以及以前正确的相邻位置。证据不足的条目保留未知 |
| 选方案 | 为了消除失败逐个追加名称、路径或特殊值 | 先找已有能力和上游用例，核对本地版本与配置。优先保留原对象、参数和依赖关系。临时回退要写清触发条件、失效条件和来源 |
| 验证 | 只看预期答案有没有出现 | 同时检查必需结果、禁止结果、允许的等价结果和未经解释的变化。多结果系统还要看误报、漏报、排序与范围。用同一组标准比较新旧方案 |
| 报告 | 将“执行完成”“断言通过”“语义正确”“已部署”混写 | 分开记录完成度、断言、未决项和交付状态。按唯一位置去重，检查分项之和、交集、版本与摘要。没有运行的检查明确标注 |

### 什么时候应该停下当前方案

- **命中率上升，错误候选也增加。** 固定一对“应该出现”和“绝不能出现”的例子，找出区分它们的条件。没有区分依据时，保留不确定性，暂不推广这条规则。
- **修一个点，另一个已通过点回退。** 两个点放进同一组，检查丢掉了哪条上下文。先汇总本轮所有变化，避免用第二条例外覆盖第一条例外。
- **小样例通过，真实使用仍失败。** 保留用户入口，逐层对照参数、配置、缓存、请求顺序和结果转换。不要只给小样例加更多相似输入。
- **新一轮运行不能区分任何假设。** 先读已有日志和差异，明确这次运行能排除什么。输入和程序身份一致时复用证据，只有需要测新影响面时才扩大范围。耗时任务保留进度和续跑位置。

## 每轮可复用的记录

小问题写一行即可。复杂问题给每个共同原因一行，逐项原始结果另存，避免重复搬运长日志。

| 真实输入和操作 | 预期依据 | 首次偏差及证据 | 正例、反例、相邻用法 | 结果和边界 | 下一步或停止条件 |
|---|---|---|---|---|---|
| 版本、配置、触发位置 | 谁规定、适用范围 | 哪一层开始变错，什么能推翻判断 | 只改一个关键条件 | 必需、禁止、等价、未知，影响多少位置 | 最小能区分原因的检查 |

交接只需补充可恢复的输入与产物标识、原始报告位置、未完成项和仍运行的进程。下一轮先读差异摘要，需要核实时再打开对应原文。

## 为什么要这样做

### 1. 局部成立的结论丢了使用条件

在不同模板实例里，`swap` 可能绑定到不同函数。把所有实例的重载合并给每个调用，能让 12 个检查转绿，却在 39 个复核位置引入未经实参筛选的候选。两组统计可能重叠，不能相减计算收益。回退后问题清单从 120/133 回到 108/133，暴露出尚未解决的调用条件。

反方向的错误也发生过。宽泛的别名过滤导致 62 个观察位置失败，统一跳过基类成员又使 24 个 `span` 位置回退。判断成员隐藏时需要保留派生类自身声明、`using` 引入、对象的 const 和引用限定。对搜索、推荐、权限和路由同样适用，每个候选都要保留适用对象和条件。详见[导航归因审计](stl-navigation-audit-20261217.md)。

### 2. 层次混淆会把修复带到错误的组件

| 观察 | 能支持的结论 | 仍需核对 |
|---|---|---|
| 具体实例的 Clang AST 已绑定正确声明，F12 落点却错 | 这个实例有可用的语义证据 | 查 clangd 查找、索引和候选过滤，再看扩展有没有改写结果。不能从 F12 失败直接推导 C++23 缺失 |
| 调用处只返回模块接口，实际工程中有实现 | 当前操作和返回对象需要区分 | 分开核对声明、定义、实现、引用。目标内同名搜索只能提供线索，仍需区分重载、命名空间、目标与文件版本 |
| 原配置的词流里没有该名字 | 这个位置在当前配置下无法直接观察到绑定 | 对照宏条件、真实编译命令和另一配置，保留其来源。用头文件替代模块导入会改变可见性和宏隔离 |
| 最小程序能编译 | 该输入在该配置下被接受 | 检查推导出的类型、约束、错误反例和跨文件回读。单个类型能解析，不足以证明重载、ABI、代码生成或库接口完整 |

前端的正面例子是继承构造函数的类模板实参推导。用正确推导类型、应被拒绝的约束反例、生成的推导指引和 PCH 回读分别取证，结论限定在已覆盖的组合。见[前端报告](cpp23-frontend-report.md)、[一致性矩阵](cpp23-frontend-matrix.md)和[扩展使用记录](../extension/README.md)。

### 3. 工作完成量和用户结果是两件事

建库曾在重启时恢复 7,090 个分片，另有 53 条命令重新调度后仍编译失败。队列空、分片多、进程在运行都不能证明可用。检查实际编译命令的成功和失败、未打开文件能否查询、修改后相关结果是否失效、无变化重启是否重复工作。比较速度时分别记录冷启动、缓存恢复、前台延迟、峰值内存和相同输入的覆盖量。见 [P3 实测](native-p3.md)和[实施方案中的验收条件](clang-plan.md)。

## 本次复核的数字和边界

以下是对 2026-12-18 工作区已有记录的核对，未重新执行这些历史批次。

| 证据 | 核对结果 | 避免的误读 |
|---|---|---|
| [3,134 个位置的原始回归](../build/dev/native/p3/dev-stl-regression-T4IH9p/results.json) | 1,616 通过，1,331 待核实，187 有变化待复核，0 断言失败 | 0 失败不等于 3,134 个全对。187 处中有 30 处以前已通过 |
| [133 处问题清单](../build/dev/native/p3/iteration-20261217/final-audit54/report.json) | 108 满足现有断言，25 未通过。原迭代报告分项相加为 106，以逐项记录按唯一 ID 汇总 | 该清单与定向回归重叠，不能合计。两者都无法给出 297,223 点的全量结果 |
| [判定脚本](../build/dev/native/p3/iteration-20261217/auditLedger.js) | 只按缺少必选和仍有禁选决定失败。通过项中有 5 处的 `unexplainedAdded` 非空，涉及 `flat_set` 两处和 `mutex` 三处 | 这些新增项需要另查。字段非空本身也不能证明候选错误 |
| [187 处逐项分类](../build/dev/native/p3/iteration-20261217/review187-audit.csv) | 高置信 123，中置信 56，低置信 8 | 置信度是复核顺序的参考，不能直接写成测试预期 |
| [前端探针脚本](../tests/clangd/cpp23-frontend.js) | 当前脚本通过 357 项（含 `p2582Inherited`/`p2582Guides`/`p2582Dependent` 扩展）；PCH/AST 合并/命名模块 68 项单独计数 | 脚本规模、某次实跑数量和通过数应分别取证 |

**如何继续复查。** 在本轮转入文档复盘前，已用 dev Clang 对[补充样例](../build/dev/native/p3/receiver-audit-20261218/receivers.cpp)做语法检查并提取[声明绑定](../build/dev/native/p3/receiver-audit-20261218/calls-receivers.csv)。与前两批证据合看，64 个中低置信位置中，45 处的新增候选各自至少被一个实例选中过，3 处只有移除项，16 处的新增候选还缺实例证据。下一步应验证候选能否用于原调用，尤其是 `scoped_allocator:216` 的限定静态调用和 `xmemory:591` 的条件分支。上述分类没有改变原分。

**12 月 18 日补充。** 增加容器、分配器和锁的正反例后，上述三组分别为 51、3、10。51 处中有 4 处只在直接实例化库内部类型时取得新增证据。逐项记录与处理顺序见[导航复核与前端工作的先后关系](navigation-cleanup-audit-20261218.md)。具体实例命中、泛型定义处可推断、原始评分通过，应分别记录。

**测试题也可能选错。** 原矩阵用 `constexpr std::sqrt(4.0)` 检查 C++23 的 P0533R9。浮点 `std::sqrt` 的常量求值属于后续 C++26 工作，不能据此判定 C++23 实现缺失。P0533R9 可选用其明确列出的 `std::floor` 等函数，分别核对库声明、语言模式和常量求值结果。本轮没有运行替代探针。见 [P0533R9](https://www.open-std.org/jtc1/sc22/wg21/docs/papers/2021/p0533r9.pdf)、[P1383R2](https://www.open-std.org/jtc1/sc22/wg21/docs/papers/2023/p1383r2.pdf) 和 [std::sqrt 版本说明](https://en.cppreference.com/w/cpp/numeric/math/sqrt)。

**同一版本号下也要分开核对产物。** 历史报告中的补丁、VSIX 摘要与本次磁盘文件可能不同。当前[补丁](../docs/third_party/patches/clangd-p3.patch)与[锁文件](../docs/third_party/lock.json)匹配为 `7f14442e…`。当前 [0.10.81 VSIX](../build/extension/kwon-cpp-ifc-0.10.81.vsix) 内 clangd、dev clangd、[官方 STL 结果](../build/dev/native/p3/dev-stl-regression-6eezcB/results.json) 记录二进制 `83eba9e9…` 一致；dev/构建树 clang 为 `05568f34…`。仅凭摘要不能判定当前编辑器正在使用哪个文件。

| 本次读取的对象 | SHA-256 |
|---|---|
| LLVM 补丁与 lock | `7f14442e0c0952f708423b407c0c94cde5eb5319faf001f56a2bf4a9b25e9f8e` |
| VSIX 文件 | `495d926d6614444b46b998886c9895b2f2cb5ca8c21863daf78ac88321c652f6` |
| 包内和 dev 的 clangd | `83eba9e920d3adf043dc7a4881d0a5874c1374548d547767a75587b61bd4ce54` |
| dev/构建树 clang | `05568f34f0de272d741546c41cd013b8e13426b81f02fbb10b1965cda94c9640` |

项目入口见[根目录说明](../README.md)。上面的 `build/` 链接是本机证据，干净检出时可能不存在。缺少原件时保留“不确定”，不要把另一次运行当成原件。
