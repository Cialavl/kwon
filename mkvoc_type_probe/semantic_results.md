# Kwon C++ AST / IFC 0.4.0 本地预览版

[VSIX 安装包](../build/mkvoc_type_probe/vscode/kwon-cpp-ifc-0.4.0.vsix) · [扩展宿主记录](../build/mkvoc_type_probe/vscode/host_results.json) · [符号验证记录](../build/mkvoc_type_probe/vscode/semantic_results.json) · [重载与着色记录](../build/mkvoc_type_probe/vscode/advanced_results.json) · [模板、转换与环境对照](../build/mkvoc_type_probe/vscode/resolution_results.json)

## 0.4.0 的引用与模块导航

[cpp_navigation.py](cpp_navigation.py) 按声明位置筛选同名标识符。两次查询从 `app` 的声明或使用处开始，都定位到 [main.cpp 第 50 和 51 行](../build/mkvoc_type_probe/entry/main.cpp#L50)。内层添加同名局部变量后两组引用保持独立。`app.run()` 的方法声明位于 [application.ixx 第 13 行](../build/mkvoc_type_probe/entry/application.ixx#L13)。

从该声明再按 F12 会进入 [application.cpp 第 18 行](../build/mkvoc_type_probe/entry/application.cpp#L18) 的 `App::run()`，在实现上按 F12 可回到声明。Shift+F12 从任一处都能找到声明、实现和调用。[隔离宿主验证](../build/mkvoc_type_probe/vscode/navigation_results.json) 覆盖实现文件未打开、已打开、未保存移行和未保存改名四种情况。实现副本放在 `entry/application.cpp`，无需列入预加载清单。

[函数匹配](cpp_functions.py) 按模板层级和位置对齐参数，保留类特化实参、参数包、约束、依赖返回类型和 cv/ref 限定。支持同一命名模块的不同分区，以及两个直接导入关联的模块里同属 `extern "C++"` 的声明与实现。可展开作用域内无歧义的简单别名，复杂依赖类型和约束的语义等价性仍未完全判定。

[定向用例](navigation_verify.py) 覆盖模板签名双向跳转和不同模块的同名重载。隔离宿主在内存里拆分 `Latest<Value>::submit<Work>` 的声明与实现，两层参数改名后仍能双向定位，形参改成右值引用后不再匹配。函数和类型查询现在都会沿导入接口的 `using namespace` 查找。lesson01 的两处 `setSizeOverrides` 都跳到 SDK 的 `widget.cppm` 第 366 行第 13 列。

普通 C++ 翻译单元的头文件索引和 LLVM 对照数据见 [Abseil C++17 跳转报告](cpp17_results.md)。

### 模块中导出的枚举

[隔离宿主记录](../build/mkvoc_type_probe/vscode/enum_navigation.json) 验证了 `desktop_state.ixx` 第 30 行的 `std::deque<RvcTrainStage>`。从 `voc.workflows` 经 `voc.training.service` 到 `voc.training.conversion.rvc` 的转导出链可以混用源码和 IFC。定义文件关闭时，F12 进入训练模块的 `rvc_api.ixx` 第 9 行第 12 列，着色标记为 `enum`。`RvcTrainStage::All` 的值指向同一行第 28 列。打开定义副本并在顶部插入空行后，两处都移动到第 10 行。改名后旧引用没有回退到过期的 IFC 位置。

在 [voice_library.cpp](../build/mkvoc_type_probe/entry/voice_library.cpp) 的副本中验证了五个跳转。模块名支持悬停、语义着色、前缀补全和查找导入。

| 模块 | F12 目标 |
|---|---|
| std | std.ixx 第 37 行 |
| voc.audio.buffer.audio_clip | audio_clip.ixx 第 1 行 |
| voc.workflows.assets.voices.voice_library | voice_library.ixx 第 1 行 |
| voc.foundation.paths | fsutil.ixx 第 1 行 |
| voc.foundation.text | text.ixx 第 1 行 |

## 新增的语义范围

[cpp_conversions.py](cpp_conversions.py) 处理一部分转换构造、转换函数、引用限定、条件 explicit 及删除函数。重载排序区分标准转换和用户定义转换，阻止连续两次用户定义转换。多重访问路径、列表初始化和高级转换序列的排序仍可能不完整。

[cpp_resolution.py](cpp_resolution.py) 和 [cpp_flow.py](cpp_flow.py) 增加了尾部参数包、部分包偏特化、依赖默认值、模板模板参数、嵌套作用域及递归实例化。相同声明的不同模板实参分别检测循环，仍保留工作量限制。[cpp_constraints.py](cpp_constraints.py) 新增部分标准类型特征、短路求值、约束折叠、整数表达式、参数包长度及 Windows x64 基本类型大小。尚未完整处理两阶段名称查找、任意常量表达式、所有参数包展开和约束偏序。

[cpp_environment.py](cpp_environment.py) 只读取构建参数。mkvoc 使用独立目录 build/voc-ninja 中的 Ninja 规则与对应 modmap。其他项目可读取 compile_commands.json 中常见的宏和包含目录参数。快速解析对预定义宏采用本机 x64 MSVC 环境，项目头文件有限展开。手动检查成功后，[cpp_headers.py](cpp_headers.py) 用 MSVC 预处理行号定位部分具有调用约定的头文件函数。记录随源文本和选项变化失效。系统头文件的全部语法树、强制包含、嵌套响应文件和自定义工具链未完整覆盖。

[resolution_verify.py](resolution_verify.py) 对照了 44 个 C++ 片段。34 个正例经过 MSVC 静态断言，10 个负例在本地无法推出有效结果且 MSVC 拒绝。另测了条件分支、带空格的包含目录、未打开模块与编辑器覆盖，以及两个入口文件的 MSVC 检查。对照用例和源码副本均未链接或运行项目。

## lesson00 与按需前端检查

在 lesson00 的源码副本上，匿名命名空间里的 `EmptyScreen` 通过隐式 using 参与查找。分析器将成员函数模板的显式实参带入 IFC 的声明返回类型，按参数位置替换 `Screen`，得到 `Mk::WindowHandle<EmptyScreen>`。省略使用默认值的宽高也能解析。F12 跳到 SDK 的 [engine.cppm 第 200 行](C:/Cpp_Libs/mt/lib/Release/mkui/share/mkui/modules/engine.cppm#L200)，补全过滤隐藏的字段。访问标志的实现参考 [Microsoft IFC 记录定义](https://github.com/microsoft/ifc/blob/main/include/ifc/abstract-sgraph.hxx)。

输入时仍用 AST 和 IFC。另有两个独立的[手动命令](vscode/README.md)。当前文件检查采用 [MSVC /Zs](https://learn.microsoft.com/en-us/cpp/build/reference/zs-syntax-check-only?view=msvc-170) 和 [已有模块的 /reference 映射](https://learn.microsoft.com/en-us/cpp/build/reference/module-reference?view=msvc-170)。表达式查询在临时副本中插入不完整模板，通过编译器 C2027 诊断读取 `decltype` 的实参。这个探针依赖 MSVC 诊断文本和可插入声明的语句位置。它没有提供通用编译器 AST 导出。普通查询不启动 cl，两个手动命令都不链接和运行用户项目。

[frontend_verify.py](frontend_verify.py) 用 `std::same_as` 断言对照了 23 个本地推导结果，覆盖部分参数依赖查找、运算符、数值转换、`if constexpr`、常量模板实参和匿名命名空间。另测了错误的模板实参、类型约束、Unicode 诊断位置、`panel["hint"_id]` 的引用类型、编辑后撤回诊断及命令取消。[前端对照记录](../build/mkvoc_type_probe/vscode/frontend_results.json) 和[单文件耗时记录](../build/mkvoc_type_probe/vscode/msvc_snapshot_results.json) 可查。现有 mkvoc 的 main_window.cpp 副本单次检查约 45 秒。服务端对每个请求设置 120 秒上限。

本机命令仅使用当前文件的编辑内容与现有 IFC，没有重建项目依赖图。MSVC 配置近似当前样例的 Release 配置。其他配置、其他文件尚未形成 IFC 的改动、不同版本的工具链、预处理环境以及编译器实现范围都会影响结果。尚未实现完整 C++23 语义。

## 语义着色

[cpp_tokens.py](cpp_tokens.py) 复用声明、名称查找、成员类型和 IFC 信息，按 UTF-16 位置输出已绑定的标识符。客户端注册 [VS Code Semantic Tokens](https://code.visualstudio.com/api/language-extensions/semantic-highlight-guide)，按当前主题着色。注释、字符串和无法确定的标识符仍使用现有语法颜色。可用 `Developer: Inspect Editor Tokens and Scopes` 查看分类。同一种主题可以给不同分类设置相同颜色。

在隔离扩展宿主的 lesson01 副本中，`label` 为 function，`margin` 为 method，`decltype(panel())::View` 为 type，`frames.root().name` 的末项为 property。宿主验证了标记范围、声明修饰符及编辑后的更新，没有对屏幕像素或具体主题配色做断言。

## 本轮推导范围

[cpp_resolution.py](cpp_resolution.py) 对源码声明按实参分别比较转换、处理默认参数和部分引用限定，按模式匹配选择类模板的主模板、偏特化和全特化。成员查找考虑基类实参、同名遮蔽、using 引入、访问级别和简单的虚继承。多个并列的最佳函数可以一起参与跳转，调用结果保持未知。

[cpp_constraints.py](cpp_constraints.py) 支持部分命名概念、前置及尾随 requires、简单要求、类型要求、复合要求、嵌套要求和若干标准概念。约束的比较保留原子要求的来源。实现参考 C++23 草案的[最佳可行函数](https://timsong-cpp.github.io/cppwp/n4950/over.match.best)、[偏特化排序](https://timsong-cpp.github.io/cppwp/n4950/temp.spec.partial.order)、[约束偏序](https://timsong-cpp.github.io/cppwp/n4950/temp.constr.order)和[成员查找](https://timsong-cpp.github.io/cppwp/n4950/class.member.lookup)。

[advanced_verify.py](advanced_verify.py) 包含 31 个定向用例、跨模块概念编辑和撤销、UTF-16 位置、过期版本与 13 份源码副本的标记检查。时间记录是服务端已建索引时的单次整文档请求，不含 VS Code 通信和渲染。检查覆盖了标记顺序与重复请求一致性，未逐一人工确认每个标识符。

本轮没有实现完整的用户定义转换、参数依赖查找、所有常量表达式和约束等价判定，复杂引用绑定、多条继承路径上的访问控制和 IFC 重载仍有局限。某些无法推导的要求会被当作不满足。结果适合辅助编辑，最终以编译器诊断为准。

## 在本机使用

新增的[多层类型推导与验证](depth_results.md)涵盖 lesson01 的成员跳转、标准库容器与用户类的嵌套，以及跨模块源码编辑。

### mkui_learn 普通源文件的 F12

在 `lesson01_labels` 中可以直接对调用处的函数名按 F12。第 12、22 行的 `label` 都指向 [builder.cppm 第 128 行第 6 列](C:/Cpp_Libs/mt/lib/Release/mkui/share/mkui/modules/builder.cppm#L128)，`labelText` 指向第 63 行，`column` 指向第 218 行。宿主验证记录在 `lesson.calls`。定义查找和工厂类型推导共用导入查找，考虑 `using namespace`、单个名称的 `using` 声明、命名空间别名和限定名。IFC 中同一模板与其函数记录只返回一个位置。源码中的同名参数优先。

本地服务已经补上普通 `.cpp` 里工厂函数的返回类型推导。已安装的 0.1.0 客户端会直接启动这份服务，无需重装。如果 VS Code 在修复前已启动过查询，请先保存手头的编辑，再用命令面板执行 `Developer: Reload Window`，让旧进程退出。

在独立扩展宿主中加载已安装的客户端，使用 lesson01 的源码副本和未保存文本，核对了直接取类型和先定义 Spec 别名两种写法。F12 的目标均来自已有 IFC 中对应类型的成员声明。

| 右侧的 `View` | 目标 | SDK 中的位置 |
| --- | --- | --- |
| `decltype(title())::View` | `Mk::ui::CaptionSpec::View` | [builder.cppm 第 107 行](C:/Cpp_Libs/mt/lib/Release/mkui/share/mkui/modules/builder.cppm#L107) |
| `decltype(frames())::View` | `Mk::ui::WidgetSpec::View` | [builder.cppm 第 29 行](C:/Cpp_Libs/mt/lib/Release/mkui/share/mkui/modules/builder.cppm#L29) |
| `decltype(panel())::View` | `Mk::ui::BoxSpec::View` | [builder.cppm 第 168 行](C:/Cpp_Libs/mt/lib/Release/mkui/share/mkui/modules/builder.cppm#L168) |

普通工作区在匹配导入时加载 `kwon/build/mkui_type_probe/bmi` 的既有库快照。服务从当前 AST 读取无参数、单条返回表达式的 `auto` 函数，查找可见的库模板并做参数替换。支持的表达式包括带数字参数的普通成员调用和显式模板参数的零实参工厂转发。未自动发现其他项目的 SDK 版本，使用其他版本时位置可能不同。宿主同时检查了 `panel["hint"_id]` 的引用类型、成员补全和不存在的 ID。验证记录见本页顶部链接的 `lesson` 与 `ordinary_factories` 字段。

### 首次安装

首次安装可按 `Ctrl+Shift+P`，选择 `Extensions: Install from VSIX...`，选中上面的文件。升级后，已打开的窗口可使用 `Developer: Reload Window` 加载新版。打开受信任的本地 C++ 工作区时会自动激活。此扩展不需要启用其他 C++ 语义插件。

这是本机客户端，依赖 `%USERPROFILE%\Desktop\kwon\mkvoc_type_probe` 中的服务、同级 `mkui_type_probe` 的 IFC 读取器、`kwon\build\mkvoc_type_probe` 下已有的依赖与快照、专用 Python 和本机 Node.js。不要只复制 VSIX 到另一台机器。客户端通过标准输入输出传递打开文档的文本和光标。错误可在 VS Code 输出面板的 Kwon C++ 和 Kwon MSVC 通道查看。

### 可以直接尝试

| 文件 | 光标位置与操作 | 本次宿主结果 |
| --- | --- | --- |
| [main_layout.ixx](../build/mkvoc_type_probe/src/main_layout.ixx#L87) | 第 87 行 `::View` 的 `View`，按 F12 | `builder.cppm` 第 168 行 |
| [main_window.cpp](../build/mkvoc_type_probe/src/main_window.cpp#L15) | 第 15 行 `main_ui::layout()` 的 `layout`，按 F12 | `main_layout.ixx` 第 79 行，经过 `main_window.ixx` 的重导出 |
| [main_window.cpp](../build/mkvoc_type_probe/src/main_window.cpp#L17) | 第 17 行 `window`，按 F12 | `main_window.ixx` 第 23 行的字段声明 |
| [main_layout.ixx](../build/mkvoc_type_probe/src/main_layout.ixx#L72) | 第 72 行 `visit(help)` 的 `visit`，按 F12 | 同行第 29 列的参数 |
| [main_window.cpp](../build/mkvoc_type_probe/src/main_window.cpp#L100) | 第 100 行 `mk::setNextWindowSize` 的函数名，按 F12 | 经 `namespace mk = Mk::wg2` 找到 `widget.cppm` 第 604 行 |
| [main_window.cpp](../build/mkvoc_type_probe/src/main_window.cpp#L26) | 悬停在 `footer["task"_id]` 的字面量上 | `Mk::wg2::EllipsisLabel<"task",void,Mk::wg2::detail::ResourceBases<void>>&` |

输入点号或按 `Ctrl+Space` 可请求候选。宿主检查同时编辑了两份内存文档。在布局中新增一个 IFC 中没有的 ID，消费端使用 `footer["latencyLive_7Q93"_id].`。控件为 Label 时提供 `textFn`、`textColor`，改成 Button 后提供 `onClick`，原先的 `textFn` 消失。把控件改成不完整表达式后，旧悬停结果撤销。测试结束时已放弃内存编辑，13 份输入快照的 SHA-256 保持不变。

## 实现与验证

- [cpp_symbols.py](cpp_symbols.py) 建立声明、块、参数、模板、类、命名空间和模块索引。名称查找沿词法作用域向外查找，跟踪导出、重导出、using 和命名空间别名。保留重载集合。
- [ifc_bindings.py](ifc_bindings.py) 连接 MSVC IFC 与已支持的源码编辑推导。对于 `T(x);` 这类输入，原始 AST 保留两种解释。13 份快照中的 28 处，有 24 处能绑定到源码中的可调用名称，另 4 处在导入的 IFC 中找到函数候选。候选不等同于经过重载决议的最终调用目标。
- [semantic_server.py](semantic_server.py) 维护文档版本，按需重解析变化的文件。点号补全会使用临时缓冲区，避免把补全占位符写入用户文档。源码位置使用 VS Code 的零基 UTF-16 坐标。
- [extension.js](vscode/extension.js) 注册 F12、悬停和补全提供器，忽略过期响应。相关接口见 [VS Code 语言功能文档](https://code.visualstudio.com/api/language-extensions/programmatic-language-features)。
- [semantic_verify.py](semantic_verify.py) 完成 17 项内存样例检查、28 处调用查找、两个消费者的模板编辑与恢复，以及快照哈希和包内脚本核对。[host_tests/index.js](host_tests/index.js) 通过 VS Code 1.150.0 的实际提供器命令检查上述导航和未保存编辑。按 [VS Code 扩展测试方式](https://code.visualstudio.com/api/working-with-extensions/testing-extension) 使用隔离的用户数据和扩展目录，加载从最终 VSIX 提取的扩展。宿主测试核对提供器返回的文件和位置，未在日常窗口手工打开外部 SDK 目标。

## 使用边界

- 在 mkvoc 项目中，普通符号引用基于 17 份源码快照和已打开文档，当前 IFC 目录有 87 份文件。关闭文档后恢复快照基线。模块名还会按需扫描 Ninja 清单中的源文件，未打开文件只做词法查找，可能包含未激活的条件分支。其他项目使用同一工作区内打开的 C++ 文档和匹配的本地库快照。
- 本版重算覆盖已跟踪的布局工厂参数和跨模块模板返回表达式。通用宏环境、标准库语义、重载选择、访问控制、复杂模板实例化和错误恢复尚不完整。成员列表可能有不可访问项。外部 IFC 位置使用记录的源文件路径，目标未打开且标识符前有非 ASCII 字符时，列可能偏移。目标源文件变更也可能使原有行号过期。
- 本版提供语义查询和标识符着色，保留 TextMate 语法。诊断由用户手动触发，未实现自动构建或全项目重构。当前 VSIX 仅在本机打包，未发布到市场。
