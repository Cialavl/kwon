# 现有语义服务协议 v1

此协议用于旧 Python 服务和 P2 回放。P3 原生通道直接使用带 Content-Length 的 LSP，详见 [P3 导航和索引](../../docs/native-p3.md)。

本页记录迁移时要保持的行为。当前发送端是 [extension.js](../../mkvoc_type_probe/vscode/extension.js)，接收端是 [Project.request](../../mkvoc_type_probe/semantic_server.py)。每行一条 UTF-8 JSON 消息，标准输入输出只传协议，日志走标准错误。以下为了阅读而分行。

```json
{
  "id": 7,
  "op": "definition",
  "path": "C:/example/main.cpp",
  "version": 3,
  "line": 1,
  "character": 19,
  "workspace": {"root":"C:/example","buildDirectory":"","configuration":"","target":""},
  "files": [{"path":"C:/example/main.cpp","version":3,"text":"int value;\nint use() { return value; }"}],
  "closed": []
}
```

请求中的 `version` 仅代表打开文档的修订号。第一条请求提供完整文本，后续只需发送发生变化的文档。服务先处理 `closed`，再应用 `files`，只有请求文件的修订号匹配时才查询。位置从 0 开始，列按 UTF-16 码元计数。以下为光标位于第二行 `value` 上时的示意响应。

```json
{"id":7,"value":[{"path":"C:/example/main.cpp","range":{"start":{"line":0,"character":4},"end":{"line":0,"character":9}}}]}
```

失败返回同一个 `id` 和 `error`。前端按请求序号、当前文档版本和取消状态决定是否采纳结果。测试时要区分失败、空结果、跳回自己、单一位置和多个候选。带 `kwonCondition`、`kwonTargets` 或 `expansion` 的目标保留附加信息。

## P2 原生服务

[原生进程](main.cpp)可直接接收上述请求。每个连接内使用互不冲突的非负整数 `id`，按编号关联响应，允许控制消息先于正在解析的请求返回。输入无有效编号时返回 `id: null` 和错误说明。请求和源文本均为 UTF-8，`files[].encoding` 可省略或填 `utf-8`。保留原始换行和 BOM，开头的 UTF-8 BOM 不占编辑器列。范围左闭右开。越界或落在代理对中间的列返回错误。

| 消息示例 | 行为 |
| --- | --- |
| `{"id":1,"op":"initialize","workspace":{"root":"C:/example"}}` | 可选，返回 `{"id":1,"value":{"engine":"kwon-native","protocol":1,"clang":"23.1.7"}}` |
| `{"id":2,"op":"sync","files":[{"path":"C:/example/main.cpp","version":1,"text":"int n;"}],"closed":[]}` | 只同步快照，成功返回 `true`。打开期间修订号单调递增，同版本相同文本可重发。先关闭再重开允许重置版本。一次同步中的无效文档使该批变更全部放弃 |
| `{"id":3,"op":"cancel","requestId":7}` | 首次成功取消排队中或解析中的 7 号请求时返回 `true`。请求 7 收到 `cancelled` 错误，已完成或不存在的请求返回 `false`。取消会阻止结果发布，当前 Clang 调用可能仍需收尾 |
| `{"id":4,"op":"shutdown"}` | 停止接收新请求，排空队列后应答 `true` 并退出。关闭标准输入也可排空退出 |

`definition` 和 `implementation` 同时接受增量同步。函数调用的前者查声明，后者查函数体。对声明查定义可去函数体，对函数体查定义可返回先前声明。没有可定位的目标时返回空数组，排除指向当前词的结果。解析出错时返回 `Clang parsing failed`，具体诊断在 stderr。

工程由请求中的 `workspace.root` 指定，无工作区的单文件可用文件父目录。换工程须重发相应的打开文档，同一工程换目标保留打开文本。收到有效文档变更、工作区选择变化或 `invalidate: true` 时，旧请求返回 `stale document`。进程重启后客户端必须重新发送完整快照。P2 只在内存中维护文档，未接入工程数据库。构建目录、配置及目标参加快照隔离，编译参数映射见 [P3](../../docs/clang-plan.md)。

## 后续接口范围

| 操作 | 观察量 |
| --- | --- |
| `definition`、`implementation` | 源文件、范围、候选集合、声明与定义的方向 |
| `type`、`hover`、`complete` | 类型与引用限定、显示文本、候选 |
| `references`、`usages` | 引用集合和是否包含声明 |
| `buildActivity` | 目标、分支状态、重复包含 |
| `editorAst` | 节点结构和当前视图的诊断，另记绑定树的诊断 |
| `tokens`、`outline` | 单词范围和类别、层级与选择范围 |

[P2 回放](../../docs/native-p2.md)使用头文件与调用文件完成打开、未保存编辑、查询、撤销和关闭。模块提供方的同类用例留在模块阶段。现有 OpenCV 脚本直接调用 Python 对象，不能据此宣称测过原生端或 VS Code 宿主。
