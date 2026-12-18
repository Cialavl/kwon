# 固定输入和回归测试

## OpenCV 5.1.0 全量导航（clangd dev）

使用已经构建成功的 MSVC x64 Release、C++17 配置。在仓库根目录运行以下命令。复用已有的 LLVM 构建树和 `kwon-clangd-dev` 输出。每次新测量使用独立的 `dev-` 批次名，不安装扩展，不启动 GUI。

```powershell
& 'C:/Program Files/Microsoft Visual Studio/18/Enterprise/Common7/Tools/Launch-VsDevShell.ps1' -Arch amd64 -HostArch amd64 -SkipAutomaticLocation
$exe = 'C:/No_Install_Apps/python/.pixi/envs/default/python.exe'
$batch = 'dev-opencv-' + (Get-Date -Format yyyyMMdd-HHmmss)
node tests/clangd/opencvFull.js $batch --index-only
if ($LASTEXITCODE) { throw '建库未完成' }
& $exe -E -s -B -X utf8 -u tests/clangd/opencvFull.py $batch
if ($LASTEXITCODE) { throw '全量请求未完成' }
& $exe -E -s -B -X utf8 -u tests/clangd/opencvScore.py $batch
```

- [建库脚本](clangd/opencvFull.js)通过插件的 CMake 适配器加载整个工程，先从空缓存建库。随后重新启动同一测试服务检查分片恢复，各次启动的诊断在 `session-*/index.json` 与 `clangd.log`。
- [采集脚本](clangd/opencvFull.py)从历史库只读提取输入清单和坐标。每个文件依次打开，使用 [原生客户端](clangd/opencvQueries.js)发送全部 F12 请求及一次文档符号请求。大纲和 F12 分开统计。结果保存在 `build/dev/native/p3/opencv/<批次>/`。中断时用相同批次重新运行采集命令，程序、源码、构建和用例必须与中断前一致。
- [离线评分](clangd/opencvScore.py)在采集完成后校验已封存的 LLVM 参照和数据身份，写入 `summary.json`、`files.csv` 和 `issues.csv`。仅可靠的项目内物理引用计入命中率。已有完整集合证据的点要求无遗漏且无多余候选。查询错误、无结果和自跳分别统计。测试库独立保存，不更新正式登记或历史基线。

从 Kwon 根目录执行。查询旧结果不需要启动语言服务。测试、复测、合并基线和安装扩展分别按授权范围进行。

## 生产插件和测试版本

测试版本和插件版本分别编号。`T20261216.1` 是基于 0.9.3 的一次测量记录，`R0.9.4.1` 是后续生产包记录。两者通过 `based_on` 关联。测试版保留各套件真实的 `program_id`、`data_id` 和状态。一个测试版本可以供多个生产包参考，一个插件版本也可以对应多次实测或不同本机后端。包摘要或后端变化时登记新记录，不改已有 ID。

从项目根目录使用 [releases.py](../tools/releases.py)。它只读现有证据、归档和登记关系，不启动语言服务或测试。默认目录为 `build/versions/`。SQLite 登记库是 `releases.sqlite3`，源码归档在 `sources/`。JSON 清单见 [0.9.3 基线](../docs/releases/T20261216.1.json) 和 [0.9.4 生产包](../docs/releases/R0.9.4.1.json)。

```powershell
$exe = 'C:/No_Install_Apps/python/.pixi/envs/default/python.exe'
& $exe -E -s -B -X utf8 tools/releases.py show T20261216.1
& $exe -E -s -B -X utf8 tools/releases.py show 0.9.4
$pkg = 'build/mkvoc_type_probe/vscode/kwon-cpp-ifc-0.9.4.vsix'
& $exe -E -s -B -X utf8 tools/releases.py plan T20261216.1 $pkg
```

新测量结束后用 `test <测试编号> <vsix路径>` 登记，可重复指定 `--measure 套件=批次`、`--evidence 报告路径`。该命令会读取测试时保存的归档和运行时摘要，对照 VSIX 内的可执行文件和清单。缺少版本或程序来源不同的批次不能混入。生产包登记使用 `plan <测试编号> <vsix路径> --record <发布编号>`，按当前归档、运行时和实际 VSIX 比较。未指定 `--record` 时只归档当前源码并输出建议。不会自动修改测试库、提升答案或执行建议。

### 决定重测范围

| 改动 | 处理 |
| --- | --- |
| 组件和数据相同，已有完整测量 | 引用原结果和原有缺陷。未完成审核的结果保留原状态，不能按通过处理 |
| 只换 VSIX 包或版本号 | 建议检查安装、激活。包文件名不能独立证明宿主与后端相同 |
| 只变背景、主题 | 只建议检查背景和宿主交互。保留原后端数据 |
| 工作区分流、导航或前端命令变化 | 建议检查模块、真实宿主导航、配置切换和前端命令。已测后端不能替代扩展端验证 |
| 解析、绑定、运行时或 SDK 模型变化 | 重新评估全部相关基准及宿主导航。无法可靠隔离影响时扩大到相关全量 |
| 测试工具或依赖锁变化 | 先核对是否改变判据、测试输入、活跃后端。仅增加版本登记工具或未接入的源码不触发同一后端重跑 |
| 数据、工具链、目标、预期、范围或协议变化 | 分配新数据身份，重新测量受影响套件，禁止跨身份当作回归 |

默认计划没有读取新一轮数据身份，因此将未核实数据标记为仅有历史参照。使用 `--data-map` 传入从当前输入重新计算的 JSON 对照表，键为 `套件=原批次`，值为完整 `data_id`。不要照抄旧值冒充当前输入。复用只指引用原测量；任何时候都不能把旧报告改署成当前包实测。

## 查一个结果究竟是谁跑的

```powershell
$exe = 'C:/No_Install_Apps/python/.pixi/envs/default/python.exe'
$versions = 'tools/versions.py'
& $exe -E -s -B -X utf8 $versions current
& $exe -E -s -B -X utf8 $versions list
& $exe -E -s -B -X utf8 $versions show msvc-stl-cxx23 round44
& $exe -E -s -B -X utf8 $versions show opencv-f12 kwon093final
& $exe -E -s -B -X utf8 $versions list --suite opencv-fast --json
```

`current` 只计算源码版本。换成 `snapshot` 会保存并核对 ZIP。其他命令以只读方式查看已有 SQLite，若有待写入的日志，等原写入进程完成后再查。列表显示摘要前 12 位，`show` 和 `--json` 显示完整记录。

整理时读到 90 条 STL、9 条 OpenCV F12（含参照）、3 条 OpenCV 内部快速解析记录。它们均为 `legacy`。例如 `round44` 和 `kwon093final` 保留各自原有的后端摘要，`fast094c` 缺少相应证据。不能从标签推定源码、程序或完整度。这些记录可查、旧的逐点预期仍保留，不能用来声明新旧版本严格可比。

## 新批次如何对应

| 字段 | 定义 |
| --- | --- |
| `suite` 与批次名 | 唯一定位一次观测。改名不会改变输入版本，也不能拿旧名字覆盖旧结果 |
| `program.source` | 选定源码、测试工具和配置的相对路径及文件字节 SHA-256 组成清单，再计算 SHA-256。归档在 `build/versions/sources/<source>.zip` |
| `program_id` | 源码摘要、文件数、扩展清单版本、后端类别、套件后端摘要和主要运行时摘要。测试脚本变化也会产生新版本 |
| `git_head` | 执行时的提交，未提交时可能为空。通过源码摘要区分同一提交下的本地修改 |
| `data_id` | 格式版本、套件名、输入、配置、范围和判定协议的组合摘要。相同文件但测点、预期或范围不同，要分开比较 |
| `state` | `started` 表示已登记但尚未完成，`partial` 表示部分覆盖，`complete` 表示完整采集。完整采集仍可能有错误 |
| `phase` | STL 另有历史导入、已检查、已合并阶段。新检查不会自动提升基线 |

STL 后续审计失败时，已完成部分保留原始版本。若各部分的版本不一致，列表显示 `mixed`，可用 `show` 查看 `portions` 与错误信息。此类记录不能作为完整结果合并。

[版本实现](../mkvoc_type_probe/run_version.py)列出了源码范围和运行时文件。采集常用 Python、Node、C++ 前端、文法绑定与 libclang 文件的摘要。缺失项不能当作已验证依赖。ZIP 不包含完整 SDK、第三方源码、运行时二进制、全部环境变量、正式库或已安装的 VSIX。

## 选测试入口

| 输入 | 执行与存储 | 版本对应的边界 |
| --- | --- | --- |
| 原生协议 P2 | [定向输入](protocol/cases.py) · [进程回放器](../tools/replay/protocol.py) · [命令和结果](../docs/native-p2.md)。本机记录在 `build/native/replay/<批次>/` | 只覆盖协议与小型导航样例。结果按源码、服务二进制、数据摘要分开记录，不加入旧全量基线 |
| MSVC C++23 标准库 | [完整步骤](../mkvoc_type_probe/benchmarks/stl_physical.md) · [回归库](../mkvoc_type_probe/f12_history.md) · `build/mkvoc_type_probe/f12-history/verified.sqlite3` | `stl_cycle.py run` 核实 SDK 头文件和已复核参照。主测和补测须同一版本。独立的 `cases` 记录输入文件摘要。写入 `runs.info.version` |
| OpenCV 构建后 F12 | [原测试流程](../mkvoc_type_probe/benchmarks/opencv_092.md) · `build/opencv-5.1.0/f12/results.sqlite3` | 记录源码、构建配置、构建日志、文件清单、逐点输入和选区。Kwon 与 LLVM 各用不同标签，在各自批次开始时登记到 `kwon_versions` |
| OpenCV 内部快速解析 | [opencv_fast.py](../mkvoc_type_probe/benchmarks/opencv_fast.py) · 同目录 `<批次>.sqlite3` | 独立保存选中文件、分组和旧诊断数量的组合摘要。只有 `--all` 完成全文件处理才能标为全量。依赖旧库里的 `kwon093final` 和 `llvm092` 分组数据 |
| 其他固定项目 | [30 项固定源码清单](../mkvoc_type_probe/benchmarks/fixed_sources.md) | 先核对锁定输入。尚未自动接入上述批次登记的旧脚本不能当成已登记套件 |
| 桌面工程 `mkui_learn`、`mkvoc\code` 和依赖 `imgui_mk` | 只检查当前功能，见[示例脚本](clangd/lessons.js)和[当前工程脚本](clangd/mkvoc.js) | 不做回归，不写测试数据库或版本登记，不与旧快照对比 |

## 一次新旧版本对照

以下为后续获准复测时的示例。要求现有 OpenCV 构建树、测试库和对应的 MSVC 环境一致。每次新建唯一标签。若某条命令异常退出，先检查批次状态。

```powershell
$exe = 'C:/No_Install_Apps/python/.pixi/envs/default/python.exe'
$bench = 'mkvoc_type_probe/benchmarks'
$id = Get-Date -Format 'yyyyMMdd-HHmmss'
& $exe -E -s -B -X utf8 "$bench/opencv_built.py" kwon --label "kwon-$id"
& $exe -E -s -B -X utf8 "$bench/opencv_trace_reference.py" --label "llvm-$id"
& $exe -E -s -B -X utf8 "$bench/opencv_built_score.py" --kwon "kwon-$id" --oracle "llvm-$id"
& $exe -E -s -B -X utf8 "$bench/opencv_fast.py" "fast-$id" --all
```

同一套件积累两轮后，替换下方占位名。对照两轮 Kwon 请使用 `compare`。核对 Kwon 与 LLVM 参照请使用上面的评分脚本。

```powershell
& $exe -E -s -B -X utf8 tools/versions.py compare opencv-f12 '旧批次名' '新批次名'
& $exe -E -s -B -X utf8 tools/versions.py compare opencv-fast '旧批次名' '新批次名'
& $exe -E -s -B -X utf8 tools/versions.py compare msvc-stl-cxx23 '旧批次名' '新批次名'
```

- `compare` 只检查两个批次是否完整且数据一致，并列出程序摘要。不同程序可以在相同输入上对照。查看逐点变化仍用原套件的差异脚本。历史报告中单独对照旧标签的变化量仅供定位。
- 只测文件、只重试失败点、缺少某项版本或新旧结果混用都不能作为严格全量对照。OpenCV F12 只允许相同程序、数据与范围续跑。快速解析每次新建库。采集过程中发现输入或程序变化须另开批次。
- STL 新版全量记录固定了套件输入。更新 SDK、预期或样例时换套件或隔离库，保留旧库。按旧流程复核漏跳、错跳、候选差异、漏测和新样例，确认后才可合并。
- [版本机制用例](test_versions.py)使用临时源码与临时 SQLite，可单独运行 `& $exe -E -s -B -X utf8 tests/test_versions.py -v`。它不测 C++ 语义正确率。
