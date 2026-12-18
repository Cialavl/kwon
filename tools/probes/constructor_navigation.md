# 对象定义处为什么弹出引用列表

[第 63 课 main.cpp](%USERPROFILE%/Desktop/mkui_learn/samples/lesson63_audio_review_desk/llvm/main.cpp#L7)在定义局部变量的同时，直接初始化一个类对象。用户点在小写变量名上，希望进入构造函数。0.8.1 只处理了变量身份。

## 0.8.2 的实际落点

[构造函数查询](cpp_constructors.py)单独处理直接初始化。点第 7 行的 `studio` 跳到 [engine.cppm 第 232 行](%USERPROFILE%/Desktop/imgui_mk/imgui_mk/modules/engine.cppm#L232)，点第 8 行的 `history` 跳到[第 237 行](%USERPROFILE%/Desktop/imgui_mk/imgui_mk/modules/engine.cppm#L237)。点实参 `studio` 仍回到第 7 行，引用数仍为 10。详见[隔离宿主实测](../build/mkui_type_probe/navigation-host/report.json)。

模块路径依赖可还原的模块依赖图、本机 libclang 和匹配的标准库预编译头。只有变量自身最外层的构造表达式可绑定到唯一、可读的源码位置时才跳转。无法确定时保留原变量导航。

## 修改前隔离副本的 F12 结果

使用与原始 main.cpp 内容相同的课程副本，按实际工作区模式调用 Kwon 后端。主文件 AST 诊断为 0。位置从 1 开始。

| 所点位置 | 实际返回 | 对应语义 |
|---|---|---|
| 第 3 行 desk.studio | windows/studio.cppm 第 1 行 | 模块接口 |
| 第 7 行 Window | [engine.cppm 第 212 行](%USERPROFILE%/Desktop/imgui_mk/imgui_mk/modules/engine.cppm#L212) | 类模板定义 |
| 第 7 行 Studio | [studio.cppm 第 7 行](%USERPROFILE%/Desktop/mkui_learn/samples/lesson63_audio_review_desk/llvm/windows/studio.cppm#L7) | 业务类型 |
| 第 7 行第 24 列 studio | main.cpp 第 7 行第 24 列 | 变量定义返回自身 |
| 第 7 行 size | [types.cppm 第 56 行](%USERPROFILE%/Desktop/imgui_mk/imgui_mk/modules/types.cppm#L56) | 成员函数，返回 Floating& |
| 第 8 行第 25 列 history | main.cpp 第 8 行第 25 列 | 同样返回自身 |
| 第 8、17 行 studio | main.cpp 第 7 行第 24 列 | 正确回到该变量的定义 |

[符号记录](cpp_symbols.py#L173)保留了初始化器。该名字位于 InitDeclarator 下，符号类型为 variable。[定义请求](semantic_server.py#L567)处理函数、前置声明等情况后走普通名称解析，[变量声明](semantic_server.py#L404)返回自身。VS Code 在唯一目标就是当前位置时，默认执行[查找引用](https://github.com/microsoft/vscode/blob/main/llvm/vs/editor/common/config/editorOptions.ts#L2215)。Kwon 返回第 7 行的定义，加上第 8、11、12、13、14（两处）、15（两处）、17 行的 9 次使用。第 3 行的模块名没有进入结果。

[课程巡检](learn_f12.py#L198)跳过普通声明名。旧数据覆盖了 Window、Studio、size 和 studio 的使用处，无法证明声明处是否跳到构造函数。

## 修改前分析与实现依据

从源码分析，第 7 行传入一个 Floating 左值。代入 Screen = Studio，选 [Window(Floating options, Args&&... args)](%USERPROFILE%/Desktop/imgui_mk/imgui_mk/modules/engine.cppm#L232)，剩余参数包为空。其内部默认构造 Studio 并调用 open。第 8 行第一个参数是父窗口，第二个参数可转为 [ChildPlacement](%USERPROFILE%/Desktop/imgui_mk/imgui_mk/modules/window.cppm#L131)，应选[第 237 行的父窗口重载](%USERPROFILE%/Desktop/imgui_mk/imgui_mk/modules/engine.cppm#L237)。以上属于源码推导，未调用编译器验证。

建议保持变量和构造调用两种关联。只有 F12 点在对象定义名并能唯一确定有物理源码的构造函数时，才转到相应重载。使用处、引用查找、重命名和悬停沿用变量身份。点击类型名仍然进入类型声明。

判断依据为声明节点、直接或列表初始化、实参类型和值类别、模板实参、参数包、约束及重载可行性。要区分 T x() 的函数声明、T x(arg) 的歧义、聚合初始化、隐式特殊成员、引用绑定、复制消除、被删除构造函数及缺失定义。不能仅按括号、类型名或第一个同名构造函数跳转。
