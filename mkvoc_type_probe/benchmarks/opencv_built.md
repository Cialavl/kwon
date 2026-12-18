# OpenCV 5.1.0 构建后 F12 全量测试

后续采集使用[带版本记录的测试入口](../../tests/README.md)。本文保留首次构建的配置、命令和结果。

## 输入与构建

使用本地提交 `e4f78fbcf1a773fbed69e14500e8b734963eb585`。原始工作区做过精简，使用独立 Git 索引将这个提交的受版本控制文件完整检出到 [codebuild](../../codebuild)，没有复制 Git 历史。没有改原工作区、全局设置和正式的 SQLite 回归库。构建目录为 [build/opencv-5.1.0/release](../../build/opencv-5.1.0/release)。

- 使用 Visual Studio 2026 的 MSVC 19.52、x64、Release 和 Ninja，按项目配置使用 C++17。构建 1,707 个步骤全部通过，计 17 个模块、16 个 DLL，`opencv_ts` 为静态库。构建了测试及性能测试的可执行文件，本次运行 Kwon 的定义查询，没有运行 OpenCV 自己的测试程序。
- 为保持离线，关闭需要下载的 IPP、FFmpeg、Orbbec 和可选内嵌字体。未构建 Java、Python 绑定。保留源码内置依赖供编译使用。测试分母仍只覆盖项目自己的 C++ 源码。第三方、系统及生成文件的落点单列，未算作项目内成功。
- [配置日志](../../build/opencv-5.1.0/configure.log) · [构建日志](../../build/opencv-5.1.0/build.log) · [实际编译命令](../../build/opencv-5.1.0/release/compile_commands.json)

## 查询与核对方法

[测试程序](opencv_built.py)逐文件核对 SHA-256，复用 [空环境](opencv_empty.md) 的 2,701 个文件、1,157,356 行和 2,379,184 个查询位置。每个位置由相对文件路径、文件哈希和字符偏移标识。Kwon 使用常规 `Project.request` 的 `definition` 操作，选择真实的构建目录和 Release 配置。每个文件的查询期间冻结输入，省去交互式轮询。每个文件独立提交，执行前后校验输入指纹和脚本摘要。测试没有通过 VS Code 界面逐次按键。

[LLVM 参照](opencv_built_llvm.py)从编译数据库提取 C++ 版本、预处理定义、包含目录和强制包含项，使用同一套 MSVC 和 SDK 的头文件，用 libclang 重新分析。它未调用 MSVC 重新编译。Kwon 的头文件索引也使用 libclang，双方可能存在共同误判。这里只报告项目内 F12 落点的一致性。

[比较程序](opencv_built_score.py)只在两轮查询结束后读取历史结果。直接可比的引用必须由无错误的翻译单元给出，且目标有可核对的源码位置。比较文件、行及 UTF-16 列号。大小写不同的路径需要核对物理文件。声明与实现需要非空的同一符号标识。[复核程序](opencv_built_identity.py)在同一无错误的翻译单元中复核单一不同落点，另外记录证明和未证实的差异。未启用分支、多个候选、当前声明自身、存在诊断的翻译单元和缺少可靠参照的位置不算成功。

## 结论

MSVC 构建成功后才开始分析。Kwon 与 LLVM 两轮各覆盖 2,379,184 个位置，逐文件计数、输入指纹和 SQLite 快速完整性检查均通过。Kwon 请求异常为 0。按本次配置，在 1,002,127 处可核对的项目内引用中，复核后一致 1,000,371 处，**一致率为 99.8248%**。距 99.9% 还需在相同分母上净增加 754 处一致。不能从这个子集推断全部位置的实际正确率。

| 参照环境 | 文件数 | LLVM 无错误文件 | 可核对引用 | 复核后一致 | 一致率 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 本文件有唯一编译命令 | 1,140 | 1,140 | 850,437 | 850,437 | 100% |
| 借用同模块编译参数的头文件等 | 947 | 476 | 100,131 | 98,854 | 98.7247% |
| 无对应编译命令，使用通用配置 | 613 | 293 | 51,497 | 51,042 | 99.1165% |
| 一个文件对应两个目标，默认未指定 | 1 | 1 | 62 | 38 | 61.2903% |
| **合计** | **2,701** | **1,910** | **1,002,127** | **1,000,371** | **99.8248%** |

上述集合中，跨文件一致 358,534 / 360,241，**99.5262%**。其中具有唯一编译命令的源文件跨文件一致 310,953 / 310,953。Kwon 实际读取到编译数据库配置的文件也有 1,140 个，全部覆盖第一组。头文件借用参数是 LLVM 参照端的处理，无法证明编辑器应当使用的唯一上下文。

初次比较包含 999,183 处坐标精确一致和 1,165 处同一符号的定义，共 1,000,348 处。另对 1,043 处目标差异按符号标识复核，确认 16 处是同一符号的声明，7 处是同一命名空间的不同声明。保留原始成绩和复核明细。

## 仍有 1,756 处未计为一致，分布在 162 个文件

| 复核分类 | 位置数 | 判断依据 |
| --- | ---: | --- |
| 头文件有两种真实配置 | 907 | `CV_EXPORTS` 在导出和使用 DLL 时指向不同宏定义，Kwon 命中调用方，固定参照采用导出方 |
| 有条件的相同落点 | 649 | 返回唯一目标，文件与行列完全相同，但 Kwon 仍标有宏条件 |
| 无跳转目标 | 87 | 其中 84 处是跨文件，24 处涉及一个文件的多个构建目标 |
| 仅找到导出方的包含记录 | 84 | 已观察的有效 `CV_EXPORTS` 引用均指向导出分支，Kwon 给出另一分支 |
| 不同符号标识 | 18 | 包括 `format` 10 处、`findFile` 和 `convertTo` 各 2 处，另有 4 处涉及类名、构造函数或其他重载 |
| 未找到适用的包含记录 | 10 | `OPENCV_FFMPEG_API` 9 处，`CV_EXPORTS` 1 处，保留待查 |
| 两种包含环境都指向另一分支 | 1 | `CV_OCL_RUN_` 在两种环境下均指向第 61 行，Kwon 跳到第 80 行 |

[头文件复核](opencv_built_contexts.py)从本次 MSVC 构建日志提取真实包含关系，在 30 个实际编译单元中重新检查 72 个头文件的 1,002 处宏差异。每个头文件在导出和使用 DLL 的配置下各选一个可用的包含单元。只采信无错误且能绑定到指定宏的结果。例见 [mat.hpp 第 97 行](../../codebuild/modules/core/include/opencv2/core/mat.hpp#L97)。编译 `blenders.cpp` 时定义了 `CVAPI_EXPORTS`，目标为 [cvdef.h 第 413 行](../../codebuild/modules/core/include/opencv2/core/cvdef.h#L413)。编译 `test_pose_graph.cpp` 时未定义它，目标为 [第 420 行](../../codebuild/modules/core/include/opencv2/core/cvdef.h#L420)。这类位置应关联当前目标或包含者。没有把选择其他配置可以命中的位置并入固定配置的通过量。

649 处条件落点涉及 `HAVE_OPENCV_VIDEOIO`、`HAVE_OPENCV_IMGCODECS`、`HAVE_OPENCL`、`HAVE_OPENCV_DNN` 和 `HAVE_OPENCV_FLANN`。[模块清单](../../build/opencv-5.1.0/release/opencv2/opencv_modules.hpp)和 [cvconfig.h](../../build/opencv-5.1.0/release/cvconfig.h) 定义了这些宏。生成头存在本身不能证明每个打开的文件都已使用相同的预处理环境。

[双目标对照](opencv_built_targets.py)使用 [opencv_version.cpp](../../codebuild/apps/version/opencv_version.cpp) 实际存在的两条命令。默认未选目标时，参照使用第一条命令，Kwon 有 24 处漏跳。指定 `opencv_version` 后 62/62 一致，指定多定义了 `OPENCV_WIN32_API=1` 的 `opencv_version_win32` 后 44/44 一致。没有将对照结果回填主测试。

## 分母、诊断与历史比对

- LLVM 给出 1,125,711 处无错误上下文的有效引用，其中外部 86,059 处、生成文件 3,560 处、项目清单外 33,965 处。扣除这些后得到主表分母。保留项目自有测试和样例，剔除第三方目录和合并的 GoogleTest 源码，单独的 C 和 CUDA 文件不参与 C++ 测试。
- 其他位置包括未启用分支 556,322 处、声明 342,780 处、无可靠目标 256,133 处、未决重载 12,317 处、带错误翻译单元的其他行 80,621 处、错误所在行 4,470 处、恢复游标 830 处。带错误翻译单元的其他行中，有 72,085 处项目内引用，初次一致 71,452 处，单列为弱证据。
- Kwon 对全部位置分别返回单一目标 1,599,507 处、无目标 543,346 处、位置自身 234,997 处、多个目标 1,334 处。全部无目标数包括未启用分支等没有可靠参照的位置。Kwon AST 在 798 个文件报告 159,671 条诊断，其中 336 个文件有唯一编译命令。诊断可能来自包含文件和重复解析，没有按根因去重。MSVC 构建和 F12 落点结果都不能证明 AST 已无诊断。
- 在同一批 1,002,127 处构建后参照上重新计分，空环境保存的 `clean9` 初次一致 842,314 处（84.0526%），本轮初次一致 1,000,348 处（99.8225%）。两边均不加本轮额外复核。保持一致 842,243 处、新增一致 158,105 处、从一致变成未通过 71 处、两轮均未通过 1,708 处。复核后原来一致的 71 处中仍有 62 处需要检查。两轮使用的配置和导航模式不同。这一比较反映配置对结果的影响，不能直接解释为版本回归。
- 最初 13,539 处历史漏跳中仅 9,778 处两端属于当前项目清单。本轮对原目标精确一致 9,326 处，仍有 271 处无目标、172 处条件匹配、9 处差异。原来落点不同的 1,276 处中，1,152 处精确一致，124 处不同。历史环境与本轮不同，此组不与主表合计。

## 结果文件

- [复核后清单](../../build/opencv-5.1.0/f12/kwon1-review.csv)及[分类汇总](../../build/opencv-5.1.0/f12/kwon1-review.json)由[合并脚本](opencv_built_review.py)生成。每条记录保留相对路径、从 1 开始的行列、参照、实际落点和分类。
- [初次计分](../../build/opencv-5.1.0/f12/kwon1-summary.json) · [逐文件诊断](../../build/opencv-5.1.0/f12/kwon1-files.csv) · [原始差异，含弱证据](../../build/opencv-5.1.0/f12/kwon1-issues.csv) · [历史比对](../../build/opencv-5.1.0/f12/kwon1-historical.csv)
- [符号复核](../../build/opencv-5.1.0/f12/kwon1-verified.csv) · [宏上下文](../../build/opencv-5.1.0/f12/kwon1-contexts.csv) · [指定目标对照](../../build/opencv-5.1.0/f12/target-control.json) · [独立结果库](../../build/opencv-5.1.0/f12/results.sqlite3)

## 构建缓存注意事项

首次构建完成，生成 16 个 DLL、35 个 EXE。MSVC 的中文包含前缀在 Ninja 规则中显示为乱码。抽查 `algorithm.cpp.obj` 时，Ninja 的依赖数量为 0，但构建日志中有大量实际头文件记录。首次构建使用完整源码，本轮分析前后均校验输入。后续修改头文件时，不宜依靠这份 Ninja 缓存自动触发重编。保留原构建树和日志，未改动系统语言或工具链。

## 复现

在 Kwon 根目录使用 VS 2026 x64 Developer PowerShell，工具集为 14.52。使用同一份源码副本。以下命令记录构建参数和静态测试步骤。头文件复核需要保留本轮完整的 `build/opencv-5.1.0/build.log`。增量构建的输出不覆盖该日志。首轮准备会读取固定空环境库的文件清单与位置，测试时不向解析器传入历史答案。

```powershell
cmake -S codebuild -B build/opencv-5.1.0/release -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_EXPORT_COMPILE_COMMANDS=ON -DCMAKE_INSTALL_PREFIX=build/opencv-5.1.0/stage -DBUILD_SHARED_LIBS=ON -DBUILD_TESTS=ON -DBUILD_PERF_TESTS=ON -DENABLE_PRECOMPILED_HEADERS=OFF -DBUILD_JAVA=OFF -DBUILD_opencv_python3=OFF -DOPENCV_PYTHON_SKIP_DETECTION=ON -DPYTHON_DEFAULT_EXECUTABLE=C:/No_Install_Apps/python/.pixi/envs/default/python.exe -DWITH_IPP=OFF -DWITH_FFMPEG=OFF -DWITH_OBSENSOR=OFF -DWITH_UNIFONT=OFF -DWITH_ITALICFONT=OFF -DOPENCV_DOWNLOAD_PATH=build/opencv-5.1.0/downloads
if ($LASTEXITCODE -ne 0) { throw 'Configuration failed' }
cmake --build build/opencv-5.1.0/release --parallel 11
if ($LASTEXITCODE -ne 0) { throw 'Build failed' }
$exe = 'C:/No_Install_Apps/python/.pixi/envs/default/python.exe'
$bench = './mkvoc_type_probe/benchmarks'
& $exe -E -s -B -X utf8 -u "$bench/opencv_built.py" prepare
& $exe -E -s -B -X utf8 -u "$bench/opencv_built.py" llvm -j 4
& $exe -E -s -B -X utf8 -u "$bench/opencv_built.py" kwon -j 10
& $exe -E -s -B -X utf8 -u "$bench/opencv_built_score.py"
& $exe -E -s -B -X utf8 -u "$bench/opencv_built_identity.py" -j 8
& $exe -E -s -B -X utf8 -u "$bench/opencv_built_contexts.py"
& $exe -E -s -B -X utf8 -u "$bench/opencv_built_review.py"
& $exe -E -s -B -X utf8 -u "$bench/opencv_built_targets.py"
```

同一轮次只续跑未完成的文件。要在相同输入上完整重跑，给两个运行命令分别设置全新的 `--label`，再将相应标签传给比较命令的 `--oracle`、`--kwon` 和后续三个复核命令的 `--label`。最后一条双目标对照命令独立运行。实际构建目录在源码树外。用原版 VS Code 打开 `codebuild` 时，只有常规分析模式才会读取编译数据库。本次测试传给 Kwon 的设置为下列值，没有写入用户配置。

```json
{
  "kwon.cpp.sourceOnlyNavigation": false,
  "kwon.cpp.buildDirectory": "%USERPROFILE%/Desktop/kwon/build/opencv-5.1.0/release",
  "kwon.cpp.configuration": "Release"
}
```
