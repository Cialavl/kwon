# Kwon 0.8.8 · OpenCV 无构建信息扫描

2026-12-15。沿用[首轮](opencv_round1.md)的 OpenCV 5.1.0 固定快照，提交 `e4f78fbcf1a773fbed69e14500e8b734963eb585`。本轮所有工程路径来自快照本身，无 OpenCV SDK 路径、模拟编译数据库或测试脚本提供的功能宏。Kwon 仍会读取本机 Windows 工具链的标准头文件，按需调用 libclang 做静态分析。没有构建或运行 OpenCV。

## 导航

| 相同的输入 | 首轮默认 | 本轮常规命中 | 本轮条件候选 |
|---|---:|---:|---:|
| 函数参数 | 16/16 | 16/16 | 0 |
| Mat 类型 | 0/8 | 8/8 | 0 |
| 函数 | 0/36 | 34/36 | 2 |
| 头文件 | 0/21 | 21/21 | 0 |
| 合计 | 16/81 | 79/81 | 2 |

[81 个位置](../../build/mkvoc_type_probe/functional/opencv-5.1.0/auto/f12.csv)均返回预期文件、行和 UTF-16 起始列。[比对](../../build/mkvoc_type_probe/functional/opencv-5.1.0/auto/comparison.json)核对了输入指纹、每个位置和参照目标。8 个文件的普通后端 F12 查询耗时中位数 68.9 ms，P95 为 1,245 ms，包括初次等待头文件索引的开销。未测 VS Code 窗口交互时间。这个小样本不能代表整库跳转正确率。

`Morphology_1.cpp:36` 和 `Morphology_3.cpp:21` 中的 `imread` 都需要 `highgui.hpp` 的条件包含。快照缺少生成的 `opencv_modules.hpp`，无法确定该分支是否启用。Kwon 只在常规解析没有结果时，用独立的头文件分析上下文尝试 `HAVE_OPENCV_IMGCODECS=1`。两次都定位到 `modules/imgcodecs/include/opencv2/imgcodecs.hpp:386:18`，分别耗时 3,909 和 1,390 ms。响应带有 `kwonCondition`，前端会在状态栏提示假设条件。不会把此假设写入工作区、正式符号表或常规头文件缓存。

[单行字面量头文件检查](../../build/mkvoc_type_probe/functional/opencv-5.1.0/auto/includes.csv)另外遍历了全部 2,904 处 `opencv2/` 引用。2,829 处有唯一源码参照，全部命中。其余 75 处没有快照内参照且未跳转，包含缺少的生成头和可选模块。

## AST 和诊断

| 6 个工作进程，逐文件释放 AST | 首轮默认 | 自动发现 |
|---|---:|---:|
| C++ 文件与头文件 | 3,485 | 3,485 |
| 生成 AST | 3,484 | 3,485 |
| 无诊断文件 | 1,031 | 2,281 |
| 有诊断文件 | 2,453 | 1,204 |
| 头文件诊断 | 4,252 | 481 |
| 语法诊断 | 254,140 | 215,928 |
| 诊断总数 | 258,392 | 216,409 |
| AST 节点 | 9,311,293 | 11,889,863 |
| 声明 | 406,326 | 408,499 |
| 总耗时 | 68.435 s | 203.816 s |
| 合计工作集采样峰值 | 2,524 MiB | 2,446 MiB |

[全量统计](../../build/mkvoc_type_probe/functional/opencv-5.1.0/auto/buffers.json)覆盖 1,573,030 物理行。自动解析会递归处理更多头文件，耗时较高。同一轮中，加入按路径和文件版本缓存头文件指令等调整前，首次扫描为 334.406 s，机器负载及文件系统缓存也会影响单轮时间。

[逐文件诊断变化](../../build/mkvoc_type_probe/functional/opencv-5.1.0/auto/diagnostic-delta.csv)中，1,262 个文件清零，1,191 个文件两轮都有诊断，13 个文件新增诊断，1,018 个文件始终无诊断，1 个文件从解析失败恢复。筛选 change 列的 new 可查新增文件，例如 `cv_cpu_dispatch.h` 缺少 `cv_cpu_config.h`，`algorithm.cpp` 的诊断集中在包含预编译头的位置。需要继续核实宏展开及诊断位置。独立扫描还会把部分只能嵌入其他文件的代码片段当作独立翻译单元。生成语法树不等于语法和语义全部正确。

`3rdparty/harfbuzz/src/hb-atomic.hh` 的主树原本可以生成。构造歧义声明的备选表达式时，回映射的范围跨越预处理指令，拼接出含孤立 `#else` 的临时函数，语法工作进程报内存越界。已在备选表达式收集处排除跨指令的范围，保留主树。[单文件复测](../../build/mkvoc_type_probe/functional/opencv-5.1.0/auto/isolated-auto.json)得到 1,140 个节点、73 条声明、零诊断。

## 依赖图与刷新

[依赖图](../../build/mkvoc_type_probe/functional/opencv-5.1.0/auto/dependencies.json)自动发现 1,789 个根文件、3,083 个可达物理文件，按 31 种上下文展开为 4,561 个节点。8 线程首次 27.349 s，复用 3,083 份文件指令后 16.470 s，逐节点签名一致。仍有 1,541 处潜在头文件引用未解析，涉及 512 个名字，其中 7 处有多个候选。图保留不同预处理分支和同一文件的多份上下文，口径与上方字面量检查不同。

[7 项临时工程测试](test_source_index.py)通过。覆盖非标准目录和后缀、同名头及 CMake 目标、头文件新增与部分编译数据库接管和撤销、条件候选和显式禁用、无活动头时的条件包含、配置头更新、引号优先和未保存编辑。CMake 读取限于可静态解析的常见指令。当前分支探测只处理能单独尝试的简单宏，无法证明多宏组合、动态生成路径和任意构建脚本的最终配置。

## 复测

从 `mkvoc_type_probe` 目录运行，保留首轮目录和正式回归库。头文件检查沿用首轮的 `source-includes.csv`，比对脚本还需要首轮的 `source` 和 `default` 结果。前端包为本机专用 [VSIX 0.8.8](../../build/mkvoc_type_probe/vscode/kwon-cpp-ifc-0.8.8.vsix)，沿用工作区内的 Python 后端。

```powershell
$exe = 'C:/No_Install_Apps/python/.pixi/envs/default/python.exe'
& $exe -E -s -B -X utf8 -u benchmarks/opencv_inputs.py
& $exe -E -s -B -X utf8 -u benchmarks/opencv_buffers.py --auto --jobs 6
& $exe -E -s -B -X utf8 -u benchmarks/opencv_source.py
& $exe -E -s -B -X utf8 -u benchmarks/opencv_f12.py auto
& $exe -E -s -B -X utf8 -u benchmarks/opencv_compare.py
& $exe -E -s -B -X utf8 -u benchmarks/test_source_index.py
```
