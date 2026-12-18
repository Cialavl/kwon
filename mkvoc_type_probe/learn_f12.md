# mkui_learn 的 F12 功能验证

在 Kwon 仓库根目录运行 [learn_f12.py](learn_f12.py)。脚本使用现有解析后端、MKUI SDK、标准库 IFC 和源文件，生成的快照及报告都在 `build/mkvoc_type_probe` 下。不会重编或运行课程程序。

```powershell
$pythonExe = 'C:/No_Install_Apps/python/.pixi/envs/default/python.exe'
$run = 'learn-' + (Get-Date -Format 'yyyyMMdd-HHmmss')
& $pythonExe -E -s -B -X utf8 mkvoc_type_probe/learn_f12.py $run
```

当前项目为 `%USERPROFILE%/Desktop/mkui_learn`。默认用仓库的同级目录，也能传 `--project`。脚本按内容哈希保存 `samples/lesson*/` 下的 .cpp 和 .cppm 文件、已安装的 MKUI 模块接口和 IFC。每课有独立的模块目录，切换目录前关闭所有翻译单元。第 46 和 47 课的同名模块必须解析到各自的文件。报告写入 `build/mkvoc_type_probe/functional/<suite>/<run>/`。每次用新轮次名，保留输入清单、后端摘要、覆盖统计和逐点明细。`--suite` 只决定报告分组，不导入或合并 SQLite。

## 扩展课程集

第 48 至 63 课加入后，以独立的 `mkui-learn-expanded` 保存 64 课和 126 个文件的快照。为每次测量使用新的轮次名。原来的 `mkui-learn` 历史仍保留。

```powershell
& $pythonExe -E -s -B -X utf8 mkvoc_type_probe/learn_f12.py $run --suite mkui-learn-expanded
```

`exact` 表示与测试给出的预期完全一致。有落点但缺少独立预期的查询仍保留为待核实，不能据此认定正确。第 63 课还要使用[工作区验证](workspace_index.md)检查原始目录结构、未打开的接口和真实构建映射。

## 当前报告

查看 `coverage.json`、`inputs.json`、`queries.csv` 和 `files.csv`。源码或后端在扫描时变化会中止报告。退出码 0 仍可能有待核实项，需看状态分布。变量定义处隐含的构造函数调用不在普通引用扫描范围，见[第 63 课检查](constructor_navigation.md)。

## 历史记录（旧流程，保留备查）

- [逐点报告](../build/mkvoc_type_probe/f12-history/reports/mkui-learn/learn13/queries.csv)列出每个符号、预期位置、实际候选和分类。坐标从 1 开始，列按 UTF-16 计。
- [逐文件统计](../build/mkvoc_type_probe/f12-history/reports/mkui-learn/learn13/files.csv)列出各课的 AST 诊断和跳转数量。
- 第 6 轮另导出了[116 处无落点](../build/mkvoc_type_probe/f12-history/reports/mkui-learn/learn06/missing.csv)和[404 处待核实](../build/mkvoc_type_probe/f12-history/reports/mkui-learn/learn06/unconfirmed.csv)，附原项目路径与源码行。后续轮次可在 `queries.csv` 按 `status` 过滤。
- [VS Code 宿主检查](host_tests/learn.js)在同一工作区打开第 46、47 课的副本，核对定义提供器的返回值和 F12 的实际落点。隔离宿主中的 [0.7.5](../build/mkui_type_probe/learn-editor/report-0.7.5.json) 和 [0.7.7](../build/mkui_type_probe/learn-editor/report-0.7.7.json) 各通过 35 项，覆盖模板、字段、重载、多实例，以及在未保存的缓冲区中新增、改错和恢复控件 ID。
- [历史比对](../build/mkvoc_type_probe/f12-history/reports/mkui-learn/history.csv)与标准库共用 [SQLite 数据库](../build/mkvoc_type_probe/f12-history/verified.sqlite3)，样例集单独命名为 `mkui-learn`。当时的报告按轮次保存，新测量不再与这些坐标比较。

脚本通过 Kwon 的 `Project.request` 发送定义查询。沿用项目扫描器的标识符规则，跳过声明自身、函数定义名和预处理指令，整条模块名算一次查询。接口签名、限定名、独立且唯一的源码声明提供预期目标。没有独立参照的结果分成 `missing` 和 `unconfirmed`。只要目标错行、原地返回、缺失预期目标、出现异常或漏测已验证样例，就不能通过回归检查。退出码 0 表示这些检查通过，仍需查看覆盖报告中待核实和缺失的数量。

| 轮次 | 已核实一致 | 有落点待核实 | 无落点 | AST 诊断 |
|---|---:|---:|---:|---:|
| learn01 | 787 | 519 | 502 | 0 |
| learn02 | 1,257 | 401 | 150 | 0 |
| learn03 | 1,276 | 402 | 130 | 0 |
| learn04 | 1,276 | 402 | 130 | 0 |
| learn05 | 1,288 | 404 | 116 | 0 |
| learn06 | 1,288 | 404 | 116 | 0 |
| learn07 | 1,288 | 404 | 116 | 0 |
| learn08 | 1,288 | 404 | 116 | 0 |
| learn09 | 1,288 | 408 | 112 | 0 |
| learn10 | 1,288 | 520 | 0 | 0 |
| learn11 | 1,808 | 0 | 0 | 0 |
| learn12 | 1,808 | 0 | 0 | 0 |
| learn13 | 1,808 | 0 | 0 | 0 |

[第 12 轮](../build/mkvoc_type_probe/f12-history/reports/mkui-learn/learn12/summary.json)使用第 29 轮标准库索引重放 48 课的 66 个文件，已合并的 1,808 个位置全部匹配，历史通过样例无变化。

[第 13 轮](../build/mkvoc_type_probe/f12-history/reports/mkui-learn/learn13/summary.json)同步到第 30 轮标准库索引。与第 6 轮按文件、位置和符号核对，原有的 1,288 个落点全部保持一致。[520 处修复明细](../build/mkvoc_type_probe/f12-history/reports/mkui-learn/learn13/resolved-520.csv)列出此前的 116 处漏跳和 404 处待核实结果、当前预期和实际目标。

## 模板实例与参照

第 11 轮的 1,808 个查询均通过，新增 520 个已核验位置已合并到 SQLite。[课程声明复核](learn_review.py)从已审阅的 SDK 签名、局部声明和各课调用关系独立生成预期。编辑器不读取该文件或测试答案。第 43 课的计数是 `std::int64_t`，`to_string` 应选中 `long long`。第 47 课 `job.start()` 的三个业务对象都要返回，少一个或多一个均计为失败。

[源码补充解析](cpp_module_events.py)只处理普通工作区中未解析或有歧义的限定名、成员和捕获。它利用同目录接口、调用方、打开的缓冲区和可用 SDK 分区，按依赖顺序在内存中提供给 libclang，使用已有的 MSVC 标准库预编译头。编译器引用事件必须精确对应两端的源码标识符。第一次按需解析需要额外时间，同一份源码的后续请求复用结果。模块按顺序投影到同一翻译单元，不能完全复现模块可见性。循环、重名、无法解析的依赖、预处理指令和较大目录会限制此路径。该测试只覆盖这批课程的具体用法。

## 未打开的模块接口

前 6 轮的脚本预先提供了各课的接口文件列表。这掩盖了普通工作区首次打开 `main.cpp` 时找不到 `WorkbenchWindow` 的问题。从第 7 轮开始，脚本只打开当前文档，由编辑器后端自己发现接口。已索引工程沿用编译数据库。普通未索引的源文件从同目录的接口声明解析模块名，依次加载所需依赖，按源目录隔离同名模块。

第 47 课 `main.cpp` 第 5 行应跳到本课 `workbench.cppm` 第 33 行第 14 列。第 46 课同名别名在第 20 行。宿主测试还会在两份接口已打开时创建第三个只有入口文件的副本，先确认不会跨目录跳转，再生成和移动接口声明，检查新落点。

在仓库根目录单独运行以下命令，检查同一会话中接口新建、改名、未保存修改、IFC 生成、写入中断和重新发布等情况。脚本仅写入临时副本。[13 项结果](../build/mkvoc_type_probe/learn-f12/refresh.json)均通过。

```powershell
& 'C:/No_Install_Apps/python/.pixi/envs/default/python.exe' -E -s -B -X utf8 mkvoc_type_probe/learn_refresh.py
```

后端在下一次定义或实现查询时检查源目录、已配置 SDK 的 IFC 和对应源码。旧进程需要执行一次 `Developer: Reload Window` 载入后端修改。以后同一会话中的文件更新不需要重新加载窗口。

48 课共 66 个文件，1,808 个查询。第 6 轮剩下的 116 处包括 30 处 `onClick` 和 24 处 `text`。直接求值在通过 `std::apply` 返回新模板类型的工厂函数中曾中断。这类查询现在可使用实例化后的引用事件。

课程已改用 `Mk::Window<Demo>`。原来的离线 IFC 快照中有 12 个模块分区和当前源码哈希不同，`engine()` 和 `run()` 仍指向第 43、95 行。现在按 SDK 目录寻找已安装的 IFC，逐分区核对原始源码。当前版本中这两个声明位于 `engine.cppm` 第 34、82 行。命名空间按限定名查找。字符串字面量会排除首参要求文件指针或可修改输出流的重载。
