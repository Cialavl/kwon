# mkvoc 的 MSVC 编译产物能支持哪些实时查询

本目录保留历次实验，也包含当前插件实际加载的语义服务。新旧后端的目录和测试入口见 [Kwon 根目录](../README.md)及[版本管理说明](../docs/development.md)。

[Kwon 架构图与流程图](architecture.md)从 `studio.show()` 说明 AST 的来源、F12 的查询顺序，以及编辑器和绑定索引为何会有两组诊断。

[隐式头文件索引审查](implicit_headers.md)记录了 Windows SDK、间接包含、目录顺序和刷新问题。[变量初始化与构造函数跳转](constructor_navigation.md)说明了第 63 课的 F12 行为。

[工作区模块和头文件索引](workspace_index.md)介绍从源码发现模块、构建后更新、目标隔离和验证方法。

[固定源码清单](benchmarks/fixed_sources.md)用于版本核对。[mkui_learn](learn_f12.md)、mkvoc 和 MKUI 只做当前版本的功能验证。

[SQLite 回归库与逐轮比对](f12_history.md)记录历史通过样例、每轮异常和修复标记。后续标准库 F12 全量验证使用 [stl_cycle.py](stl_cycle.py) 的 `run` 和 `merge` 命令。

最新的 [MSVC C++23 标准库 F12 与表达式推导复核](stl_f12_rounds.md)记录了第 25 轮开始的实际查询、候选差异和无可靠参照的位置。另见[第 19 至 24 轮](stl_f12_expressions.md)、[第 9 至 18 轮](stl_f12_followup.md)和[前八轮基线](stl_f12_audit.md)。

[C++23 文法树与编辑器 AST](cppreference/grammar.md)提供 351 个文法入口、定向样例和归档源码对照。可在[本机扩展 0.6.0](../build/mkvoc_type_probe/vscode/kwon-cpp-ifc-0.6.0.vsix)中查看选区的编辑器 AST、原始文法树和宏展开后的文法树。

[cppreference C++23 示例工程](cppreference/README.md)收录了 5,552 份去重源码，保留 VS 工程、构建脚本、Kwon 静态分析脚本和补充语法用例。

[并行项目索引](parallel_index.md)说明了如何指定程序入口和并行度，以及共享头文件、模块分区、循环依赖和增量更新的处理方式。

[多层类型推导与验证](depth_results.md)记录了标准库容器、跨模块源码编辑、64 层模板调用和 lesson01 成员跳转的结果与边界。

已有 [VS Code 本机预览版与验证记录](semantic_results.md)，可尝试 Shift+F12 查找引用、模块导航、语义着色、F12、类型悬停、补全和按需 MSVC 前端检查。[下载本机 VSIX 0.4.0](../build/mkvoc_type_probe/vscode/kwon-cpp-ifc-0.4.0.vsix)

新增的[源码 AST 与 IFC 联合查询](ast_results.md)记录了 `decltype(layout())::View` 的定义定位、未保存编辑的类型查询和跨模块重算，也列出了 C++23 语法覆盖范围及已知限制。

在这份已有构建上，探针可以从模块接口文件（IFC）恢复两个已编译的布局类型。输入新的下标表达式后，它可以查到直接子控件、给出成员候选，并把两个同名控件分别定位到工厂调用处。查询本身无需启动编译器。对于未保存的布局改动，旧 IFC 只能描述上次构建时的树。

## 最有区分度的结果

在 [pages_settings.cpp 第 111 行](%USERPROFILE%/Desktop/mkvoc/code/app/gui/pages/system/settings/pages_settings.cpp#L111) 刚定义完 `rowRoot` 的位置，向探针输入下面这段新表达式。它没有出现在这份 `pages_settings.cpp` 快照里，也没有写回项目。

```cpp
rowRoot["content"_id]["source"_id]["value"_id]
```

结果为左值，`decltype` 是 `Mk::wg2::EllipsisLabel<"value", void, std::tuple<>>&`。工厂调用在 [components_api.ixx 第 91 行](%USERPROFILE%/Desktop/mkvoc/code/app/gui/components/components_api.ixx#L91)。这是按下列步骤得到的。

1. 从 `SettingsPage::root` 的 `decl.field` 记录进入 `type.syntactic` 和 `expr.template-id`，通过 `decl.reference` 找到其他模块的声明。展开模板实参包，从 `FixedString` 的数组值读取 ID。此时不读布局源码，也不查 OBJ。
2. 对这个局部变量，额外扫描当前函数开头到第 111 行的简单 `auto&` 绑定。第 87、104、105、111 行依次给出 `tabs → card → col → rowRoot`。
3. 展开的前八级为 `setTabs → tabGeneral → tabGeneralWrap → generalScroll → tabGeneralCol → pathsCard → pathsCol → rowRoot`。沿直接子项逐级匹配。按 MKUI 的 `widgetRef` 规则把 `ComponentStorage<"rowRoot", voc::ui::PathRow>` 还原为 `voc::ui::PathRow&`。
4. `PathRow` 的下标转发到它自己的 `root`。按这个类的已知转发规则进入另一个 IFC，再走 `content → source → value` 三层。这个转发规则由探针显式实现，未对任意用户函数执行语义求值。

| 输入或分支 | 实测结果 |
|---|---|
| `rowRoot.on` | 从 `PathRow` 直接成员筛出 `onOpen`、`onBrowse`，声明分别在 `components_api.ixx` 第 121、122 行 |
| 同一父级的 `pathsHead` | `voc::ui::SectionTitle&`，调用在 `page.ixx` 第 18 行 |
| `body → content → monitor → summary → facts → heading` | `Mk::wg2::Label<"heading", void>&`，[第 26 行](%USERPROFILE%/Desktop/mkvoc/code/app/gui/windows/main_layout.ixx#L26)，前缀 `.te` 命中 `text`、`textFn`、`textColor` |
| `body → content → monitor → recent → events → head → heading` | 同一个 Label 类型，[第 30 行](%USERPROFILE%/Desktop/mkvoc/code/app/gui/windows/main_layout.ixx#L30) |
| `rowRooX`、跳过 `pathsCol`、从 `summary` 进入 `events`、在 `content` 下输入 `bad` | 分别在第 8、7、5、10 级报告缺失，给出该父级的实际子项，没有返回错误的类型 |
| 继续访问未实现的 `PageBook` 子树 | 返回 `unsupported`，保留未知状态 |

两个 `heading` 的调用位置来自 IFC 中 `BoxSpec` 的子项序列及对应的实参调用记录。分别为 `expr.call[67] → [57]` 和 `expr.call[85] → [78]`。按父类型、父 ID、直接子项顺序和子 ID 匹配，仅在候选唯一时返回位置。记录的是创建控件的调用位置。类和字段的声明位置是另一种跳转目标，未操作 VS 的 F12。

## 标准库模块与非 UI 模板

从 [workflows_api.ixx 第 450 行](%USERPROFILE%/Desktop/mkvoc/code/backend/workflows/workflows_api.ixx#L450) 读出 `Latest` 的实参，从 [tasks.ixx 第 48 行](%USERPROFILE%/Desktop/mkvoc/code/backend/tasks/tasks.ixx#L48) 读出 `poll` 返回类型中的形参。按声明索引替换 `Value` 后得到以下结果。为方便阅读，这里将展开后的 `basic_string` 缩写成 `std::string`。

```cpp
// rvc_speakers_task_.poll()
std::optional<std::pair<
    std::optional<std::expected<voc::RvcModelSpeakerInfo, std::string>>,
    std::exception_ptr>>
```

`App` 的 9 个 `Latest<T>` 字段都完成了同一模式的替换。只有上面这个实例与选取的 `conversion.obj` 做了独立签名核对。DUMPBIN 输出第 3085 行的完整返回类型、所属特化和方法名，去掉访问修饰符和 `class` 等拼写差异后与推导一致。完整拼写见 [evidence.json](./evidence.json) 的 `comparison`。

## 覆盖范围和耗时

输入来自独立构建树 `mkvoc/build/voc-ninja` 的副本。三个翻译单元分别引用 84、53、28 个模块，去重后 85 份 IFC 0.44。全部通过内嵌 SHA-256 校验，类型和调用读取涉及 40 个模块。另核对了 7 份项目接口源码、6 份同版本 MKUI 接口源码的文件摘要。MKUI 源码使用上次保留的 SDK 副本，其中 `layout.cppm` 与当前开发目录的版本不同。未重新编译，未运行 voc 或项目测试，未写入 VS 输出树。

- 85 份 IFC 共含 5,104 条字段记录、6,458 条模板记录、33,230 条模板 ID 表达式、14,119 条调用记录。记录数包含标准库和依赖，不能换算成整个项目的解析成功率。
- 主窗口树有 40 个节点，设置页有 179 个节点，均含根。16 个 `PathRow` 转发又提供 112 个可访问的子节点，按出现位置计数。没有继续展开所有自定义组件。主窗口的 `main_ui::View` 别名与 `MainWindow::window` 解码出的类型树一致。
- 在 OBJ 的解码签名中，`pathsCol` 完整存储子树在 `settings.symbols` 第 24815 行起出现 176 次，`monitor` 子树在 `main.symbols` 第 42814 行起出现 30 次。主窗口和设置页还分别有 4,338、2,270 条以 `??@` 开头的符号。针对这些记录，DUMPBIN 只显示散列形式，不能依靠它恢复完整长签名。
- 11 个 UI 定向检查包括 6 个正例、4 个错误路径、1 个未支持分支。两个正例是同一条 11 层路径的局部和完整写法。只选了 3 份 OBJ 进行比对，没有对整个仓库或 VS 索引器计算准确率。

本机一次新进程中读入并校验 IFC 为 62.85 ms，生成局部索引约 37.58 ms，共 100.44 ms。计时不含 Python 启动，系统文件缓存未清空。另行扫描三份已有 DUMPBIN 文本约 1.83 s，不进入查询路径。

| 预热后的进程内操作 | 次数 | P50 | P95 |
|---|---:|---:|---:|
| 解析整条 11 层表达式并查树 | 10,000 | 7.9 µs | 13.9 µs |
| 混合查询，含补全和错误路径 | 10,000 | 8.4 µs | 14.9 µs |
| 重扫前 111 行内的指定局部绑定并查 11 层 | 10,000 | 31.8 µs | 56.1 µs |
| 在已加载的 IFC 中查找字段、方法并重做模板替换 | 2,000 | 294.7 µs | 463.0 µs |

各项预热 200 次，重复处理固定用例。没有测编辑器通信、文件变动后的增量更新、界面显示或整仓索引。可行的下一步是让常驻进程使用已构建的 IFC 索引，在编辑器内单独维护当前文件的局部绑定。当用户修改布局、模板定义或模块导出时，应标明快照过期。这里没有实现通用重载决议、约束检查、任意 `constexpr` 执行、完整 AST 或 VS Code 插件。

## 在当前工作区复查

使用 [experiment.py](./experiment.py) 查询保存的快照。默认查询仅读 IFC，`--settings-local` 额外读取 `pages_settings.cpp` 快照，固定在第 112 行之前的上下文。`members` 表示前缀匹配到的直接成员，`type` 仍表示点号左侧对象。对容器可能只返回简写，见 `complete_type`。

```powershell
Set-Location -LiteralPath '%USERPROFILE%\Desktop\kwon\mkvoc_type_probe'
$pythonExe = 'C:\No_Install_Apps\python\.pixi\envs\default\python.exe'
& $pythonExe -E -s -B -X utf8 .\experiment.py --settings-local --query 'rowRoot["content"_id]["source"_id]["value"_id]'
& $pythonExe -E -s -B -X utf8 .\experiment.py --query 'window["body"_id]["content"_id]["monitor"_id]["summary"_id]["facts"_id]["heading"_id].te'
& $pythonExe -E -s -B -X utf8 .\experiment.py --query 'rvc_speakers_task_.poll()'
```

[ifc_types.py](./ifc_types.py) 解码 IFC，复用同工作区 `mkui_type_probe/ifc_reader.py` 的分区读取器。[lookup.py](./lookup.py) 构造局部树并实现查询。[快照清单](../build/mkvoc_type_probe/inputs.json) 记录原始路径、摘要和模块依赖。`snapshot.py` 只供首次复制，已有快照无需再次执行。三份 `.symbols` 是在副本上用 MSVC 14.52.37025 的 `dumpbin.exe /nologo /symbols` 导出的文本。`--verify` 使用这些文本与 `mkui_type_probe/sdk` 复查定向用例，并以当次计时刷新证据文件。
