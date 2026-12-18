# 原生导航代码边界

从 [P3](../docs/native-p3.md) 起，VS Code 扩展直接启动配套的 clangd。这里保留 [Python 和 P2 回放协议](server/protocol.md)。旧版独立服务和构建目标已归档，见 [P2](../docs/native-p2.md)。

| 模块 | 职责 |
| --- | --- |
| [工程选择](../mkvoc_type_probe/vscode/project.js) | 工作区、构建目录、编译清单、目标和配置 |
| [扩展适配](../mkvoc_type_probe/vscode/nativeNavigation.js) · [LSP](../mkvoc_type_probe/vscode/clangd.js) | 进程、文档版本、文件事件、取消、结果和回退 |
| [clangd](../third_party/llvm-project/clang-tools-extra/clangd) | 调度、打开文件的 AST、符号定位、后台索引和分片复用 |
| [Clang](../third_party/llvm-project/clang/lib) | 驱动、语法和语义分析，含模板中的指针推断 |
| [Python](../mkvoc_type_probe/semantic_server.py) | 原有模块与 IFC 能力、其他编辑功能、导航回退 |

上游修改通过[补丁](../third_party/patches/clangd-p3.patch)和[版本锁](../third_party/lock.json)保存。版本化回放与编辑器查询分开，语言服务不读取历史答案。
