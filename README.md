# Kwon

## 1. 项目名

**Kwon**（VS Code 扩展 ID：`kwon-local.kwon-cpp-ifc`，当前版本以 [extension/package.json](extension/package.json) 为准）

## 2. 项目介绍

Kwon 是面向 Windows、MSVC 与 C++23 命名模块工程的 VS Code C++ 编辑体验，正式交付物为原版 VS Code 的 VSIX。扩展客户端启动随包分发的 clangd，并使用仓库内维护的修改版 LLVM / Clang / clangd 提供语义分析、模块构建、工程索引与导航能力。

### 项目架构

![Kwon 架构总图](docs/kwon-architecture.png) · [clangd 工程索引详图](docs/kwon-clangd-architecture.png)

当前实现（0.10.92）：VS Code 扩展直接启动 VSIX 随包分发的原生 clangd，不依赖 Python 编辑器后端；跳转以 clangd AST 为权威。可缩放源图：[架构总图 SVG](docs/kwon-architecture.svg) · [导航与工程索引 SVG](docs/kwon-clangd-architecture.svg)。

```text
kwon/
├── extension/          # VS Code 扩展客户端（纯原生 clangd，不依赖 Python 后端）
├── llvm/               # vendored 修改版 LLVM / Clang / clangd 源码
├── tests/              # 回归测试（clangd 前端、AST、PCH、导航、缓存、语义）
├── tools/              # 打包、版本、发布记录与验证探针
│   ├── probes/         # C++23 / STL / 工程验证脚本与固定语料
│   ├── package_clangd.py
│   ├── releases.py
│   ├── stl_observations.py
│   └── versions.py
├── docs/
│   ├── development.md
│   ├── engineering-lessons.md
│   ├── third_party/    # LLVM 版本锁、补丁与来源说明
│   └── archive/        # 历史设计、审计与验证报告
├── CMakeLists.txt
└── .gitignore
```

### 核心能力

- **Clang C++23 前端**：AST、语义与 PCH 序列化；实现可选 P1467 扩展浮点类型的真内建支持（`_Float16`、`__bf16`、`_Float32`、`_Float64`、`_Float128`、字面量后缀、宏、`<stdfloat>` 别名、转换/重载与 Codegen）。
- **原生 clangd 导航**：定义、声明、实现、引用、悬停、语义着色、Outline、模块 import 跳转与工程索引。
- **模块工程支持**：解析 CMake 目标与模块图，按需生成并复用模块 PCM，隔离不同工程缓存，支持 Windows 模块锁与 AST 驻留/磁盘缓存。
- **扩展能力**：外部源码只读预览、导航标签管理、可选图片背景与主题；不启动 Python 编辑器后端。
- **验证资产**：C++23 前端/PCH/STL/导航/语义回归脚本与探针，位于 `tests/clangd/` 与 `tools/probes/`。

### 组件入口

- 扩展入口：[extension/extension.js](extension/extension.js)
- 原生导航与 LSP：[extension/nativeNavigation.js](extension/nativeNavigation.js)、[extension/clangd.js](extension/clangd.js)
- 工程模型：[extension/project.js](extension/project.js)、[extension/cmake.js](extension/cmake.js)、[extension/targets.js](extension/targets.js)
- 修改版 LLVM：[llvm/](llvm/)（主要改动在 `llvm/clang/` 与 `llvm/clang-tools-extra/clangd/`）
- 版本锁与补丁：[docs/third_party/lock.json](docs/third_party/lock.json)、[docs/third_party/patches/clangd-p3.patch](docs/third_party/patches/clangd-p3.patch)

## 3. 安装部署

### 环境要求

- Windows 10/11 x64
- Visual Studio（MSVC C++ 工具链，用于构建 clangd/clang）
- CMake ≥ 3.25、Ninja（构建 LLVM/Clang 与项目目标）
- Node.js（仅构建/打包 VSIX 时使用 `@vscode/vsce`）
- VS Code ≥ 1.90.0（由 `extension/package.json` 的 `engines.vscode` 声明）
- Python（仅打包脚本、版本工具与探针使用；扩展运行时不需要 Python）

### 安装已生成的扩展

Kwon 的正式交付物是 VSIX。拿到构建产物后：

```powershell
code --install-extension path\to\kwon-cpp-ifc-<version>.vsix --force
```

或在 VS Code 中打开 Extensions 视图，选择 **Install from VSIX...**。安装后重新加载窗口（`Developer: Reload Window`）。扩展运行时直接从 VSIX 内的 `native/` 启动 clangd，不依赖本机 Python 或外部 clangd。

### 从源码构建与打包

1. 准备修改版 LLVM 的 CMake 构建目录（默认路径见根目录 `CMakeLists.txt`）：

   ```text
   build/native/llvm-23.1.7-x64
   ```

   如使用其他目录，可在配置根项目时通过 `-DLLVM_BUILD=<path>` 指定。

2. 在仓库根目录配置并构建：

   ```powershell
   cmake -S . -B build
   cmake --build build --target kwon-clangd
   ```

   `kwon-clangd` 会构建 `clangd` 与 Clang 资源头，并把 `Builtins.td` / `BuiltinsBase.td` 复制到 LLVM 构建输出。开发用原生二进制可用：

   ```powershell
   cmake --build build --target kwon-clangd-dev
   ```

   前端探针需要 clang/libclang 时使用 `kwon-clang-dev`。

3. 生成 VSIX：

   ```powershell
   cmake --build build --target kwon-vsix
   ```

   `kwon-vsix` 调用 [tools/package_clangd.py](tools/package_clangd.py)，把 `extension/` 与 LLVM 构建产物 `clangd.exe`、`zstd.dll`、资源头及各许可证副本打包进 VSIX。打包需要环境中可用的 `@vscode/vsce`（脚本从 `build/extension/node_modules/@vscode/vsce/vsce` 调用）。产物输出到 `build/extension/`。

4. 安装生成的 VSIX（见上一节）。

### 开发测试

自动测试只直接运行脚本，使用独立的 `build/dev` 二进制与缓存，不通过 GUI 测试，不生成测试版扩展。常用入口：

```powershell
node tests/clangd/stlRegression.js
node tests/clangd/cpp23-frontend.js
node tests/clangd/editor.js
```

其他说明见 [docs/development.md](docs/development.md)。

## 4. 用到的开源许可

Kwon 自身代码未声明开源许可证：`extension/package.json` 中为 `"license": "UNLICENSED"`，仓库根目录没有单独的 `LICENSE` 文件；在对外分发或再许可前请自行补充项目许可证。

仓库中 vendored 的开源组件及许可证如下：

| 组件 | 位置 | 许可证 |
| --- | --- | --- |
| LLVM Project（LLVM、Clang、clang-tools-extra/clangd、libc 等） | `llvm/` | **Apache License v2.0 with LLVM Exceptions**；许可证正文见 `llvm/LICENSE.TXT`、`llvm/llvm/LICENSE.TXT`、`llvm/clang/LICENSE.TXT`、`llvm/clang-tools-extra/LICENSE.TXT`、`llvm/libc/LICENSE.TXT` |
| Google Benchmark（LLVM third-party） | `llvm/third-party/benchmark/` | **Apache License 2.0**；见 `llvm/third-party/benchmark/LICENSE` |
| Boost.Math（LLVM third-party） | `llvm/third-party/boost-math/` | **Boost Software License 1.0**；见 `llvm/third-party/boost-math/LICENSE` |
| LLVM 其他 third-party 目录（siphash、unittest 等） | `llvm/third-party/` | 保留各自目录中的原始许可证/许可证声明 |
| Zstandard（VSIX 运行时随包分发的 `zstd.dll`） | 打包时从 LLVM 运行时依赖复制 | **BSD-3-Clause**（以打包脚本复制的 `zstd-LICENSE.txt` 为准，打包后位于 VSIX 的 `native/` 下） |
| VS Code Extension API | 仅运行时由 VS Code 宿主提供，不随仓库分发 | 遵循 Visual Studio Code / Microsoft 的相关许可条款 |

上游 LLVM 的完整许可证、第三方组件声明与修改记录保存在：

- [llvm/LICENSE.TXT](llvm/LICENSE.TXT)
- [docs/third_party/README.md](docs/third_party/README.md)
- [docs/third_party/lock.json](docs/third_party/lock.json)
- [docs/third_party/patches/clangd-p3.patch](docs/third_party/patches/clangd-p3.patch)

打包脚本会校验并复制 LLVM 各子项目的许可证文本；分发 VSIX 或修改版 LLVM 源码时，请保留这些许可证与声明。

## 相关文档

- [代码查看与分析设计需求（草案）](docs/code-reading-requirements.md)
- [开发与架构](docs/development.md)
- [工程教训与排查](docs/engineering-lessons.md)
- [历史归档](docs/archive/index.md)
