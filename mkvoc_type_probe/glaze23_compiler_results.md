# Glaze 9.1.0 跨文件 F12 与调用结果类型复测

**整体 F12 一致率 3,498/3,500（99.94286%），达到 99.9%。** 281 个简单返回类型在 Kwon 类型接口和 VS Code 悬停中均为 281/281。单看函数模板跳转为 978/979（99.89785%），按未四舍五入的值仍低于目标。

## 结果与边界

| 指标 | [原版本](glaze23_results.md) | 接入编译器索引后 | 一致率 |
|---|---:|---:|---:|
| 跨文件 F12 主指标 | 1,478/3,500 | 3,498/3,500 | 99.94286% |
| 头文件中的引用 | 1,227/2,851 | 2,849/2,851 | 99.92985% |
| 测试源文件中的引用 | 251/649 | 649/649 | 100% |
| 函数模板 | 279/979 | 978/979 | 99.89785% |
| 其中无显式模板实参的直接调用 | 239/799 | 798/799 | 99.87484% |
| 变量模板 | 143/176 | 176/176 | 100% |
| Clang 唯一简单返回类型 | 0/281 | 281/281 | 100% |
| 可独立读取的 MSVC 参考 | 97/113 | 113/113 | 100% |
| 补充合并去重 F12 | 1,536/3,558 | 3,556/3,558 | 99.94379% |

Kwon 从编译数据库重新启动本机 Clang，读取已实例化的引用、实参转换和调用表达式类型。索引生成器只读取编译配置、项目源码、工具链和自己的缓存，评分程序使用上轮冻结的[引用](../build/glaze23/reference.json)和[类型样本](../build/glaze23/types.json)。两端使用同一 Clang 编译器，因此主分数衡量的是语义信息提取、映射和编辑器交付的一致性。它不能证明自研前端单独具备同等推导能力，也不能外推到 C++23 标准库模块或任意 MSVC 项目。

沿用原来的 9 个翻译单元、113 个索引文档、跨文件项目内目标、唯一返回、UTF-16 行列完全匹配和多目标算失败的规则。MSVC 的 9 份 SBR 仍有未闭合记录。可核对的 113 个 MSVC 位置中，55 个也有 Clang 同目标证据，另 58 个只有 MSVC 提供参考。该小样本无法替代更大范围的独立验证。

## 两个未唯一命中的位置

- [seek.hpp 第 112 行](../build/glaze23/glaze-43b175e7446862b84ed07b2e5f5138433777680e/include/glaze/core/seek.hpp#L112) 的 `seek_op<…>::op` 会随类型实例化。不同翻译单元得到 6 个实际目标。只看跨文件引用会保留 `generic.hpp:140`，其余 5 个目标在本文件。Kwon 展示所有可能目标。
- [generic.hpp 第 38 行](../build/glaze23/glaze-43b175e7446862b84ed07b2e5f5138433777680e/include/glaze/json/generic.hpp#L38) 中的 `value` 同时有函数定义形参和前置声明形参两个来源。冻结的跨文件参考只保留 `generic_fwd.hpp:352`。Kwon 同时返回本文件第 35 行的形参。

三个头文件重载位置在不同翻译单元中分别命中直接接收 char 和先转成 uint8_t 的函数。当候选的调用结果和实参类型一致且只有一个无数值转换的目标时，编辑器优先提供这个目标。其余不能消歧的位置保留多个候选。

## 实现与使用

- [生成器](cpp_clang_build.py)仅从本地可信项目的 compile_commands.json 读取支持的参数，不执行数据库中的构建命令。使用 `-fsyntax-only`，不链接或运行项目。第一次建立索引需要前端解析时间，后续可复用未变更的翻译单元。
- [语义读取器](cpp_clang_ast.py)与[索引查询](cpp_clang_index.py)独立于评分器。已建立索引的项目优先使用具体编译器证据。编辑文件会使相关证据失效，用临时文件系统覆盖层重新分析，未保存源码不写回原文件。后台更新期间使用原有源码分析。首次加载和复杂模板的重分析都需要时间。
- 现有 MSVC 命名模块与 IFC 路径继续保留。本次类型复测在冻结的同一批调用坐标查询 Kwon 公开类型接口，并由 VS Code 悬停交叉核对，覆盖 bool、void、char、double、int。旧版的内部 Flow 路径仍受快速 AST 不完整的限制。
- 此项目已建立索引。对其他可信的普通 C++ 项目，需单独指定其编译数据库。数据库的项目目录应覆盖参与分析的源码和头文件。部分编译参数、生成的代码、外部依赖与宏展开位置可能无法覆盖。

```powershell
& 'C:\No_Install_Apps\python\.pixi\envs\default\python.exe' -E -s -B -X utf8 '%USERPROFILE%\Desktop\kwon\mkvoc_type_probe\cpp_clang_build.py' '%USERPROFILE%\Desktop\kwon\build\glaze23\compile_commands.json'
```

## 复核

两轮后端测量的每一个返回位置都相同。VS Code 1.150.0 隔离宿主在已建立索引后执行 3,558 次定义查询和 799 次悬停，约 40.4 秒，定义结果与后端逐项相同。该时长包含加载文档，不含首次建立编译器索引。另有未打开的头文件、中文与非 BMP 字符、连续未保存修改、关闭后恢复的[定向用例](compiler_index_verify.py)。

- [第一轮结果](../build/glaze23/semantic1-stats.json) · [第二轮结果](../build/glaze23/semantic_repeat-stats.json) · [类型逐项结果](../build/glaze23/compiler-types.json)
- [VS Code 统计](../build/glaze23/host-compiler-stats.json) · [VS Code 原始返回](../build/glaze23/host-compiler.json)
- MKUI 在对端文件关闭时，getWindow、quit、run 的[声明到实现](../build/mkui_type_probe/navigation/host-0.json)和[实现到声明](../build/mkui_type_probe/navigation/host-1.json)均通过。quit 对应 engine.cppm 第 94 行和 window_registry.cpp 第 247 行。

后端文件指纹 `1907b189915d7429f7ea0a35b8a868ec12a928b437faa38ac011489fc908b685`，冻结参考 SHA-256 为 `6f67d22563e8c7b5f9504d79e062cf38d90456c2acd140f631c9be44e85e9540`。
