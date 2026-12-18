# 2026-12-16 · mkvoc 模块无法定位的复现

**交付状态**　原版 VS Code 已安装 Kwon 0.9.4。用户随后指定暂缓新版测试。下表是改动前两条后端路径的对照。尚未在 0.9.4 的实际扩展宿主里重放模块请求，不能把 4/4 登记为新插件实测。mkvoc 只用于功能检查，不计入固定库回归分数。

## 复现

当前 VS Code 的工作区是 `%USERPROFILE%\Desktop\mkvoc\code`。已安装 `kwon-local.kwon-cpp-ifc-0.9.3`，安装目录 `extension.js` 与当前开发目录文件摘要一致。活动语义进程启动参数为 `semantic_server.py original`。近期编辑记录中有 `app/main.cpp` 和 `app/gui/desktop_state.ixx`。扩展宿主曾经短时无响应，Kwon 输出没有错误。已降低本轮压测进程优先级，未改交互服务优先级。

对 `app/main.cpp` 的磁盘内容，独立创建两个语义服务对象，使用同一份 `workspace.root`、`files`、`version`、行列和 `definition` 请求。只打开调用方，两个会话的工作区索引写到本轮隔离目录。没有预先打开接口，没有修改或构建 mkvoc。见[本次输出](../build/versions/base-3200dbb25924-1216/module-check.log)。

| 符号与源位置 | 插件当前 original 入口 | 通用工作区入口 |
| --- | --- | --- |
| 第 6 行 `import voc.cli` | 空 | `app/cli/entry.ixx` 第 1 行 |
| 第 8 行 `import voc.gui.application` | 空 | `app/gui/application.ixx` 第 1 行 |
| 第 50 行 `App` | 空 | `app/gui/application.ixx` 第 11 行 |
| 第 51 行 `run` | 空 | `app/gui/application.ixx` 第 13 行 |
| 载入单元 | 1 | 77 |

通用工作区的首次查询约 14 秒，首次查询后的三次合计约 0.27 秒，测试时全量任务仍在运行。此处验证了后端能找到模块和声明，未证明 VS Code 已修复，也未验证声明跳实现。

## 原因链

1. [extension.js](../mkvoc_type_probe/vscode/extension.js) 的 `group` 对 `Desktop/mkvoc/code` 做了固定分流。普通语义请求被送到 `original` 模式，未进入一般工作区入口。
2. [cpp_environment.py](../mkvoc_type_probe/cpp_environment.py) 中 `project_sources()`、`project_targets()` 与预处理配置沿用 `mkvoc/build/voc-ninja/build.ninja`。该文件不存在。`project_sources` 把读取清单与遍历接口放在同一段异常处理里，读取时报错就提前返回空元组。真实的 `code/out/build/default/build.ninja`、`compile_commands.json` 和 `app/CMakeFiles/voc.dir/voc.gui.application.ifc` 都存在。`backend`、`desktop-tests` 和 `x64-release` 也有各自构建清单。
3. [semantic_server.py](../mkvoc_type_probe/semantic_server.py) 初始化 `Project` 时，空文件表令 `source_catalog` 为空。`original` 又使 `local_modules` 为空。两条模块发现路径都没有启用。`rebind` 没有可导入的项目单元。轮询刷新受 `if self.source_catalog` 限制，初始为空时目录不会恢复。
4. 因此事件监听器即使收到 IFC 和构建数据库更新也无法补齐这个会话。通用入口的模块扫描和失效处理有效，旧分流没有使用它。重装相同插件、仅清缓存或要求用户重编工程都不能解决这条缺陷。

## 已交付的改动

删除扩展中针对本机 mkvoc 目录的固定路由。工作区文件按文件夹 URI 共享会话，未打开工作区时按所在目录创建会话。普通请求使用空模式，使后端创建 `LocalModules`，收到请求中的工作区根目录及构建设置，继续使用现有文件监听和构建变更失效逻辑。只有 `build/mkvoc_type_probe` 下的留存副本进入 `snapshot`。纯源码模式继续独立分组。MSVC 前端命令也按同一规则识别快照。外部预览按当前工作区范围分类。

保留了供历史工具显式调用的 Python `original` 模式。它的固定 Ninja 清单和 `SavedLinks` 辅助路径不再由新版插件为真实工程触发。通用入口以当前源码、工作区和有效构建为依据。旧扩展宿主在重载之前可以继续持有旧会话。更新后使用 `Developer: Reload Window` 让窗口加载新入口。无需重编工程。

透明层此前在原版 VS Code 隔离配置中完成[样式检查](../build/versions/base-3200dbb25924-1216/ui/hierarchy.json)。该检查先于本次模块修改，不能代替成品验证。[安装记录](../build/versions/base-3200dbb25924-1216/ui/installation.json)记录包摘要及用户设置文件在安装前后是否一致。

## 后续验证和兼容工作（暂缓）

1. 从真实宿主打开调用方，记录四个位置的实际返回路径。检查旧 `SavedLinks` 曾辅助的标准库、命名空间、多候选与前向声明行为，保留历史工具的兼容性。
2. 把源码扫描与构建记录的成功读取解耦。优先使用实际目标和用户指定的构建目录。无数据库时保留源级扫描，不按时间戳随意选择同名目标。空目录也保留监听和延迟刷新。去除 `cpp_environment.py` 中同一类固定路径依赖，不能把旧目录简单换成 `default`。
3. 独立微型工程覆盖先打开调用方、无构建目录、首次生成、重建替换、接口重命名、空清单、删除后恢复、多配置和重复提供方。检查定义、实现、引用、悬停、着色。复核非 mkvoc 项目、STL、历史样例和未保存模块行为。
4. 在原版隔离宿主做冷启动及刷新验证，确认真实 provider 返回的路径与对照一致。按用户要求决定是否更新正式插件。修改相关程序后必须生成新源码版本，按已验证的版本关系决定是否需要新测量。
