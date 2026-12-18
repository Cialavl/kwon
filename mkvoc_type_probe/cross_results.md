# 修改模板函数体后，两个调用模块能否立即得到新返回类型

**可以，前提是这里的模板签名、调用表达式和实参保持不变。** 探针在内存中改写提供方的一条返回语句，随后重新推导两个调用方的函数返回类型、页面布局和 `root` 字段。未调用编译器，未运行 voc 或项目测试，未修改 mkvoc 源文件、IFC 或 VS 构建树。

## 选择的真实调用

| 位置 | 用途 |
|---|---|
| [form_with_results.ixx 第 14 行](%USERPROFILE%/Desktop/mkvoc/code/app/gui/shared_page_layout_templates/form_with_results.ixx#L14) | 提供 `auto formWithResults(...)` 函数模板 |
| [page_train.ixx 第 245 行](%USERPROFILE%/Desktop/mkvoc/code/app/gui/pages/rvc/training/page_train.ixx#L245) | RVC 训练页的 `paramsBodyUI()`，尾部参数包有 1 项 |
| [synthesis_api.ixx 第 199 行](%USERPROFILE%/Desktop/mkvoc/code/app/gui/pages/gsv/synthesis/synthesis_api.ixx#L199) | GSV 合成页的 `paramsBodyUI()`，尾部参数包有 2 项 |

两个调用点都经过各自的 `layout()`，最终分别影响 [TrainPage::root](%USERPROFILE%/Desktop/mkvoc/code/app/gui/pages/rvc/training/page_train.ixx#L278) 和 [GsvPage::root](%USERPROFILE%/Desktop/mkvoc/code/app/gui/pages/gsv/synthesis/synthesis_api.ixx#L295)。三份接口源码快照都与相应 IFC 内的文件摘要匹配。

## 修改与结果

原函数体返回下列表达式。

```cpp
return column(body).children(
    scroll(viewport, std::move(content)), std::move(footer)...);
```

每个版本只改提供方的函数体。下表省略命名空间及未变的模板实参。最后一列以训练页为例，合成页使用对应的 `gsv` 前缀。

| 函数体变化 | 两处调用推导出的类型 | 从训练页 root 访问的路径 |
|---|---|---|
| 原实现 | `BoxSpec<BasicVBoxStorage<…>, …>` | `trainParamsCard → trainParamsBody` |
| 将 `column(body)` 换为 `row(body)` | `BoxSpec<BasicHBoxStorage<…>, …>` | 路径不变，下标结果变成横向容器引用 |
| 改为 `return scroll(viewport, std::move(content));` | `ChildrenSpec<BasicSubWindowStorage<…>, …>` | `trainParamsCard → trainParamsScroll` |
| 改为 `return content;` | `BoxSpec<BasicVBoxStorage<…>, …>`，直接使用传入的表单 | `trainParamsCard → trainParamsCol` |
| 撤销修改 | 恢复原类型 | 恢复原路径 |

直接返回滚动容器或内容时，两个旧的 `ParamsBody` 下标都触发了 IFC 所记录的子项匹配断言。它们会影响已有调用代码，以上改动只用于验证类型传播。

## 如何防止查询返回旧答案

1. 扫描旧快照中的 85 份 IFC，对直接调用沿 `expr.call → expr.template-id → expr.decl → decl.reference` 找到提供方模板。两个调用点分别是训练模块的 `expr.call[369]` 和合成模块的 `expr.call[275]`，都指向同一个 `decl.template[1]`。
2. 复用原调用点已推导出的实参，依据模板形参和函数参数声明恢复绑定。用原始函数体重放两个调用，展开必要的别名后，两个 `paramsBodyUI()`、两个 `layout()` 和两个 `root` 都与 IFC 中对应类型一致。
3. 每次收到新文本，先使这两个调用点及其下游结果失效。解释新的返回表达式，再根据调用方源码中的 `layout()` 和字段 `decltype` 重建类型。如果函数体只写到 `return ;` 或函数签名改变，两个结果都标记为不可用，直至恢复到支持的形式。
4. 用同一模块中 `formCard` 的 6 个其他调用点做对照。它们的初始返回类型均与 IFC 一致，全部编辑和计时结束后每个仍只求值过一次，原缓存对象保持不变。

## 实测耗时

在已加载 IFC、建立依赖关系并完成首次参数绑定的同一 Python 进程内，预热 5 次后交替输入原版和横向布局版 100 次，每次核对两个调用方的结果。

| 工作范围 | 中位数 | P95 |
|---|---:|---:|
| 从提供方文本变化开始，重算两处调用及两个页面 root | 2.864 ms | 4.097 ms |
| 上述操作加上两个页面各一次两级下标查询 | 11.155 ms | 13.610 ms |

计时不包含进程启动、首次加载和依赖扫描、编辑器通信、界面刷新或编译。完整证据文件记录了每个版本的类型前缀、展开长度、摘要、原类型比对结果和旧路径失效情况。

## 适用范围

- 这里的调用点由 IFC 引用关系查找。测试驱动指定了提供方、两个要继续追踪的页面模块、下游函数名及字段名。当前下游分析处理这个样例中的直接返回、成员调用和 `decltype` 字段模式，尚未实现任意函数调用图的传递失效。
- 支持本例用到的按值参数、尾部参数包、工厂调用及 `std::move` 的类型传播。尚未完整检查概念约束、所有初始化表达式、构建期断言、任意重载变化或模板签名编辑。未对改写后的代码另行编译确认。
- 本次模拟编辑器缓冲区，没有接入 VS 或 VS Code。运行时读取 [接口快照](../build/mkvoc_type_probe/cross_src) 与已有 [IFC 快照](../build/mkvoc_type_probe/ifc)。

## 本机复查

[跨模块推导代码](./cross_module.py) · [验证脚本](./cross_probe.py) · [逐次推导记录](./cross_evidence.json)

```powershell
Set-Location -LiteralPath '%USERPROFILE%\Desktop\kwon\mkvoc_type_probe'
& 'C:\No_Install_Apps\python\.pixi\envs\default\python.exe' -E -s -B -X utf8 .\cross_probe.py --variant scroll
```

`--variant` 可选择 `original`、`row`、`scroll` 或 `content`。改用 `--verify` 可复查连续编辑、撤销、未完成表达式、失效范围并刷新证据。
