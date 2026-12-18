# 从 mkvoc 的 IFC 函数体推导下标表达式

**结论**　在已取样的 7 条 MKUI 正向查询中，可以去掉上次手写的控件树查询规则。探针从 IFC 读取函数体，并给出具体的引用类型。现有实现只覆盖这些函数用到的一部分 C++ 语义，不能据此承诺任意 C++23 模板都能求值。

没有重新编译、运行 voc、调用项目测试或改写原始产物。本次使用 [已有快照](../build/mkvoc_type_probe/inputs.json) 的 85 份 IFC。没有用 .cppm、.ixx、.cpp、OBJ 符号或上一轮结果作为求值输入。研发时对照过 SDK 源码，运行时只读 IFC。

## 证明结果来自函数体

以设置页 `pathsCol` 下的 `["rowRoot"_id]` 为例。保持接收对象、实参和所有类型声明不变，分别替换解释器内存中的一段词元，运行完立即恢复。未修改磁盘文件。

| 对照 | 实际推导的返回类型 |
|---|---|
| 原始函数体 | `voc::ui::PathRow&` |
| 令下标函数直接返回 `at<Key>()`，省去最外层函数调用 | `Mk::wg2::detail::ComponentStorage<"rowRoot",voc::ui::PathRow>&` |
| 原始下标函数，令索引函数返回 0 | `voc::ui::SectionTitle&` |
| 每次恢复原始函数体后 | `voc::ui::PathRow&` |

这组对照能区分按 ID 查静态表、直接返回存储类型及真正解释这两处返回表达式。它验证了新探针对函数体变化的响应。没有对改写后的对照版本调用 MSVC 编译。

## 实际推导链

[微软 IFC 定义中的 ParameterizedEntity](https://github.com/microsoft/ifc/blob/main/include/ifc/abstract-sgraph.hxx#L1891-L1896) 为模板声明和函数体分别保留了词元序列索引。本机文件是 IFC 0.44。以 `mkui-layout.ifc` 为例，`decl.template[23]` 指向 `decl.method[17]`，返回类型是占位符 `decltype(auto)`。函数体索引 59 对应 `src.sentence[58]`。从 `src.word` 读出的主体如下，空格已规整。

```cpp
{ return detail::widgetRef(at<Key>()); }
```

实际取到的证据见 [operator_evidence.json](./operator_evidence.json)。`bodies` 保存了 27 个解释过的函数模板及其声明位置，`positive` 记录逐级调用。函数体内未用到的字符串诊断信息已简写。

1. 从指定字段声明恢复接收者类型。遍历模板、偏特化、基类和别名，在当前作用域选择成员。模板参数按层级、位置和参数种类绑定。比如 `controls_container.cppm` 第 311 行的字段类型引用了一个拼写为 `Bases` 的参数记录，在当前偏特化里其位置对应 `Children`。直接按名字替换会错误地得到空元组。
2. 从已有结构化常量取得字符串实参，解释字面量运算符的返回表达式，构造下标参数的类型。调用 `operator[]` 后，继续解释 `at`、`childIndex`、`childIndexById`、`childIdMatches`、`fixed_equal` 的函数体。求值涉及参数包、立即执行的 lambda、循环、下标、比较、分支和静态断言。
3. 标准库操作有少量内建语义，例如 `std::get` 对元组的索引、`std::pair`、`std::conditional_t` 和类型相等判断。选到具有显式返回类型的函数后，用模板实参替换其返回类型。例如对 `rowRoot` 选中 `types.cppm:812` 的重载，返回 `W&`。没有执行该重载的运行时解引用操作。
4. 对下一层访问，`components_api.ixx:128` 中读到的函数体是 `{ return root[key]; }`。跟随字段继续调用另一个类型的下标函数，无需提前登记哪些类会转发到哪个字段。

## 用例与边界

| 输入 | 结果 |
|---|---|
| 主窗口两条不同的 `heading` 路径 | 均为 `Mk::wg2::Label<"heading",void>&` |
| 设置页的 `rowRoot` 与相邻的 `pathsHead` | `voc::ui::PathRow&` 与 `voc::ui::SectionTitle&` |
| 从设置页 root 或 SettingsPage 对象出发，走 11 层到 value | 两种起点均得到 `Mk::wg2::EllipsisLabel<"value",void,std::tuple<>>&` |
| 另一个转发类 `ShortcutSheet` 下的 `heading` | `Mk::wg2::Label<"heading",void>&` |
| 4 条分支错误、跳层或父项错误路径 | 分别在第 8、7、5、10 级触发读出的 `static_assert` |
| 结构化常量池中没有的新字面量 | 返回 `unsupported`，不能用它判定 C++ 代码非法 |

标准库对照使用从 `std.ifc` 读到的 `size_t` 实参类型和实际业务字段。通过成员查找、参数类型检查及显式返回类型替换得到结果。这里无需解释运行时容器访问的实现。

| 业务字段 | 选中的声明 | 返回类型 |
|---|---|---|
| `MainWindow::indices_` | `array:523` | `int&` |
| `MainWindow::title_` | `xstring:2196` | `char&` |
| `RvcModelSpeakerInfo::speakers` | `vector:1935` | `voc::RvcSpeakerEntry&` |

以上结果适用于这些可变左值和本次实参。探针没有完整实现 C++ 的名字查找、重载排序、约束、值类别、构造函数和任意常量求值。求值器中的规则针对语法和若干标准库操作，未按 MKUI 控件名、方法名或 ID 做分支。用例驱动程序负责指定测试模块、对象、字面量后缀、输入路径和期待结果。它不提供当前编辑缓冲区的名称绑定或增量失效。

## 耗时

预热 3 次后每项重复 60 次。保留 IFC 解码、词元和声明索引缓存，每次重新解释路径，没有缓存最后的查询答案。下表不含进程启动、加载文件、编辑器通信或 UI 刷新。单步测试从已经得到的父对象类型开始。

| 操作 | 中位数 | P95 |
|---|---:|---:|
| 重做完整 11 层推导 | 18.752 ms | 20.204 ms |
| 从已知父类型推导 `rowRoot` | 2.494 ms | 2.709 ms |

这些时间与上一轮预建控件树后查表的微秒数据属于不同工作量。编辑器可缓存已实例化的函数及公共路径前缀，模块或未保存定义变化时需要失效处理。本次没有实现编辑器插件。

## 复查

[IFC 解码器](./ifc_cpp.py) 只复用旧探针的二进制分区读取器。[模板求值器](./ifc_eval.py) 和 [用例驱动程序](./operator_probe.py) 分离。以下命令读取当前快照，第二条会打印推导类型和逐步调用记录。

```powershell
Set-Location -LiteralPath '%USERPROFILE%\Desktop\kwon\mkvoc_type_probe'
& 'C:\No_Install_Apps\python\.pixi\envs\default\python.exe' -E -s -B -X utf8 .\operator_probe.py --query root setTabs tabGeneral tabGeneralWrap generalScroll tabGeneralCol pathsCard pathsCol rowRoot content source value
```

将 `--query` 起的参数替换为 `--verify` 可重新运行上述定向验证并刷新证据文件。
