# 用 mkui_learn 的编译产物查询控件类型

这次验证使用本机 `mkui_learn/samples/lesson01_labels/src/main.cpp` 的两段式别名版本。构建记录使用 MSVC 19.52.37029、C++23、Release、/O2 和 /MT。探针没有编译源码，没有启动示例程序，也没有向 VS 的构建树写入文件。

## 结论

针对这份已编译的控件树，输入之前没有编译过的表达式 `panel["hint"_id]`，可以在内存中得到 `decltype` 为 `Mk::wg2::Label<"hint", void>&`，表达式是左值。使用的输入包括对象文件里的具体模板类型、源码里的成员绑定，以及探针实现的 MKUI 下标规则。只读现成的符号表无法直接查到该表达式。项目中的这段访问只出现在注释里。

## 提取到的信息

| 来源 | 观测结果 |
|---|---|
| 19 个 MKUI IFC | 415 条作用域、463 条模板、91 条偏特化、1207 条字段、1346 条方法记录。这里统计表记录，可能含前向声明、辅助实体及重复项 |
| std.ifc | 5963 条模板、904 条偏特化记录。实际找到了 vector、optional、tuple 等声明 |
| mkui:types、mkui:window、mkui:engine | 在 types.cppm 第 11 和 12 行找到前向声明。在 window.cppm 第 151 行和 engine.cppm 第 74 行找到有定义的作用域 |
| mkui:builder | 有 operator""_id、第 29、107、168 行的三个具体 View 别名及所属模板记录 |
| mkui:controls_atoms | Label 模板的 7 个直接字段、8 个普通方法和 1 个静态成员 id。未纳入构造、继承成员和访问控制推理 |
| main.cpp.obj | 提取出构造函数内 3 个 createContent 特化的描述参数、返回视图和嵌套控件类型。没有提取到 6 个业务 Spec/View 别名的名称 |
| lesson01.exe | PE 头中 COFF 符号数为 0，调试目录只有 coffgrp。检查时项目 out 下没有 PDB。这不排除可执行文件另含 RTTI 等数据 |

20 份模块文件都使用 IFC 0.44。探针按 [微软 IFC SDK 的记录布局](https://github.com/microsoft/ifc/tree/main/include/ifc) 读取所需表，核对每份 IFC 的内部 SHA-256，并将 19 个 MKUI 单元的源文件哈希与 SDK 源码副本比对。字段、方法由模板的作用域成员表取得。没有编译或加载官方 SDK。结果和输入摘要见 [evidence.json](evidence.json)。

## 推导过程

1. 从 [DUMPBIN 符号表](../build/mkui_type_probe/symbols.txt) 找到 LabelsScreen 构造函数的 3D0 节，读取 [重定位记录](../build/mkui_type_probe/relocs.txt)。偏移 0x12A、0x1FF、0x347 依次关联 ED8、EDA、EDC，分别是三个具体 createContent 调用。源码提供成员名称、工厂调用和初始化关系。仅对本例核对调用次序、根 ID 和视图别名。源码中没有匹配子控件名称的逻辑。
2. 第 3811 行的 EDC 中，LayoutView 的根是 `Mk::wg2::BasicVBoxStorage<"panel", void, std::tuple<>, Mk::wg2::Label<"hint", void>>`。根 ID 由 112、97、110、101、108、0 解出，子 ID 由 104、105、110、116、0 解出。这里对反修饰后的 FixedString 做了便于阅读的简写。
3. 按 [window.cppm](../build/mkui_type_probe/sdk/window.cppm) 第 512、516 行以及 [layout.cppm](../build/mkui_type_probe/sdk/layout.cppm) 第 255、511、513 行的约定，查找直接子项中唯一匹配的 ID。hint 对应下标 0。[types.cppm](../build/mkui_type_probe/sdk/types.cppm) 第 810 行的普通 widgetRef 重载保留左值引用。下标逻辑由探针实现，未执行 C++ 模板求值。
4. 独立交叉核对同一对象中的两个特化。符号表第 4526 行的 11A7 是非 const 的 std::get<0>，第 4581 行的 11DE 是非 const 的 widgetRef。两者返回类型均与结果一致。它们来自其他代码路径，不能当作这个下标表达式已经被编译的证据。对象中找到的 4 个独立 operator[] 符号都属于标准库。
5. 输入 `panel["hint"_id].te` 时，从 IFC 读取到的字段里筛出 text、textFn、textColor。拼错 ID、拿其他根的 ID 以及使用未知变量都不会命中。内存中仅将成员改名为 box，原访问路径仍可解析。另一个合成的双子项对照能匹配第二项，旧 ID 不会命中。

## 两段式别名

| 用户源码 | 推导依据 | 嵌套 View 的定义 |
|---|---|---|
| TitleSpec → TitleView | CaptionSpec 的模板参数为 Label<"title", void> | builder.cppm 第 107 行 |
| FramesSpec → FramesView | WidgetSpec 的模板参数为 LabelText<"frames", void, std::tuple<>> | builder.cppm 第 29 行 |
| PanelSpec → PanelView | BoxSpec 的首个模板参数为上述 BasicVBoxStorage | builder.cppm 第 168 行 |

两段式的 TitleSpec、TitleView 分别声明于 [样例源码](../build/mkui_type_probe/main.cpp) 第 28、32 行。探针也将源码副本在内存中改回直接写 decltype(factory())::View 的形式，三组类型与嵌套别名位置相同。这项验证没有检查 VS 的索引数据库或 F12 行为，不能据此断定 VS 将符号存成了伪变量。

## 本机延迟

| 查询 | 次数 | 中位数 | P95 |
|---|---:|---:|---:|
| 从字符串解析下标并求类型 | 20000 | 10.0 µs | 17.3 µs |
| 解析下标并筛选 .te 成员 | 20000 | 10.8 µs | 19.0 µs |
| 同一轮交替输入四个表达式，含无效 ID | 5000 轮 | 39.1 µs/轮 | 80.0 µs/轮 |
| 从内存重扫样例、绑定成员、求类型 | 5000 | 150.3 µs | 267.8 µs |

一次索引约 103.6 ms，包括读取 20 个 IFC、已有 DUMPBIN 文本和源码，排除创建副本、启动 Python、运行 DUMPBIN 和编辑器通信。文件系统缓存可能已预热。查询各预热 100 次，不缓存最终答案。没有测量 VS Code 端到端响应。

## 复现

脚本只依赖 Python 标准库，默认读取 [保留的隔离副本](../build/mkui_type_probe)。在本目录用 PowerShell 可查询新的表达式。

```powershell
& 'C:\No_Install_Apps\python\.pixi\envs\default\python.exe' -B -E -s .\probe.py 'TitleSpec' 'TitleSpec::View' 'panel["hint"_id]' 'panel["hint"_id].te'
```

省略表达式可运行本例的检查和计时。保存的 [对象文件](../build/mkui_type_probe/main.cpp.obj) 和 [模块映射](../build/mkui_type_probe/main.cpp.obj.modmap) 来自 lesson01 的同一份构建目录。symbols.txt 和 relocs.txt 分别由对应版本的 DUMPBIN /SYMBOLS 和 /RELOCATIONS 生成。模块副本按 .modmap 的真实映射收集，分区名中的冒号在文件名中以短横线表示。核对时 VS 原目录中的对象时间发生变化，与副本逐字节比较只有大对象头 TimeDateStamp 字段内的 2 个字节不同，源码和模块副本内容没有变化。

**适用边界**  这个探针仅支持样例的直接挂载、BasicVBoxStorage 中普通 Label 子项的一层字符串下标及简单成员前缀。输入的控件树必须和快照一致。改变子树、工厂实现、模板或宏后，需要另行分析新源码或更新索引。不能把本结果外推为对任意 C++23 表达式的实时模板实例化。
