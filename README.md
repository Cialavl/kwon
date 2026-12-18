# Kwon

Kwon 是面向 Windows、MSVC 和 C++23 命名模块工程的 VS Code C++ 编辑体验。正式交付物为原版 VS Code 的 VSIX：扩展客户端启动随包分发的 clangd，并直接使用修改版 LLVM/Clang 的语义分析、模块构建与索引能力。

![架构总图](docs/architecture.png)

## 目录结构


```text
kwon/
├── extension/          # VS Code 扩展客户端（纯原生 clangd，不依赖 Python 后端）
├── llvm/               # vendored 修改版 LLVM / Clang / clangd
├── tools/              # 打包、版本、复用工具与验证探针
│   ├── probes/         # C++23 / STL / 工程验证脚本与固定语料
│   ├── package_clangd.py
│   ├── releases.py
│   └── versions.py
├── tests/
│   └── clangd/         # 前端、AST、PCH、导航、缓存、回归测试
├── docs/
│   ├── development.md
│   ├── engineering-lessons.md
│   ├── third_party/    # 补丁、版本锁与恢复说明
│   └── archive/        # 历史设计与审计报告
├── CMakeLists.txt
└── .gitignore
```

## 组件

### `extension/`

原版 VS Code 扩展客户端：

- `extension.js`：激活入口；只启动/查询 clangd 原生服务；
- `clangd.js`：LSP 进程、文档版本、请求取消与结果缓存；
- `nativeNavigation.js` / `nativeProviders.js`：定义、实现、引用、模块图解析与导航；
- `project.js` / `cmake.js` / `targets.js`：工程发现、模块依赖与目标模型；
- `navigationTabs.js`、`background.js`、`backgroundImages.js`、主题资源。

旧 Python 语义后端（`semantic_server.py`、`msvc_frontend.py` 及依赖模块）已删除；扩展不再 `spawn` Python。

### `llvm/`

修改版 LLVM 源码，包含：

- `llvm/clang/`：Clang 前端，包括 C++23 / P1467 扩展浮点支持与 AST/PCH 修复；
- `llvm/clang-tools-extra/clangd/`：模块构建、AST 驻留、缓存与调度修复；
- 其余上游目录与许可证保持上游结构。

上游基线、本地补丁和恢复说明见 [docs/third_party/README.md](docs/third_party/README.md) 与 [docs/third_party/lock.json](docs/third_party/lock.json)。

### `tools/` 与 `tests/`

- `tools/package_clangd.py`：把修改版 clangd/clang 与扩展打包成正式 VSIX；
- `tools/versions.py`、`tools/releases.py`、`tools/stl_observations.py`：版本与测试记录工具；
- `tools/probes/`：C++23 语法、STL、导航与工程审计探针；
- `tests/clangd/`：C++23 前端、PCH、F12、缓存、并行与语义验证；
- 运行开发测试使用 `build/dev` 下的独立二进制和缓存；自动测试不通过 GUI 执行。

## 文档

- [开发与架构](docs/development.md)
- [工程教训与排查](docs/engineering-lessons.md)
- [第三方补丁与版本锁](docs/third_party/README.md)
- [历史归档](docs/archive/index.md)

## Git 与产物

- `build/`、`codebuild/`、`out/`、`.kwon/`、`.vscode/` 与二进制/缓存产物不提交；
- 正式 VSIX 与安装包不提交到源码仓库；
- 提交前检查本机路径、令牌和私人信息。
