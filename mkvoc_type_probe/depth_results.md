# 多层 C++ 类型推导与编辑器验证

本轮更新的是本地 Python 服务和 AST 工作进程。已安装的 Kwon C++ 0.1.0 会调用这些文件。保存编辑后执行 `Developer: Reload Window` 可让已运行的窗口加载新代码。无需重装插件或重编项目。

## 在 lesson01 中可以验证的跳转

使用现有源码副本，在隔离的 VS Code 扩展宿主中调用定义提供器。以下 9 处均返回唯一位置，并与本机 SDK 快照的声明对应。

| 查询 | 目标文件 | 行 |
| --- | --- | ---: |
| `.margin(0)` | builder.cppm | 196 |
| `.children(...)` | builder.cppm | 208 |
| `frames.root().name` | controls_display.cppm | 121 |
| `frames.root().valueFn` | controls_display.cppm | 123 |
| `win.mountLayout(...)` | window.cppm | 319 |
| `win.setLayout(ColumnLayout{...})` | window.cppm | 330 |
| `win.setContinuousRendering(...)` | window.cppm | 437 |
| `app.create<LabelsScreen>(...)` | engine.cppm | 82 |
| `app.run()` | engine.cppm | 95 |

`setLayout` 有四个重载。服务使用与 IFC 文件哈希匹配的模块接口源码查找命名空间引入关系，再用 `ColumnLayout` 的类型检查非模板成员的形参。无法明确区分时保留多个候选。

## 可复现的深度检查

- 用 `Box<T>` 生成 16、32、64 层类型，通过同样次数的 `.get()` 访问最内层字段。三组都检查了定义、类型悬停和点号补全。宿主另行检查了 64 层样例的定义与悬停。64 层是测试规模，实际边界取决于表达式、查询预算和 Python 调用栈。
- 从现有 MSVC `std.ifc` 读取类模板和成员签名，对 `std::array<std::optional<Entry>,4>`、`std::vector<std::optional<Entry>>`、`std::span<Entry>` 等实例推导元素类型。宿主中 `entries[0].value().innerMarker` 能跳回源码字段，输入 `entries[0].value().` 能得到 `innerMarker`。
- 新增的源码路径包括局部初始化、带参数的函数调用、模板形参替换、lambda、显式对象参数、指针、简单聚合结构化绑定、范围循环、同类型返回分支、多参数下标和参数包转发。独立内存模块中，生产者返回类型从 `Box<A>` 改为 `Box<B>` 再恢复，消费端成员候选依次为 `first`、`second` 和 `first`。
- 20 个正向样例和 6 个拒绝错误推导的样例通过。负例包括循环返回依赖、分支类型冲突、实参数量错误、缺失成员、缺失标准库导入和错误的容器索引类型。原有的作用域、工厂编辑及跨模块快照检查也已复测。

[深度验证记录](../build/mkvoc_type_probe/vscode/depth_results.json) 中的延迟为同一进程内已解析文档的定义请求，用 20 次热查询统计。没有计入初次加载、建树、VS Code 通信和界面开销。[宿主记录](../build/mkvoc_type_probe/vscode/host_results.json) 中 `lesson.chain` 和 `lesson.nested` 分别对应上述真实位置与嵌套样例。

## 实现边界

[cpp_flow.py](cpp_flow.py) 按一次查询沿 AST 和符号表推导，使用当前活动符号检测循环，并对单次推导设置工作量上限。[ifc_bindings.py](ifc_bindings.py) 提供 IFC 查找和实例化。悬停按约 1,600 个字符的预算展示模板参数。大类型仍可能缩略。

没有引入数据库。文档、符号表和缓存保存在进程内，IFC、测试快照与结果文件在磁盘上。服务重启后重新建索引。没有对 mkvoc 全仓库建立持久索引。

这些检查覆盖部分表达式和模板组合。当前无法保证完整的 C++23 语义，尤其是复杂重载决议、偏特化、概念与约束、宏环境、继承访问控制及运行期控制流。部分推导会忽略引用与 cv 修饰。无法解析的默认模板参数保留为未知，能独立确定的成员结果仍可用于继续查找。
