# Kwon 0.9.2 在 OpenCV 5.1.0 上的全量 F12 验证

使用 [现有构建](opencv_built.md) 的 MSVC x64 Release 和 C++17 配置。输入来自 OpenCV 提交 `e4f78fbcf1a773fbed69e14500e8b734963eb585`。沿用 [codebuild](../../codebuild) 下的源码和 [Ninja 构建树](../../build/opencv-5.1.0/release)，未重编或运行 OpenCV。结果限于这个配置，不代表 C++23 全语言覆盖率。

## 结果

项目内有可靠参照的 987,338 处引用中，986,377 处返回了可核实的单一落点，达到 99.902668%。其中 985,081 处直接命中，1,296 处命中了 LLVM 报告的同一符号的另一处有效声明或实现。另有 928 处通过了完整多候选集合核对。其余 33 处返回的物理位置与参照相同，同时带有条件提示，未计入这两种通过数。

| 范围 | 可核对引用 | 单一落点一致 | 单一一致率 | 包含已核实完整候选集合 | 集合计入后一致率 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 本次构建的项目内引用 | 987,338 | 986,377 | 99.902668% | 987,305 | 99.996658% |
| 其中跨文件 | 351,737 | 350,790 | 99.730765% | 351,718 | 99.994598% |
| 按查询所在文件统计的直接编译文件 | 850,499 | 850,474 | 99.997061% | 850,474 | 99.997061% |
| 按查询所在文件统计的头文件 | 136,839 | 135,903 | 99.315984% | 136,831 | 99.994154% |

在可核对的项目内引用中，漏跳 0 处、单一落点不同 0 处。跨文件和头文件单独按单一落点统计仍低于 99.9%。928 处在不同展开里确实存在多个物理落点，单一落点指标不把这些计为通过。所有 320,626 个始终排除的位置都未返回目标。

**边界**　全部 2,379,184 个位置都发起了查询，包括声明本身、条件指令和未参与构建的文件。LLVM 在构建范围内另有 101,993 处未解析、3,495 处未决重载及 134 处恢复解析。119,917 处引用指向清单外。不能据此声称全部源码实际正确率为 99.9%。Kwon 自带语法树仍在 885 个文件中报告了 163,976 条诊断，其中本次构建范围内 537 个文件有 121,822 条。这些是语法树诊断，不能等同于 MSVC 编译错误或 F12 请求异常。F12 请求异常为 0。

**条件与回归**　25 处受 `opencv_version` 和 `opencv_version_win32` 的选择影响。[分别指定实际目标](../../build/opencv-5.1.0/f12/targets092spell.json)后各通过 62/62 和 44/44。另 8 处重复包含只有一次展开的候选。相对于历史批次 `kwon1` 在同一份新参照上的单一落点计分，12,905 处从未通过变为通过，37 处从单一落点变为 16 组已确认的完整集合和 21 处带条件提示的同一落点。没有遗留从命中变为漏跳的可比位置。

[旧问题回放](../../build/opencv-5.1.0/f12/activity092final-verified.csv)覆盖 1,291 个位置和 2,199 次不同入口的查询。1,269 处直接匹配旧参照，10 处按符号身份确认，11 处随目标变化。剩余一处 `features.hpp` 第 929 行的 `ALIKED::Params()` 从第 908 行的类型声明改跳第 910 行的构造函数。新参照返回了第 910 行。

**批次与复核**　[SQLite](../../build/opencv-5.1.0/f12/results.sqlite3) 保留首次完整执行 `kwon092`、修订后完整执行 `kwon092final` 与独立参照 `llvm092`。三者分别完成了 2,701 个文件和 2,379,184 个位置。最初的 `cold092` 为记录字段出错的试跑，未使用。最后一步只修改了有真实包含入口的头文件索引。重跑全部 584 个头文件的 459,042 个位置后，以 `kwon092spell` 替换报告中相应文件的结果，其余 2,117 个文件沿用 `kwon092final` 的 1,920,142 次查询。报告逐文件记录来源，保留各批次原始结果。此次刷新修复了 21 处漏跳、1 处构造函数差异以及 1 处不在项目内分母中的标准库调用。构建范围也重新扫描并核对。

[最终核对汇总](../../build/opencv-5.1.0/f12/kwon092spell-audit.json) · [每个文件的入口和批次](../../build/opencv-5.1.0/f12/kwon092spell-owners.csv) · [33 处条件提示](../../build/opencv-5.1.0/f12/kwon092spell-pending.csv) · [928 组候选](../../build/opencv-5.1.0/f12/kwon092spell-sets.csv) · [刷新前后差异](../../build/opencv-5.1.0/f12/kwon092spell-changes.csv) · [历史单一落点变化](../../build/opencv-5.1.0/f12/kwon092spell-regressions.csv)

## 构建和行状态

1,168 个编译单元来自 52 个目标。[编译命令](../../build/opencv-5.1.0/release/compile_commands.json)、已生成的对象文件、Ninja 完成记录和 [MSVC 包含日志](../../build/opencv-5.1.0/build.log) 证实了 61,555 对文件与编译单元关系。1,141 个文件直接编译，584 个通过包含进入，976 个在这次构建中没有记录。重放时额外观察到的两条包含关系没有加入 MSVC 证据。

检查了 2,701 个项目文件，共 1,157,356 行。两次构建范围扫描的文件、行范围、历史问题归类和汇总文件 SHA-256 均相同。每个文件的行区间连续且覆盖到末行。14 个文件没有可用的标识符或包含路径，[单独查询其状态](../../build/opencv-5.1.0/f12/zero-site-files.json)得到 4 个生效和 10 个未观察到，没有增加 F12 次数。

| 观察到的预处理状态 | 查询位置数 |
| --- | ---: |
| 所有观察到的上下文都生效 | 1,461,290 |
| 全部排除 | 320,626 |
| 随构建目标、入口或展开次数而变化 | 10,790 |
| 条件编译指令和续行 | 11,505 |
| 文件未见于本次构建 | 574,973 |
| 合计 | 2,379,184 |

行状态按所有已观察到的入口汇总。对 138 个编译单元中的 271 对重复包含关系逐次计算跳过区间。只有每次都被跳过的行才归为全部排除。这里的生效指预处理保留，不能说明函数运行过、模板实例化过或链接器保留了代码。

[逐文件清单](../../build/opencv-5.1.0/f12/activity092spell-files.csv) · [逐行范围](../../build/opencv-5.1.0/f12/activity092spell-lines.csv) · [范围汇总](../../build/opencv-5.1.0/f12/activity092spell-summary.json) · [构建证据 SQLite](../../build/opencv-5.1.0/f12/activity-092spell.sqlite3)

## 导航如何选择上下文

从源文件按 F12 进入头文件时沿用该入口。独立打开时优先使用唯一可确认的已打开入口，缺少入口时查询完整的本地构建日志，按所选目标、路径接近程度和包含深度等规则挑选真实包含者。命令 **Kwon: 查看当前行的构建状态** 显示所选入口。只有完整日志能够支持“本次构建未观察到”这一判断。直接打开 `mat.hpp` 时本次选用 `algorithm.cpp`，从不同源文件进入时 `CV_EXPORTS` 可以分别跳到 `cvdef.h` 第 413 和 420 行。

F12 全量查询为每个文件单独打开会话。对于有多个入口的头文件，只对选定入口做整份 F12 参照。不能把这部分结果解读为对每个入口都执行了全量 F12。遇到同一入口多次展开，Kwon 按生效次数和 Clang 文件实例汇集候选。只有一次展开且能确认绑定时直接跳转，多个不同定义交给 VS Code 展示。

[参照脚本](opencv_trace_reference.py)通过编译命令和 MSVC 记录逐个核对入口。项目内可比较引用要求 LLVM 翻译单元无错误、存在物理目标且目标在项目清单中。外部库、系统库、生成文件、缺少参照和未参与构建的文件不计入一致率。Kwon 和对照脚本都使用 libclang，可能有共同误判。MSVC 日志证明哪些文件被包含，具体行状态由 libclang 依据编译参数重放。

[候选集合复核](opencv_trace_sets.py)只在内存中把每条真实包含路径展开为独立虚拟文件，重新解析后逐一取位置并映射回原文件。要求重放无错误、每份虚拟文件恰好出现一次，原始参照在集合中，并且候选无遗漏也无多余项。比如 `ccl_bolelli_forest.inc.hpp` 第 12 行的 `CONDITION_O` 在两次包含中分别来自 `connectedcomponents.cpp` 第 355 和 1,264 行。[隔离的原版 VS Code 测试](../../build/opencv-5.1.0/f12/activity092-final-host.json)也收到了两个位置。

## 复现

使用本机 MSVC 14.52 x64 开发环境和保留的固定语料库。脚本需要原始空环境参照库、`kwon1`、`llvm1` 和历史复核清单。下方的标签用于全新一轮，若重复运行同一标签则从已提交的文件继续。更换分析器时要用新标签。结果只写入独立的 OpenCV 验证目录，不修改正式 SQLite 基线。

```powershell
$exe = 'C:/No_Install_Apps/python/.pixi/envs/default/python.exe'
$bench = './mkvoc_type_probe/benchmarks'
$batch = Get-Date -Format 'yyyyMMddHHmmss'
function Invoke-KwonOpenCVStep {
    $scriptPath = Join-Path $bench ($args[0] + '.py')
    $options = @($args | Select-Object -Skip 1)
    & $exe -E -s -B -X utf8 -u $scriptPath @options
    if ($LASTEXITCODE -ne 0) { throw $scriptPath }
}
Invoke-KwonOpenCVStep opencv_build_scope -j 4
Invoke-KwonOpenCVStep opencv_scope_repeated
Invoke-KwonOpenCVStep opencv_scope_summary --prefix "activity$batch"
Invoke-KwonOpenCVStep opencv_built kwon --label "kwon$batch" -j 12
Invoke-KwonOpenCVStep opencv_trace_reference --label "llvm$batch" -j 5
Invoke-KwonOpenCVStep opencv_built_score --kwon "kwon$batch" --oracle "llvm$batch"
Invoke-KwonOpenCVStep opencv_built_identity --label "kwon$batch" --oracle "llvm$batch" -j 6
Invoke-KwonOpenCVStep opencv_trace_sets --label "kwon$batch" --oracle "llvm$batch"
Invoke-KwonOpenCVStep opencv_trace_summary --kwon "kwon$batch" --oracle "llvm$batch" --prefix "activity$batch"
Invoke-KwonOpenCVStep opencv_activity_replay --prefix "activity$batch" -j 5
Invoke-KwonOpenCVStep opencv_scope_identity --prefix "activity$batch"
Invoke-KwonOpenCVStep opencv_built_targets --output "targets$batch.json"
Invoke-KwonOpenCVStep opencv_inventory_check
Invoke-KwonOpenCVStep opencv_activity_check
Invoke-KwonOpenCVStep opencv_zero_site_files --oracle "llvm$batch"
```

[原版扩展宿主用例](../host_tests/activity092.js) · [构建记录索引](../cpp_build_inventory.py) · [多次展开处理](../cpp_expansion_links.py) · [行状态和 F12](../cpp_live_branches.py)
