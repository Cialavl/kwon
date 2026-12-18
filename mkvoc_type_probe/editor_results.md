# 在旧 IFC 上验证未保存的新控件

**可以在这个样例上推导出来。** 推导需要读取编辑缓冲区中的新表达式。只给旧布局传入一个新的下标实参，查询会在第 2 级触发原有下标函数里的静态断言。

本次在内存中模拟编辑 [main_layout.ixx 第 35 至 39 行](%USERPROFILE%/Desktop/mkvoc/code/app/gui/windows/main_layout.ixx#L35) 的 `statusUI()`。读取独立构建树的 IFC 副本和与 IFC 摘要相符的接口源码快照。没有保存改动到项目，没有调用 MSVC、运行 voc 或启动编辑器插件。所有结果来自探针，没有用重新编译后的结果校验新增代码。

## 实验

原来的 `statusUI()` 里有 5 个控件。在 `voice` 与 `totals` 之间插入一项，改动后的返回表达式为

```cpp
return row("status"_id).margin(0).children(
    ellipsisLabel("task"_id), progressBar("progress"_id),
    label("voice"_id, ""), label("latencyLive_7Q93"_id, "Latency"),
    label("totals"_id, ""), label("fps"_id, ""));
```

查询表达式为 `window["status"_id]["latencyLive_7Q93"_id]`。随后保持 ID 不变，只将新增的 `label` 换为 `button`。 [实测记录](./editor_evidence.json) 中的 `queries` 包含每次推导的调用链。

| 缓冲区状态 | 结果 |
|---|---|
| 原布局，查询新 ID | 第 2 级静态断言失败 |
| 新增 label | `Mk::wg2::Label<"latencyLive_7Q93",void>&` |
| 新增项挤到原有 totals 的位置，再查询 totals | `Mk::wg2::Label<"totals",void>&` |
| 同一 ID 改成 button | `Mk::wg2::Button<"latencyLive_7Q93",std::function<void()>,void>&` |
| 把 label 改名为 latencyLive_7Q94 | 旧 ID 查询失败，新 ID 返回相应的 Label 引用 |
| 两个同级控件使用同一个新 ID | 下标求值时触发唯一性断言 |
| 撤销编辑 | 恢复原始类型图，新 ID 查询失败，原有 fps 查询成功 |

## 如何排除旧数据干扰

- 用独立读取器核对 85 份 IFC 的文件摘要，搜索 UTF-8、UTF-16LE，并检查 7,072 条 `expr.product-type-value` 记录中 5,449 条以数组表示的常量。两枚新 ID 均无命中。已有 ID `totals` 的纯文本搜索结果也是零，但在数组常量中找到 5 条记录。查询引擎没有加载上次的字面量常量池。
- 读取真实的推导指引和字符数组构造函数，按 UTF-8 字节长度加终止符推导数组大小，解释构造函数中的循环并调用字面量运算符。这使新 ID 能在进程内形成新的非类型模板实参。
- 对未变的表达式按原调用位置复用 IFC 类型，对新增表达式从工厂模板中推导参数、默认类型和返回类型。默认实参的索引读取参照 [微软 IFC 中的 DefaultIndex 定义](https://github.com/microsoft/ifc/blob/main/include/ifc/abstract-sgraph.hxx#L1949-L1968)。再展开父容器的子项参数包，依次重新求出 `statusUI()`、`layout()` 与 `decltype(layout())::View`。最后调用[已有下标求值器](./ifc_eval.py)。
- 单独重放了 15 处已编译工厂调用，10 个 button、4 个 label、1 个 progressBar，结果均与 IFC 中的调用类型相同。未编辑时重新推导出的两个函数返回类型和 View 也都与该模块自己的 IFC 类型记录一致。

## 响应时间和边界

在同一进程中预热 5 次后，每项测量 200 次。每轮交替输入 label 和 button，并检查返回类型。保持已解码的声明和模板词元缓存，不复用完整查询答案。

| 操作 | 中位数 | P95 |
|---|---:|---:|
| 重新分词当前文件、计算变动类型并查询两级下标 | 5.581 ms | 5.774 ms |
| 已得到新版 View 后仅查询两级下标 | 3.990 ms | 4.146 ms |

计时不含 Python 启动、首次 IFC 加载、缺失 ID 扫描、编辑器通信或界面显示。上表是这个小文件和这条局部路径的测量，不能外推为整仓编辑延迟。

[缓冲区推导实现](./ifc_overlay.py) 处理选定函数的一处参数列表编辑，支持这里用到的字符串字面量、直接工厂调用、类型别名和参数包。修改无关函数时会拒绝沿用旧上下文。它不做完整 C++ 语义检查。推导返回类型时暂未验证 `Spec` 概念约束、构造期间的 `uniqueChildren` 断言或所有运行时初始化表达式。重复 ID 是在后续调用下标时被原始 `static_assert` 检出的。

## 本机复查

[用例脚本](./editor_probe.py) 只在内存里构造缓冲区。把 `--insert label` 换成 `--insert button` 或 `--insert progressBar` 可以测试相同 ID 的其他类型。使用 `--verify` 代替插入参数可重复上述定向检查并刷新证据文件。

```powershell
Set-Location -LiteralPath '%USERPROFILE%\Desktop\kwon\mkvoc_type_probe'
& 'C:\No_Install_Apps\python\.pixi\envs\default\python.exe' -E -s -B -X utf8 .\editor_probe.py --insert label --id latencyLive_7Q93
```
