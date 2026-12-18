# Kwon 项目交接 · 2026-12-16

> 2026-12-18 补记。本文保留原交接快照。接续前参阅[工程复盘与通用排错方法](docs/engineering-lessons.md)，核对当前产物、最新原始结果和正在运行的任务，避免从过时批次继续。

> 新对话可直接说“先读根目录 HANDOFF.md、AGENTS.md 和其中的执行计划，检查当前批次状态，从首个未完成步骤继续。不要重复跑仍在进行的工作。”

## 先看这三份文件

1. [本项目规则](AGENTS.md)确定交付、权限和 Git 行为。用户最后明确要求本项目屏蔽全局个人规则中的权限控制和 Git 规则。不要套用全局的自动提交、提交语言规则。没有要求本次提交或推送。
2. [本轮实测、进程与接续命令](docs/baseline-20261216.md)记录当前任务的实际状态、结束条件和恢复办法。先查进程和库，不凭批次名称猜状态。
3. [后续工程实施方案](docs/clang-plan.md)列出基线完成后引入源码、接通服务、验证跨编译器模块、并行对照和最终切换的工作包。文档中的计划不能当成已交付的功能。

工作区根目录 `%USERPROFILE%\Desktop\kwon`。入口为 [Kwon.code-workspace](Kwon.code-workspace)。所有相对命令从这个根目录执行，不能假设多根工作区中的终端当前目录就是仓库根目录。若两个对话同时存在，当前操作由一个对话负责。另一个只读检查，尤其不要并发使用相同标签、改被测代码或合并同一份 SQLite。

## 当前交接状态

**最新用户指示**　常规编辑功能统一由工程 clangd 承担。只在手动查看文法树、构建分支和 MSVC 检查时启动 Python。先测 C++23 语法示例，再依次单独检查 `mkui_learn`、`mkvoc\code` 和 MSVC C++23 STL。两个桌面工程只检查当前功能，不做回归，不写测试数据库。具体路径和脚本以 [AGENTS.md](AGENTS.md) 为准。正式版扩展使用包内 clangd 和工程自己的索引。脚本测试使用 `build/dev` 的独立进程、配置和缓存，不生成测试扩展，不进行 GUI 测试。

| 入口 | 本次结果 |
| --- | --- |
| [T20261216.1](docs/releases/T20261216.1.json) | 0.9.3 后端首轮测量，源码摘要 `3200dbb25924…`，原始批次 `base-3200dbb25924-1216`。OpenCV Kwon 和 LLVM 各 2,379,184 点、独立快速解析 2,701 个文件。可靠项目内 986,410 个单目标直接匹配和 928 组完整集合。编辑器诊断 0，绑定树 6,328 条。详见[分母和证据](docs/baseline-20261216.md) |
| STL 例外 | 297,223 个请求已采集，294,350 个保护答案保持一致。第 107 批后续审核因自跳断言中断，`partial` 未提升。91 处原排除位置跳回自身，另有 26 处变化。[离线明细](build/versions/base-3200dbb25924-1216/stl-changes.csv)保留每一项。不要把这些变化或旧报告当作新版通过 |
| [R0.9.4.1](docs/releases/R0.9.4.1.json) | 当时安装 [0.9.4](build/mkvoc_type_probe/vscode/kwon-cpp-ifc-0.9.4.vsix)，工作区源码摘要 `8ac34f1867ad…`。安装未修改用户设置，没有强制重载已开窗口。旧窗口需要 `Developer: Reload Window`。0.9.4 没有实测批次，关联上面的旧测量只供参考 |
| 模块与界面 | [mkvoc 原因与改法](docs/mkvoc-module-check.md)。修复硬编码工程入口，所有真实工作区走通用模块发现，保留旧测试快照。旧入口失败 4/4，改动前通用后端对照成功 4/4。滚动轨道、分隔区、面包屑透明，固定层次栏增加区分。样式在改模块入口前做过隔离检查。成品的功能测试暂缓 |
| P1 | [LLVM/Clang 23.1.7](third_party/README.md) 提交 `6532c21545b74e8dbc62183785d397da73e2442e`。P3 上游工作区保留有意修改，详见[版本锁与补丁](third_party/lock.json) |
| P2 | [历史构建和回放](docs/native-p2.md) · [旧进程](build/native/kwon-x64/kwon-server.exe) · 源码 `17b1f4d02cac…`，程序 `8690185ff7a5…`。旧进程导航 17/17，Python 16/17，旧协议 28/28 |
| P3 | [实现和复测](docs/native-p3.md) · [0.10.9 正式版](build/mkvoc_type_probe/vscode/kwon-cpp-ifc-0.10.9.vsix) 已安装。`code` 和 `mkui_learn` 两个工作区均由正式版扩展各启一个 clangd。常规编辑 8 项共用工程服务。脚本测试见[测试与部署隔离](docs/native-p3.md#dev-隔离)。 |

### 下一步如何衔接

1. [按版本查记录](tests/README.md)。SQLite 登记在 `build/versions/releases.sqlite3`。两个版本有相同的 Python 后端、运行时和模型综合摘要 `6ea1ebc01b07…`。外层入口有改动，不能把 0.9.3 的结果改成 0.9.4 通过。生产包没有重新确认输入，尚未执行计划列出的检查。
2. 继续前先核对 `git -C third_party/llvm-project status --short --branch` 及 [P3 补丁](third_party/patches/clangd-p3.patch)。工作树中的 `ProjectTargets.h` 和 `MSVCModuleProjection.h` 都是补丁组成部分。不要还原或重复应用。[开发版导航](docs/native-p3.md#开发版的原生导航)已分别接入定义和声明。开发版已切换到 clangd 的模块扫描和 PCM 构建。仍需模块接口源码及其编译参数，不直接加载 MSVC IFC 的语义数据。正式版包未更新。
3. 后续若用户恢复测试，优先冷启动验证模块、未预先打开的接口、重建后的增量刷新和真实 F12。STL 先用现成结果分析 23 条旧物理审核确认但本次有变化的样例和 3 条原未决样例，再处理 91 个无物理目标的自跳。固定库输入变化时另记数据版本。mkvoc 等变化中的工程只做功能检查。

## 已经做了什么

### 整理与版本管理

- 本地仓库在整理时初始化为 `main`。本批启动时没有 HEAD，不能把后来创建的提交倒填进旧测试。用户已有未跟踪内容包括大部分工程。不能用 `git add .` 把它们一并提交。
- 清理了与 Kwon 无关的磁盘扫描、崩溃转储、旧临时脚本等 23 个条目共 48 个文件，移入回收站。原两套源码目录中的 382 个文件都保留。[整理前快照](build/versions/before-layout-1ea3191ed895ceec7650b4afcdf374c72a5250a911fc2af7d906af2752144017.zip)包含文档和证据，[被测源码快照](build/versions/sources/3200dbb259243b3adf2168c314189d84901e68997fe76d04e1e4632044b35ced.zip)包含 335 个版本输入和清单。两者范围不同。
- [版本采集](mkvoc_type_probe/run_version.py)、[查询工具](tools/versions.py)、[测试说明](tests/README.md)已接入 STL 主测、补充核对、断言、OpenCV F12、LLVM 参照和内部快速解析。此前 16 项定向检查通过，含重复导入、输入变化、跨版本证据、回滚、部分结果和历史隔离。
- 整理时只读盘点了 102 条历史记录。90 条 STL、9 条 OpenCV F12（含参照）、3 条 OpenCV 快速解析。旧批次标记 `legacy`，保留原始指纹和判定，不能从名字补造源码版本。失败部分记录可能为 `mixed`。
- [Git 忽略规则](.gitignore)已覆盖 `build/`、`out/`、`codebuild/`、数据库、索引、缓存、压缩包、二进制、预留的 LLVM 和 IFC 工作树。Git 忽略只限制索引，文件仍占磁盘。本轮开测时 C 盘约 154 GiB 可用，后续操作前重新查看。
- [开发与版本管理](docs/development.md)记录整体版本策略。VSIX 名称无法唯一定位后端，当前插件还从本机工作区加载 Python。源码总摘要包含测试程序，记录中另外拆分后端、扩展、运行时和测试工具，以判断哪些测量仍可参考。

### 已有解析与编辑功能

| 领域 | 先读哪些源码或说明 | 需要保留的行为 |
| --- | --- | --- |
| VS Code 与宿主 | [扩展入口](mkvoc_type_probe/vscode/extension.js)、[清单](mkvoc_type_probe/vscode/package.json)、[请求协议](src/server/protocol.md) | 文档增量同步、未保存内容、取消过期结果、UTF-16 光标，F12、实现、引用、悬停、补全、语义着色、原生 Outline 和条件提示 |
| 编辑与导航 | [导航](mkvoc_type_probe/cpp_navigation.py)、[构造初始化](mkvoc_type_probe/constructor_navigation.md)、[外部标签](mkvoc_type_probe/vscode/navigationTabs.js) | 项目内和外部源码分流，外部预览复用与只读，声明和实现双向跳转，Outline 定位与可辨识的选中行 |
| 解析与绑定 | [架构图及流程](mkvoc_type_probe/architecture.md)、[解析入口](mkvoc_type_probe/cpp_ast.py)、[符号绑定](mkvoc_type_probe/cpp_symbols.py) | 默认绑定树使用 cxx-frontend 1.1.27、Kwon 适配和位置还原。编辑器树初始共用，之后可由 libclang 的构建视图或构建外的 Tree-sitter 视图替换。独立 N4950 文法推导另作查询 |
| 构建与依赖 | [并行索引](mkvoc_type_probe/parallel_index.md)、[隐式头文件](mkvoc_type_probe/implicit_headers.md)、[构建证据](mkvoc_type_probe/cpp_build_inventory.py) | 区分无构建的静态扫描和有构建证据的活动分支。头文件可能有多个包含者、多目标、重复展开。保留不确定性、诊断与物理位置 |
| 模块与模板 | [IFC 分区](mkui_type_probe/ifc_reader.py)、[解码](mkvoc_type_probe/ifc_cpp.py)、[求值](mkvoc_type_probe/ifc_eval.py)、[深层推导](mkvoc_type_probe/depth_results.md) | 无 IFC 时从模块源码建立索引，生成或重建后刷新。源文件更改、未保存内容、分区和导入传播需要单独处理。禁止针对 MKUI 名称硬编码答案 |
| 标准库与测试 | [STL 历史](mkvoc_type_probe/f12_history.md)、[测试语料](mkvoc_type_probe/benchmarks/fixed_sources.md)、[语法样例](mkvoc_type_probe/cppreference/README.md) | 固定库用于累计回归。mkvoc、mkui_learn、imgui_mk 经常变化，只作功能验证。5,552 份 cppreference 去重样例不能证明全部 C++23 语法和语义正确 |
| 可选界面功能 | [背景](mkvoc_type_probe/vscode/background.js)、[图像](mkvoc_type_probe/vscode/backgroundImages.js) | 背景默认关闭，已有图片轮换、透明度等功能。保留用户选择的主题。以原版 VS Code 的 VSIX 交付 |

旧代码目录名带 `mkvoc` 或 `mkui` 是历史沿用。Kwon 项目与用户工程相互独立。不要为了整理名称直接移动后端，原插件以及跨目录脚本有路径依赖。固定第三方源码放在 `C:\Cpp_Libs\src`，已有 30 个条目，锁定清单见 [fixed_sources.json](mkvoc_type_probe/benchmarks/fixed_sources.json)。OpenCV 的可构建副本是本项目的 `codebuild/`，不是要迁移到 `src/` 的 Kwon 源码。

## 长期目标和必须防止的误判

- 面向 MSVC C++23、标准库模块和跨模块模板。典型需求是编辑器新增此前 IFC 中不存在的控件 ID，或修改另一个模块的模板返回表达式，不重新编译整个工程也能追踪到新定义和类型。
- 重点保留 `decltype(panel())::View`、`panel["hint"_id]`、`setSizeOverrides(..., {.fixedH=28.0f})`、`Mk::engine().run()`、`EngineCore::quit` 及 `Mk::Window<Studio> studio(...)`。最后一种是变量直接初始化，变量名、构造函数、后续使用和模块名片段须分开绑定。
- 其他功能样例包括已编译和未编译的课程模块、Windows SDK 的 `SetUnhandledExceptionFilter`、包含路径中同名头、lambda 捕获指针访问继承成员、复杂重载、约束、特化、宏展开和多个实现位置。用户自研 MKUI 源码优先看 `%USERPROFILE%\Desktop\imgui_mk`。这些是回归动机，不能声称本轮已逐个复测。
- 用户要求实际正确率至少 99.9%。报告必须说明分母。F12 得到非空结果不代表正确。分别统计漏跳、错跳、自跳、额外候选、缺候选、未核实、无物理落点、构建外和未采样。Clang 参照可能错，不能拿 Kwon 的历史答案喂入被测解析器。
- 旧 OpenCV 测试用的是 MSVC x64 Release、C++17。STL 才是 C++23。两者通过也不能证明完整的 C++23 模块互操作。现有 Kwon 查询已可使用 libclang，因此与 LLVM 的一致率有共享实现的影响。进一步放行需要独立 MSVC 证据和人工断言。
- 当前没有证据证明可把 IFC 无损转成 Clang AST 或 PCM。要先验证模块语义边界，再决定原生服务能替代哪些查询。不要把缺少定义体、约束或位置的情况伪造成真实源码。

## 交接原则

只记录可从文件、命令和实测复核的结果。新对话不能依靠旧聊天的进程会话号、内存变量、截图或口头承诺。通过 Windows 进程命令行、日志、SQLite、归档清单和隔离宿主报告恢复。若后续对话修改计划，也应在本文件注明最近完成的步骤、实际使用的标签和未解决问题。
