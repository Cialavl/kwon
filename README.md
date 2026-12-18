# Kwon

[项目架构总图](docs/architecture.png) · [可缩放总图](docs/architecture.svg) · [clangd 工程索引详图](docs/clangd-architecture.png)

新对话先读 [项目交接](HANDOFF.md)、[当前基线与恢复步骤](docs/baseline-20261216.md) 和 [Clang 分阶段实施方案](docs/clang-plan.md)。

Kwon 面向 Windows、MSVC 和 C++ 模块工程，交付物为原版 VS Code 的 VSIX。打开 [Kwon.code-workspace](Kwon.code-workspace) 可以同时查看现有后端、IFC 读取器、扩展、新原生后端目录和测试工具。工作区只列目录，不改编辑器设置。以下命令均从本文件所在的根目录执行。

## 从哪里开始

排查问题或接续历史任务时，可先看[工程复盘与通用排错方法](docs/engineering-lessons.md)，其中包含最小对照用例、停止条件和历史报告的复核记录。

| 任务 | 入口 |
| --- | --- |
| 查看合并顺序、版本规则和发布条件 | [开发与版本管理](docs/development.md) |
| 查看已实现的 AST 和 F12 链路 | [当前架构](mkvoc_type_probe/architecture.md) |
| 开发原生后端 | [P3 构建、索引与验证](docs/native-p3.md) · [P2 历史回放](docs/native-p2.md) · [原生代码边界](src/README.md) |
| 阅读固定的上游源码 | [Clang 和 LLVM 入口及恢复](third_party/README.md) · [版本锁](third_party/lock.json) |
| 查询生产插件与测试记录 | [登记工具](tools/releases.py) · [测试版本](docs/releases/T20261216.1.json) · [生产包](docs/releases/R0.9.4.1.json) |
| 修改当前 VS Code 扩展 | [扩展目录](mkvoc_type_probe/vscode) · [扩展入口](mkvoc_type_probe/vscode/extension.js) |
| 查看 C++ 重构功能、交互和验收标准 | [代码重构设计需求（草案）](docs/refactoring-requirements.md) |
| 调试当前后端 | [语义服务](mkvoc_type_probe/semantic_server.py) · [纯源码模式](mkvoc_type_probe/cpp_source_navigation.py) |
| 追查 IFC 读取与求值 | [二进制分区](mkui_type_probe/ifc_reader.py) · [解码](mkvoc_type_probe/ifc_cpp.py) · [求值](mkvoc_type_probe/ifc_eval.py) |
| 选择用例、查看历史 | [测试目录](tests/README.md) · [旧实验索引](mkvoc_type_probe/README.md) |

## 版本查询

```powershell
$exe = 'C:/No_Install_Apps/python/.pixi/envs/default/python.exe'
& $exe -E -s -B -X utf8 tools/versions.py current
& $exe -E -s -B -X utf8 tools/versions.py list --suite opencv-fast
& $exe -E -s -B -X utf8 tools/versions.py show msvc-stl-cxx23 round44
```

`current` 显示源码摘要和扩展清单版本。旧批次显示 `legacy`，可查看原有证据，不会把今天的代码补记成当时执行的代码。新批次保存完整版本对应关系，具体范围见[测试入口](tests/README.md)。

## 保留的本地目录

- `build/` 存放构建输出、运行时依赖、已验证 SQLite 基线、版本归档和 VSIX。Git 不跟踪这些内容，**不可整体清空**。
- `codebuild/` 是 OpenCV 5.1.0 构建使用的源码副本。构建数据库记录了绝对路径，不移入 Kwon 的 `src/`。
- `out/` 留给 Visual Studio。外部固定源码仍按[原清单](mkvoc_type_probe/benchmarks/fixed_sources.json)从 `C:/Cpp_Libs/src` 读取。

[0.10.81 正式版](docs/native-p3.md)内含 clangd 23.1.7 和资源头，继续完善 MSVC C++23 STL 头文件内的导航（[迭代报告](docs/stl-navigation-iteration-20261217.md)），并增强 F12 转到定义的直接查询回退与日志。扩展从 CMake 和 MSVC 模块记录查找本机依赖库，将匹配目标的实现命令并入工程索引。每个受信任的本地工作区文件夹启动一个 clangd，同工程的不同目标共享后台索引，clangd 按资源分配 1 至 4 个后台工作线程，同时限制导入项多的编译单元。扩展传入 CMake 目标依赖和逐文件模块映射，clangd 按当前目标及其依赖查找声明和实现。从接口声明还可沿反向依赖定位使用该声明的实现。常规导航、类型定义、悬停、补全、大纲、语义着色和查找引用均使用 clangd。手动查看文法树、构建分支或执行 MSVC 检查时才启动本机 Python。正式扩展为 `kwon-local.kwon-cpp-ifc`。脚本直接使用独立的 `clangd-dev.exe`，详见[测试与部署隔离](docs/native-p3.md#dev-隔离)。