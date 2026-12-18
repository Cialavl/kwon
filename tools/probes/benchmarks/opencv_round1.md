# OpenCV 5.1.0 首轮静态扫描

2026-12-15，在 Windows 上用 Kwon 后端直接读本地源码。没有配置或构建 OpenCV，没有调用 cl.exe、执行示例或改动回归基线。F12 走语义服务的 definition 请求，含现有的 libclang 头文件分析路径，未计 VS Code UI 时间。

## 结果摘要

默认环境能生成绝大多数文件的语法树，但当前 Kwon 打开这些示例时没有自动收集各模块的 include 目录。测试脚本从源树收集 19 个目录后，跨文件 F12 命中 63/65。再明确给出一个功能宏，跨文件命中 65/65。这两步都没有读取编译数据库。实验输入仅在测试进程中生效。

| 后端环境 | 参数 | Mat 类型 | 函数 | 头文件 | 合计 | 请求耗时 P95 |
|---|---:|---:|---:|---:|---:|---:|
| [默认](../../build/mkvoc_type_probe/functional/opencv-5.1.0/default/f12.csv) | 16/16 | 0/8 | 0/36 | 0/21 | 16/81 | 1,283 ms |
| [源码目录](../../build/mkvoc_type_probe/functional/opencv-5.1.0/source_dirs/f12.csv) | 16/16 | 8/8 | 34/36 | 21/21 | 79/81 | 2,109 ms |
| [源码目录和单个宏](../../build/mkvoc_type_probe/functional/opencv-5.1.0/source_flag/f12.csv) | 16/16 | 8/8 | 36/36 | 21/21 | 81/81 | 2,163 ms |
| [模拟配置对照](../../build/mkvoc_type_probe/functional/opencv-5.1.0/configured/f12.csv) | 16/16 | 8/8 | 36/36 | 21/21 | 81/81 | 1,115 ms |

样本为 8 个 ImgProc 教程文件。每个文件取参数 argc、argv 的首次使用，指定类型和函数的首个使用点，以及直接包含的 OpenCV 头文件。定义目标为明确核对过的参数声明、类定义、对应重载的头文件声明或头文件起点。仅当后端返回唯一预期文件、行和 UTF-16 起始列时记为命中。位置清单在四组之间一致。每个文件新建 Project，延迟包含首查等待和后续查询，未包含打开文件耗时。单轮、小样本，不能外推为整个 OpenCV 的正确率或稳态延迟。

### 两处 imread

- `samples/cpp/tutorial_code/ImgProc/Morphology_1.cpp:36`
- `samples/cpp/tutorial_code/ImgProc/morph_lines_detection/Morphology_3.cpp:21`

两处都经 `highgui.hpp:46–49` 间接引入 `imgcodecs.hpp`。前者包含 `core.hpp`，而 `core/base.hpp:52` 请求快照中缺失的生成头 `opencv2/opencv_modules.hpp`。本机 SDK 的该文件第 21 行定义了 `HAVE_OPENCV_IMGCODECS`。在源码目录实验上仅增加该宏，两处均跳到源码 `modules/imgcodecs/include/opencv2/imgcodecs.hpp:386:18`。此实验用于验证分支条件，不能据此给所有项目默认打开该宏。

### 全部字面量头文件引用

[逐条结果](../../build/mkvoc_type_probe/functional/opencv-5.1.0/source-includes.csv)调用 Kwon 的 include_at。遍历文件中的单行字面量 `#include`，限 `opencv2/` 前缀，含条件分支，排除注释和宏形式。通过源树公开头文件路径独立核对，存在唯一目标的 2,829 处，默认命中 0，加入根目录 `include` 和 `modules/*/include` 后命中 2,829。另有 75 处没有唯一源码参照，单列。模拟配置的 SDK 还能找到其中 29 处，涉及两个生成头，未算作源码命中。

## 逐文件 AST 压测

[锁定版本](fixed_sources.json)的提交为 `e4f78fbcf1a773fbed69e14500e8b734963eb585`。校验 4,044 份锁定文件，集合 SHA-256 为 `f062a11618d47cef01cf6b344b948f11244221906258cdeffb53cece27e0a43f`。按 [扩展名](opencv_inputs.py)选取 C++ 源文件和头文件，包含示例、测试及第三方代码。总计 3,485 份、1,573,030 物理行，含注释和空行。

[原始统计](../../build/mkvoc_type_probe/functional/opencv-5.1.0/source/buffers.json)按默认 Windows C++23 环境独立构造每份文件的语法树和符号表，6 个工作进程共 68.435 秒，单文件 P95 为 455.884 ms。进程树[采样](../../build/mkvoc_type_probe/functional/opencv-5.1.0/source-memory.csv)的合计工作集峰值约 2,524 MiB，可能重复计入共享页。逐文件释放语法树，耗时和内存不代表全项目常驻索引。

| 分组 | 文件 | 物理行 | 生成 AST | 有诊断 | 无诊断 |
|---|---:|---:|---:|---:|---:|
| 第三方 | 782 | 381,960 | 781 | 475 | 306 |
| 测试、示例与工具 | 897 | 239,305 | 897 | 725 | 172 |
| 其他 | 1,806 | 951,765 | 1,806 | 1,253 | 553 |
| 合计 | 3,485 | 1,573,030 | 3,484 | 2,453 | 1,031 |

- 9,311,293 个节点，406,326 条声明。[诊断明细](../../build/mkvoc_type_probe/functional/opencv-5.1.0/source/diagnostics.csv)包括 254,140 条语法诊断和 4,252 条头文件诊断。缺少上下文会引起级联诊断，例如明确要求嵌入其他文件使用的 `test_onnx_conformance_layer_filter__openvino.inl.hpp` 单独扫描就有 19,764 条。不能将这些条目直接视为 OpenCV 的源码错误。
- [单文件复现](../../build/mkvoc_type_probe/functional/opencv-5.1.0/source/isolated.json)确认 `3rdparty/harfbuzz/llvm/hb-atomic.hh` 触发 Kwon 语法工作进程的 `RuntimeError: memory access out of bounds`，尚未修复。

### 可选依赖图对照

Kwon 现有批量依赖图入口 `cpp_dependencies.scan` 从编译数据库取得根文件和参数。本轮在隔离副本创建了 C++17、源码目录和本机 SDK 的模拟元数据，只读取选项，没有执行命令。它不反映具体目标的真实构建开关。[依赖图统计](../../build/mkvoc_type_probe/functional/opencv-5.1.0/dependencies.json)为 1,789 个根文件，2,911 个可达文件，7,192 条内部边，45 层、16 个循环分量。8 线程首次 11.464 秒，复用全部 2,911 份指令记录后 6.454 秒。未解析 1,374 处潜在头文件引用，涉及 557 个名字，含可选分支。此项与逐文件 AST 压测分开计时。

## 复现

在仓库的 `mkvoc_type_probe` 目录运行。默认只生成指纹清单、统计和隔离缓存，源码路径来自固定清单。

```powershell
$exe = 'C:/No_Install_Apps/python/.pixi/envs/default/python.exe'
& $exe -E -s -B -X utf8 -u benchmarks/opencv_inputs.py
& $exe -E -s -B -X utf8 -u benchmarks/opencv_buffers.py --jobs 6
& $exe -E -s -B -X utf8 -u benchmarks/opencv_headers.py
& $exe -E -s -B -X utf8 -u benchmarks/opencv_f12.py default
& $exe -E -s -B -X utf8 -u benchmarks/opencv_f12.py source_dirs
& $exe -E -s -B -X utf8 -u benchmarks/opencv_f12.py source_flag
```

可选的模拟配置对照单独执行。

```powershell
& $exe -E -s -B -X utf8 -u benchmarks/opencv_inputs.py --configured
& $exe -E -s -B -X utf8 -u benchmarks/opencv_headers.py --configured
& $exe -E -s -B -X utf8 -u benchmarks/opencv_f12.py configured
```
