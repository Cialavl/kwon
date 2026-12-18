# 开发与架构

## 分层

```text
VS Code 原版扩展（extension/）
  └─ LSP 客户端（clangd.js）
       └─ clangd（llvm/clang-tools-extra/clangd/）
            └─ Clang / LLVM（llvm/clang/, llvm/llvm/）
```

### extension/

- 只通过原生 clangd LSP 提供语义能力和导航；
- 不包含 Python 运行时，不启动 `semantic_server.py` 或旧 MSVC Python 辅助进程；
- 工程信息来自 CMake/compile_commands/模块图，缓存只写入工程自己的 `.kwon/`；
- 导航回退规则位于 `nativeNavigation.js`：优先 clangd 真实定义，模块图负责 import 目标与同模块实现回退，类/内联定义不被文本匹配覆盖。

### llvm/

- 这是随仓库维护的修改版 LLVM 源码，不是仅补丁占位目录；
- 主要修改集中在 `llvm/clang/`、`llvm/clang-tools-extra/clangd/`；
- 上游版本和本地差异记录在 `docs/third_party/lock.json` 与 `docs/third_party/patches/clangd-p3.patch`；
- 构建产物输出到 `build/`，源码树不保存编译器二进制或对象文件。

### tools/ 与 tests/

| 目录 | 用途 |
| --- | --- |
| `tools/package_clangd.py` | 打包正式 VSIX |
| `tools/versions.py`、`tools/releases.py` | 版本与发布记录 |
| `tools/probes/` | 语法/STL/工程探针与固定语料 |
| `tests/clangd/` | 前端、AST、PCH、导航、缓存、并行语义测试 |

## 常见约束

- 自动测试使用 `build/dev` 下的开发二进制与独立缓存，不依赖 GUI；
- 正式交付只打包原版 VS Code 扩展 VSIX；
- 修改 Clang/clangd 前先核对上游实现和本地补丁；
- 历史设计、审计与旧 Python 后端文档见 [docs/archive/](archive/index.md)，路径描述以当时版本为准；
- 构建/缓存目录 `build/`、`codebuild/`、`.kwon/` 已在 `.gitignore` 排除。
