# clangd 开发版的头文件导航和编辑响应

仅用独立开发版进程与脚本，正式版仍为 0.10.10。工程由现有 CMake 编译清单和目标图选取。索引、临时前导和测试结果均按工程与会话隔离。

## 导航规则

- 头文件有明确编译命令时直接使用。缺少命令时从冷建库和恢复分片的真实包含关系逐层查找编译单元，优先同目标、距离最近的包含者。存在相互冲突的候选目标时保留 clangd 原来的推断。一个目标的多个候选按路径稳定选取，不能保证覆盖所有宏组合。
- 开发版 115 起采用[原生定义和声明请求](native-p3.md#开发版的原生导航)。此前开发版 111 至 113 的普通函数声明优先、覆盖类型和内联成员首选声明、去除 `using` 候选等策略均已撤下。F12 可以显示 Clang 同时解析出的 `using` 引入点和类型定义。对无独立 CMake 目标的头文件，定义所在的分片也必须在实际包含关系内，并且匹配原声明。
- 独立解析无结果时先检查完整文件摘要、预处理活动范围和精确引用。包含上下文不明确、依赖失效或有未确认的草稿时不使用磁盘结果。Clang 的常规全局索引会省略不少块内变量和模板参数。后续修正版对存在解析错误且仍无结果的工程头文件按包含者的真实命令再解析，最多保留一份头文件位置表。磁盘变化使位置表失效。临时编译器实例用完即释放。

## 如何核对位置和符号

[失败位置回放](../tests/clangd/opencvFocus.py)可重复使用 `--file` 选择相对于 OpenCV 源码根的路径。它对选中文件的原失败位置重新请求 F12，保留原先的坐标评分。完成后在 MSVC x64 开发环境中用同一个 dev 批次名运行 [opencvIdentity.py](../tests/clangd/opencvIdentity.py)。脚本只读回放和 LLVM 参照，另写 `identity.csv` 和 `identity.json`。

独立核对需要唯一的编译命令、无错误的翻译单元、有效的引用及可在此翻译单元内定位的目标。头文件使用 LLVM 参照记录的真实包含者并复核包含关系。只有引用、原参照和实际目标三方的非空 Clang USR 均一致，才能确认符号身份。命名空间的不同声明另列 `same_namespace`。多个模板特化共用一处源码时，若坐标精确匹配且 Clang 确认目标是该实例的主模板，记为 `same_template`，不据此判断两个特化相同。缺少证据的记录保留为 `unverified`。符号身份一致不会覆盖坐标差异，也不改变原始通过率。

## 开发版 116 的复测

开发版可执行文件 SHA-256 为 `5cf23778178bfa3d6a590951ebe7e1b49f3b3d4a37b5d4182bc006b93c0690fa`。索引可直接回答只有声明的位置，显式声明请求仅在索引合并了声明和定义时需要还原 AST。下表均为脚本结果。

| 范围 | 结果 |
| --- | --- |
| [语法和导航](../build/dev/native/p3/verify-dev-116/syntax.log) | 48 个编辑示例、37 个 cppreference 示例、4 个整数重载位置、7 个反例和 19 个导航位置通过。[头文件](../build/dev/native/p3/verify-dev-116/headerContext.log)冷启动及恢复共 32 项通过。[多目标隔离](../build/dev/native/p3/verify-dev-116/targets.log)和[编辑器协议](../build/dev/native/p3/verify-dev-116/editor.log)检查通过。 |
| mkui_learn | [开发版 115](../build/dev/native/p3/lessons-6302e064bf5e/run-vVl9MT/results.json)在接口一致时通过 932/932。期间 MKUI 原工程有 3 份接口变化，后续两个消费工程均未接入 28 条外部实现命令。[开发版 116](../build/dev/native/p3/lessons-6302e064bf5e/run-7cQnoo/results.json)在 64 课 126 个源文件中通过 676/932。其余 128 次定义请求均回到匹配的声明，128 次实现请求均返回空。 |
| [voccode](../build/dev/native/p3/voccode/warm-dev-116/run.json) | 复用 7,143 个分片，重新调度 0 个编译单元，225 个文件通过 904/921。17 项 MKUI 查询包含 8 处坐标差异、4 处无实现和 5 次脚本超时。此结果使用原始坐标和 15 秒请求上限。 |
| [MSVC STL](../build/dev/native/p3/verify-dev-116/stl.log) | 6 组类型的定义和声明均通过。 |
| [MKUI 原工程](../build/dev/native/p3/verify-dev-116/mkui-transition.log) | `engine.cppm` 第 198、201 行的 6 个请求均通过。声明在 `window.cppm` 第 184 行，定义和实现在 `window_impl.cpp` 第 1649 行。 |
| OpenCV 原失败样本 | 仅重放 3 个文件、174 个位置。[原评分](../build/dev/native/p3/opencv/dev-opencv-native-116/focus.json)中 89 次精确命中、85 次坐标不同。[逐点核对](../build/dev/native/p3/opencv/dev-opencv-native-116/identity.csv)得到 41 次直接 USR 匹配、48 次主模板匹配、85 次同一命名空间。16 条资源脚本命令仍无法建立 C++ 索引。 |

针对 voccode 的 [19 次 SDK 查询](../build/dev/native/p3/mkui-sdk-only-gsMcWI/results.json)，另用编辑器的取消令牌和当前 SDK 签名进行核对。6 个声明、7 个定义或声明回退、6 个无实现返回均符合只有 SDK 的预期。首次请求 `engine` 函数体耗时 73.17 秒，其中构建前导耗时 70.82 秒。这轮核对不替换原先的计时和坐标评分。

MKUI 和 voccode 的日志分别记录了 76 和 309 个源码视图接口。这些测试不覆盖原生 PCM 的模块可见性与宏隔离。

## 历史定向验证（开发版 111 至 113）

- [C++23 语法脚本](../build/dev/native/p3/verify-dev-113/syntax.log)通过 48 个编辑示例、37 个 cppreference 示例和 17 处导航检查。另有 [20 个冷启动与恢复索引检查](../build/dev/native/p3/verify-dev-113/header.log)，覆盖同名文件错误命令、外层命名空间、外层宏引入循环变量、`using`、内联成员和双向跳转。编辑草稿后不会继续复用旧位置。重复请求和取消见[编辑器脚本日志](../build/dev/native/p3/verify-dev-111/editor.log)。
- MKUI 初次检测到 SDK 与本地源码有 9/19 个模块不同，未合并不匹配的实现库。[按历史坐标重放](../build/dev/native/p3/lessons-6302e064bf5e/cold-bBmirp/results.json)通过 674/802，剩余 128 处全是 `run` 和 `engine` 的实现。随后再次核对时 19 个接口均已一致。CMake 另有 17 个 `@synth_N` 目标只输出 BMI，它们也包含全部接口。匹配库实现时排除这些辅助目标，保留消费者自己的模块命令，仍然拒绝两个真实库之间的歧义。没有改动 SDK 或 MKUI 工程。
- 恢复 28 条库命令后，[首次重试](../build/dev/native/p3/verify-dev-111/mkui-128.json)和[最终开发版重试](../build/dev/native/p3/lessons-6302e064bf5e/results.json)均通过全部 128 个原失败位置，覆盖 64 课。最终开发版恢复 748 个分片、调度 0 个编译单元。重试均按失败位置筛选，没有重新验证其余 674 处。
- [OpenCV 首轮失败项](../build/dev/native/p3/opencv/dev-opencv-failures-111/focus.json)覆盖 1,401 份文件，126,000 处原失败位置中有 64,735 处转为通过，其中 64,556 处与首选参照一致，179 处命中同一符号的其他有效位置。剩余 61,265 处包括 53,011 处落点不同、7,819 处无结果、415 处含额外候选、20 处集合不符。没有请求错误。恢复 3,314 个分片，原有 16 条资源编译命令仍然未能被 clangd 索引。

- 在首轮仍无结果的 7,794 个头文件位置里，首次尝试重放包含者只通过了 [1 个位置](../build/dev/native/p3/opencv/dev-opencv-headers-112/focus.json)。原因之一是磁盘 CRLF 与客户端 LF 表示不同，导致快照校验拒绝复用索引。修正后在客户端仅含 LF 时尝试还原 CRLF，并要求哈希完全匹配。混合换行及其他未保存编辑仍不走这条路径。
- [修正后重新检查同一批位置](../build/dev/native/p3/opencv/dev-opencv-headers-113/focus.json)，119 份头文件新增 4,790 处通过，其中 4,686 处精确命中、104 处完整匹配多个目标。其余 216 处落点不同、2,788 处无结果。`test_intrin_utils.hpp` 的 1,543 处中 1,416 处精确命中，56 处落点不同，71 处无结果。此次结果覆盖上次头文件尝试，不能再加上那 1 个位置。
- [按位置取最后结果](../build/dev/native/p3/opencv/dev-opencv-headers-113/combined.json)后，原 126,000 个失败位置中 69,525 个通过，56,475 个未通过。按[逐点清单](../build/dev/native/p3/opencv/dev-opencv-headers-113/remaining.csv)，有 53,227 处落点不同、2,813 处无结果、415 处候选过多、20 处目标集合不符。最常出现的未通过标识符是命名空间 `cv`，共 16,266 处。两轮使用不同开发版，未复测原先通过的位置，无法给出新版全量通过率。

## 进程和编辑请求

- 每工程一个 clangd。每个子进程有自己的临时目录，磁盘 PCH 在退出时清理，不作为跨启动的工程索引。常驻内存还包括活动 AST、内存映射与正在构建的前导。
- 最多保留一个空闲 AST，串行构建前导。跳转优先于活动文件，之后按入队顺序。同一队首最多被跳过两次。日志记录排队时间、优先级和取消编号。
- Windows 后台索引同时检查可用物理内存与提交余量。两者中较小值低于 2 GiB 时暂停领取新任务，恢复到 2 GiB 后允许一个任务。低于 4 GiB 时限制为一个任务。达到 6 GiB 并持续 10 秒后恢复原并发上限。已有任务继续运行。
- 编辑器的重复大纲和语义着色请求在同一文档版本及工程版本内共享一次调用。取消单个订阅不会影响其余调用者。悬停只保留最新位置，不同位置的跳转相互独立。脚本原有超时不变。

[优化提案](clangd-editor-performance.md)中的跨会话大纲缓存、按依赖精确失效和空闲 AST 字节预算仍属后续工作。

## 前台内存对照

[实测数据](../build/dev/native/p3/verify-dev-111/memory-comparison.json)来自 [voccode 脚本](../tests/clangd/editorMemory.js)。同一个 dev 二进制和编译命令指纹，关闭后台索引，同时打开 `native.cpp`、`precision.cpp` 和 `pages_gsv.cpp`。每个文档并发请求两次大纲、一次语义着色。每组返回的符号和着色数量一致，每个文档只发送一次大纲。每秒左右采样一次，全部请求完成后继续观察 2.4 秒，再关闭进程。每种模式三次完整测量，下表为中位数。

| 指标 | 内存前导 | 磁盘前导 |
| --- | ---: | ---: |
| 全部请求完成 | 26.27 秒 | 23.53 秒 |
| 加载后进程专用内存 | 537.55 MiB | 238.91 MiB |
| 采样专用内存峰值 | 1,881.72 MiB | 1,851.50 MiB |
| 采样工作集峰值 | 1,674.81 MiB | 1,739.46 MiB |
| 临时 PCH 文件峰值 | 0 MiB | 302.03 MiB |

磁盘模式主要降低了加载完成后的占用，专用内存峰值降幅为 1.6%，仍未达到提案的 30% 目标。工作集峰值有所增加。首次带后台索引的准备进程因系统内存不足停止，另有一次在开始采样前因内存余量不足退出，均未计入。对照期间另有 OpenCV 开发版进程运行，当时 MKUI 实现库尚未匹配。以上为三份文档的前台样本，不能据此推断完整工程冷建库峰值或时延。

## 可复现性

开发版 113 可执行文件 SHA-256 为 `b31339a8d1b5742ff8135005095212eb66efd38605c9f40ef2cc6832f2669cc2`。首轮 OpenCV 使用此前的 `ee373f8019ed883f55e8e705f4e6f239b7a7507008d49c9d23a33ae79e2786f2`。均使用 stdio，没有部署 VSIX。

[失败项脚本](../tests/clangd/opencvFocus.py)使用[原全量测试](opencv-0.10.10.md)的差异文件选择输入。脚本检查文件摘要和编译清单指纹，按完整坐标匹配历史记录，先查询再使用原参照判分。每个文件的结果以一次事务写入独立目录。不会将局部成绩登记为全量版本，也不会修改之前的索引和参照。

```powershell
$python = 'C:/No_Install_Apps/python/.pixi/envs/default/python.exe'
& $python -E -s -B -X utf8 tests/clangd/opencvFocus.py dev-new-replay dev-opencv-0510-1216-1516
& $python -E -s -B -X utf8 tests/clangd/opencvFocus.py dev-new-headers dev-opencv-0510-1216-1516 --missing-headers dev-new-replay
```

需要使用 x64 MSVC 开发环境和与原全量测试一致的 OpenCV 工程。第二条命令只选取第一轮仍未返回位置的头文件查询。重新判分已有记录使用 `--score-only`。
