# OpenCV 5.1.0 的构建范围与 Kwon 0.9.1 导航复查

## 这次构建实际覆盖了哪些文件

沿用 [上次构建](opencv_built.md) 的 MSVC x64 Release 动态库、测试和性能测试目标，未重新生成工程、重编 OpenCV 或运行其程序。工作区是 [codebuild](../../codebuild)，输入提交为 `e4f78fbcf1a773fbed69e14500e8b734963eb585`。语料仍为 2,701 个项目自身 C++ 文件。文件是否进入本次构建由编译命令、Ninja 已完成记录、输出文件以及本轮 MSVC 输出的包含记录联合确认。

| 文件分类 | 文件数 | 依据 |
| --- | ---: | --- |
| 直接编译 | 1,141 | 有实际执行的项目内 C++ 编译命令 |
| 通过包含进入 | 584 | 541 个 `.hpp` 和 43 个 `.h` |
| 未见于本次构建 | 976 | 540 个 `.cpp`、308 个 `.hpp`、127 个 `.h` 和 1 个 `.inc` |

扫描了涉及项目源码的 1,168 个编译单元，分属 52 个目标。包含 1,142 条项目源码命令、25 条生成源码命令和 1 条包含项目头文件的第三方源文件命令。后二者只提供包含上下文。1,141 个直接编译文件中，`apps/version/opencv_version.cpp` 有两个目标。MSVC 日志共证实 61,555 对编译单元与文件的关系。

## 代码状态

[逐文件清单](../../build/opencv-5.1.0/f12/activity-files.csv) · [逐行范围](../../build/opencv-5.1.0/f12/activity-lines.csv) · [汇总](../../build/opencv-5.1.0/f12/activity-summary.json) · [按编译单元存储的 SQLite](../../build/opencv-5.1.0/f12/activity-guarded.sqlite3)

下表统计上次冻结的 2,379,184 个标识符和头文件查询位置。逐行范围表使用从 1 开始、包含首尾的源码行号。数据库的跳过区间从 0 开始，不含末尾。生效指通过预处理，不能据此推断函数会被调用、模板已实例化或代码被链接进最终二进制。

| 标记 | 位置数 | 含义 |
| --- | ---: | --- |
| enabled | 1,461,290 | 在观察到的文件上下文中都未被预处理跳过 |
| disabled | 320,626 | 在观察到的文件上下文中都被预处理排除 |
| varies | 10,790 | 依赖目标、包含者或同一文件的不同展开 |
| control | 11,505 | 条件指令及其续行，单列 |
| outside | 574,973 | 所在文件未进入本次构建 |

该判定有明确边界。MSVC 成功编译及其包含日志能确认输入，具体行范围由 libclang 使用本机工具链和实际命令参数重放。它与 MSVC 在内建宏和扩展行为上可能有差异。两处额外包含只在重放时出现，涉及 `test_logtagconfigparser.cpp`、`test_logtagmanager.cpp` 对两个实现文件的包含，未当作 MSVC 新增的包含证据。两个实现文件自身均有独立的编译记录。Ninja 的头文件记录有本地化前缀问题，所以本轮保留并读取原始 [构建日志](../../build/opencv-5.1.0/build.log)。

第一轮解析 1,168 个编译单元，前端报错的单元为 0。重复包含的普通头文件使用编译器的保护判断。对未确认有保护的 271 对记录追加分析，涉及 138 个编译单元。按每次包含的源位置分别归并跳过区间，防止一条路径的排除覆盖另一条路径的启用。相对旧版无错误、具有唯一命令的主文件，未发现原有有效引用被反判为排除或已跳过位置被反判为启用。

## 旧问题的范围与新版 F12

[原问题与构建状态对照](../../build/opencv-5.1.0/f12/activity-review.csv) · [按真实上下文复查](../../build/opencv-5.1.0/f12/activity-verified.csv) · [复查原始结果](../../build/opencv-5.1.0/f12/activity-replay.json)

上轮 1,756 个待查位置中，465 处所在文件未进入本次构建。另有 1,278 处在观察到的上下文中都生效，11 处随目标变化，2 处在控制指令内。原来的 87 个无结果位置分成 60 处未参与、14 处生效、11 处有目标差异和 2 处条件指令。

重查构建内 1,291 个位置，共执行 2,199 次 F12 查询。对前次已证实的双配置宏使用两种实际包含者，其余头文件选择一个有记录的项目内包含者。查询使用正常 Kwon 后端，测试参照只用于核对。原始 1,756 处清单和累计回归库均未改写。

| 复查结果 | 唯一位置 | 含多环境的请求数 |
| --- | ---: | ---: |
| 落点与对应配置的参考坐标一致 | 1,270 | 2,178 |
| `cv::flann` 命名空间的另一段声明，符号标识一致 | 10 | 10 |
| 仅在 `opencv_version` 生效，未指定目标时标注目标 | 11 | 11 |

在同一会话内反复切换目标，11 处条件引用在 `opencv_version` 均返回有效目标，切到 `opencv_version_win32` 均排除，再次切换后正常恢复。另验证了强制包含、源文件内宏取消定义、未保存内容、配置刷新、关闭来源文件及非活动着色标记。见 [后端检查日志](../../build/opencv-5.1.0/activity-switch.log)。

这次对所有位置判定了构建状态，对历史问题作定向 F12 复测。没有重新测量整库的 F12 正确率。未构建的 465 处仍留在问题清单里。

## 在 VS Code 中查看

使用 [Kwon 0.9.1](../../build/mkvoc_type_probe/vscode/kwon-cpp-ifc-0.9.1.vsix) 打开源码目录。在 C++ 文件右键选择 **Kwon: 查看当前行的构建状态**。以 [opencv_version.cpp 第 60 行](../../codebuild/apps/version/opencv_version.cpp#L60) 为例，该行只在 `opencv_version` 目标中生效。[隔离的原版 VS Code 宿主结果](../../build/opencv-5.1.0/f12/activity-host.json) 包含 6 项状态检查和实际定义接口的落点。

编辑器不读取测试库，使用当前编译命令、来源文件和未保存的编辑内容。独立打开头文件时，缺少确定的包含者、存在不能消解的重复展开或依赖缺失时会显示无法确认。可以从实际源文件通过 F12 进入。启用 `kwon.cpp.sourceOnlyNavigation` 后，F12 仍遵循纯源码模式。查看构建状态的命令使用常规构建分析。

## 复现脚本

在 Kwon 根目录使用 MSVC 14.52 的 x64 Developer PowerShell。保留既有源码、Release 产物、完整日志和上次的固定 F12 输入。脚本只分析已有文件。

```powershell
$exe = 'C:/No_Install_Apps/python/.pixi/envs/default/python.exe'
$bench = './mkvoc_type_probe/benchmarks'
foreach ($script in @('opencv_build_scope','opencv_scope_repeated','opencv_scope_summary','opencv_activity_replay','opencv_scope_identity','opencv_activity_check')) {
    & $exe -E -s -B -X utf8 -u "$bench/$script.py"
    if ($LASTEXITCODE -ne 0) { throw $script }
}
```

[构建范围](opencv_build_scope.py) · [多次包含](opencv_scope_repeated.py) · [汇总](opencv_scope_summary.py) · [F12 复查](opencv_activity_replay.py) · [符号身份](opencv_scope_identity.py) · [会话切换](opencv_activity_check.py) · [隔离宿主](../host_tests/activity.js)
