# Glaze C++23 跨文件盲测和 MKUI 跳转修复

**未达到 98%。** 以 Glaze 项目内的跨文件 F12 为指标，Kwon 命中 1,478/3,500（42.23%）。其中指向函数模板的 979 个位置命中 279 个（28.50%）。这次没有针对 Glaze 调整 Kwon 的推导或匹配规则。

## 样本和版本

- [Glaze v9.1.0](https://github.com/stephenberry/glaze/tree/43b175e7446862b84ed07b2e5f5138433777680e) 使用 C++23 编译期反射。固定提交 `43b175e7446862b84ed07b2e5f5138433777680e`，下载归档的本机 SHA-256 为 `3216baf5b14874a3a833216f5d1a6e55c6eb09c70fc453c012a6b0217de06682`。公开头文件共 259 个、127,116 行。
- 在查询 Kwon 前选取 9 个上游入口，共 6,866 行。覆盖 reflection、json_reflection_test、tuple_test、key_transformers_test 目录以及 generic_test、indexed_rename_key_test 和 non_aggregate_reflection_test。最后一个入口的主要内容受 GLZ_REFLECTION26 控制，C++23 下没有来自该源文件本身的计分点。未启用 C++26，排除标准库和随附的 UT 测试框架。
- MSVC 14.53.36930 以 `/std:c++23 /Zs /FR /Zc:preprocessor` 检查，Clang 23.1.7 以 `-std=c++23 -fsyntax-only -Xclang -ast-dump` 检查。两者均通过 9/9。没有链接或运行 Glaze 程序。
- [输入锁定清单](../build/glaze23/manifest.json)记录 Kwon 0.4.0、cxx-frontend 1.1.27 和后端指纹 `ff25867af69e14038a299d33dad50013e48c647172b5b24a877a9728cc6fff24`，与上轮 cpp-reflection 一致。参考表 SHA-256 为 `6f67d22563e8c7b5f9504d79e062cf38d90456c2acd140f631c9be44e85e9540`。
- 后端一次打开涉及参考位置的 113 个文档，共 65,476 行。主分数覆盖其中 112 个文件。每个位置只查一次，要求文件、行、UTF-16 列完全一致并且只返回一个结果。相同位置被多个翻译单元或模板实例使用时去重。多目标、漏跳和错跳都计失败。主分数按位置加权，不能推广为完整语言支持率。

## 跨文件 F12

| 参考范围 | 命中 | 漏跳 | 目标不同 | 多目标 | 一致率 |
|---|---:|---:|---:|---:|---:|
| Clang 唯一目标 | 1,478/3,500 | 1,911 | 104 | 7 | 42.23% |
| 头文件中的使用点 | 1,227/2,851 | 1,534 | 83 | 7 | 43.04% |
| 测试源文件中的使用点 | 251/649 | 377 | 21 | 0 | 38.67% |
| 指向函数模板 | 279/979 | 646 | 47 | 7 | 28.50% |
| 其中直接跟随左括号的调用 | 239/799 | 523 | 31 | 6 | 29.91% |
| 指向变量模板 | 143/176 | 33 | 0 | 0 | 81.25% |

Clang 采集 DeclRefExpr 和 MemberExpr，3,550 个不同跨文件位置中有 50 个存在多个目标，单列为歧义。模板组以目标坐标上的 FunctionTemplateDecl、VarTemplateDecl 分类。各子集之间有交集。两次盲测返回值逐项相同。[原始参考](../build/glaze23/reference.json) · [后端结果](../build/glaze23/blind-stats.json) · [逐项返回](../build/glaze23/blind-hits.json) · [重复运行](../build/glaze23/repeat-hits.json)

### VS Code 实测

隔离的 VS Code 1.150.0 宿主加载 113 个文档，执行 3,558 次定义查询和 799 次悬停查询。全部定义结果与后端逐项一致，包括空结果、错误位置及多目标。主分数同为 1,478/3,500（42.23%）。悬停有 759 个空结果，40 个位置给出文本，均未提供推导出的结果类型。另 50 个歧义位置只保留参考记录，没有发出定义请求。

批量宿主测试约 25 分钟，后端直接加载和查询约 17 秒。两者包括的操作不同，不能据此换算单次交互延迟。[宿主统计](../build/glaze23/host-stats.json) · [原始查询记录](../build/glaze23/host.json) · [宿主用例](host_tests/glaze23.js)

### MSVC 交叉核对

9 份 MSVC 浏览文件均触发原读取器的 `unbalanced SBR file`。无法把完整的 MSVC 浏览数据纳入主分数，因此这次主分数等于 Clang 独立分数。这个限制来自浏览记录读取环节，不能用来判定 MSVC 语义解析失败。

[补充读取器](modern_glaze_sbr.py)只保留显式出现文件和行记录、已闭合且两端的同名标识符各自唯一的引用，退出子文件后不猜测上层坐标。共得到 113 个 MSVC 目标，命中 97 个（85.84%）。其中两前端一致的 55 处命中 39 处（70.91%），另有 58 处仅 MSVC 给出目标。补充合并去重后为 1,536/3,558（43.17%）。覆盖有限，与上轮完整的双前端结果不宜直接比较。

## 返回类型推导

另取无显式模板实参的 799 个位置，Clang 采集到 761 处直接调用结果。仅比较能唯一确定且直接写为内置标量或 void 的 281 处，排除了依赖类型、别名拼写差异和引用结果等。调用当前 Kwon 的表达式推导接口，**成功给出可比较返回类型的数量为 0/281**。其中非 void 有 174 处。

- 198 处在当前语法树的对应坐标没有匹配到所需调用节点，可能涉及语法恢复、预处理或调用识别。
- 83 处找到调用节点，但推导接口返回 Unsupported。没有获得可用类型，不能将这些位置解释成推导出了 281 个错误类型。
- 例如 [base64.hpp 第 76 行](../build/glaze23/glaze-43b175e7446862b84ed07b2e5f5138433777680e/include/glaze/base64/base64.hpp#L76) 调用了 [buffer_traits.hpp 的 ensure_space](../build/glaze23/glaze-43b175e7446862b84ed07b2e5f5138433777680e/include/glaze/core/buffer_traits.hpp#L263)。Clang 给出 bool，当前 Kwon 未在此处匹配到调用节点。

[返回类型采集和对照](modern_glaze_types.py) · [逐项类型记录](../build/glaze23/types.json) · [后端悬停记录](../build/glaze23/hover.json)

## 问题分布

[漏跳初查](../build/glaze23/failed-site-audit.json)显示，1,911 个漏跳中有 1,797 个既能在引用文件的头文件集合中看到目标文件，索引里也存在预期位置的同名声明。其余 103 处有目标头文件但缺少对应声明符号，11 处未看到目标头文件。可见性只用于定位排查范围，不能单独证明具体根因。JSON 读取、JSON 写入、BEVE 读取头文件分别占 568、222、207 个漏跳。建议优先排查这些文件内的调用节点、限定名、成员查找和重载筛选。

## 截图中的 EngineCore 跳转

截图位置是 `modules/engine.cppm` 第 95 行。原版要求实现文件已经打开或和接口在同一目录。当前通用模块查找还会读取包含当前文件的 CMakeLists.txt 中列出的项目内相对路径，按模块归属和函数签名核对候选。不执行 CMake，不递归搜索整个工作区。动态生成的文件列表或纯变量路径仍可能无法发现。

在 MKUI 原始源码隔离副本中，两个独立 VS Code 1.150.0 宿主分别只打开声明或实现。getWindow、quit、run 三个方法双向 6/6 命中，目标文件在发起查询时均为关闭状态。[声明到实现](../build/mkui_type_probe/navigation/host-0.json) · [实现到声明](../build/mkui_type_probe/navigation/host-1.json)

修复后指纹为 `20d546a98c895dae08d259c0f10089a56ac214ceb920308c4032781678b9f18c`，与盲测指纹的差异仅有 cpp_navigation.py。[复查 Glaze 的全部后端跳转](../build/glaze23/module_paths-stats.json)与盲测逐项一致。可以在 mkvoc_type_probe 目录下复用已冻结的参考表执行新的单版本对照。

```powershell
& 'C:\No_Install_Apps\python\.pixi\envs\default\python.exe' -E -s -B -X utf8 .\modern_glaze_score.py replay
```
