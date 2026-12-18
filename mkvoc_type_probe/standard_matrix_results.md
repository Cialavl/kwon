# 同一份 Kwon 后端的 C++17、20、23 F12 联合复测

同源码对照中，三种模式按 MSVC 可核对目标和合并去重目标统计，都达到此前约定的 95%。保留 MSVC 疑似变量模板实例化位置时，三组均低于 95%。本轮只测 F12 引用定位，无法据此推断完整 C++ 语义支持率。

Kwon 扩展版本 0.4.0，C++ 前端 cxx-frontend 1.1.27。最终后端与前端文件集合的 SHA-256 为 `b1e34c37db87af042e332d9cc4964e93fbf18a895a220a850e94cd36c7ced5b7`。同一次运行始终使用一个语法工作进程，前后校验了 38 个文件。已安装扩展的两个 JavaScript 文件和仓库副本内容一致。[结果和逐文件摘要](../build/standard_matrix/verified/summary.json)

## 同源码对照

从 [Microsoft STL 的 vs-2022-17.14 版](https://github.com/microsoft/STL/releases/tag/vs-2022-17.14) 中选择使用 usual_matrix.lst、没有额外 /D、包含模板和两个标准版本开关的 9 个非死亡测试文件，共 5,012 行。三个标准的主文件逐字节相同，分别有独立的 compile_commands.json。MSVC 工具集 14.53.36930 和 Clang 23.1.7 静态解析均接受全部 27 组输入。Kwon 把 27 个文档放在同一索引中交替查询，返回到其他标准副本的路径也算错误。

| 参考目标 | C++17 | C++20 | C++23 |
|---|---:|---:|---:|
| MSVC 单一目标，含疑似实例化点 | 704/859 · 81.96% | 935/1,122 · 83.33% | 1,002/1,197 · 83.71% |
| MSVC 单一目标，剔除疑似实例化点 | 704/737 · 95.52% | 935/971 · 96.29% | 1,002/1,046 · 95.79% |
| Clang 单一目标 | 2,688/2,761 · 97.36% | 2,877/3,004 · 95.77% | 3,008/3,137 · 95.89% |
| 两前端都指向同一位置 | 496/500 · 99.20% | 661/667 · 99.10% | 715/721 · 99.17% |
| 合并去重 | 2,896/2,998 · 96.60% | 3,151/3,308 · 95.25% | 3,295/3,462 · 95.18% |
| 仅比较三种标准都有且目标相同的位置 | 2,889/2,987 · 96.72% | 2,849/2,987 · 95.38% | 2,849/2,987 · 95.38% |
| 其余合并位置 | 7/11 · 63.64% | 302/321 · 94.08% | 446/475 · 93.89% |

计分要求返回唯一且完全相同的文件、行和 UTF-16 列。合并列沿用[原对照规则](modern_results.md)，排除多目标及两个前端位置冲突的记录，接受只有一方能提供的唯一目标。MSVC 的 SBR 是行记录，只纳入使用行和目标行都能唯一定位同名标识符的跨行位置。依据符号类别 4 和修饰名前缀 `?$` 分出 122、151、151 个疑似变量模板实例化位置，分类在调用 Kwon 前完成。该规则有局限，所以同时保留含这些位置的分数。

| 合并结果 | 正确 | 漏跳 | 目标不同 | 多目标 |
|---|---:|---:|---:|---:|
| C++17 | 2,896 | 36 | 17 | 49 |
| C++20 | 3,151 | 79 | 17 | 61 |
| C++23 | 3,295 | 87 | 17 | 63 |

[首轮同源码结果](../build/standard_matrix/first/summary.json)为 95.26%、93.68%、93.65%。修复类模板匿名参数占位、枚举值偏特化匹配、无项目头文件时的成员定位及 MSVC 特性宏后，重新运行了所有组。因此这 9 个文件的最终得分属于复测。采用按位置加权的统计方式，单个大量重复断言的文件会影响整体分数。[分文件结果](../build/standard_matrix/verified/shared-files.json) · [完整差异](../build/standard_matrix/verified/shared-errors.json)

### 核实过的分歧

- 三种标准各有 16 处 [type_traits](../build/modern_cpp_compare/STL-vs-2022-17.14/tests/std/tests/VSO_0000000_type_traits/test.cpp#L729) 的跳转差异。MSVC 浏览记录指向第 729 行主模板，Kwon 对匹配的枚举实参分别指向第 753、758 行偏特化。均保留为目标不同。
- [equal_family](../build/modern_cpp_compare/STL-vs-2022-17.14/tests/std/tests/GH_000431_equal_family/test.cpp#L631) 在 C++20 和 C++23 的 MSVC 分支把 assert2 定义为空宏，Clang 分支仍有表达式。Kwon 使用 MSVC 预处理配置，这两组各有 40 个 Clang 位置落在被消去的代码中，仍计为漏跳。这解释了三种标准共用位置的 40 个命中差额。
- [iostream_exception](../build/modern_cpp_compare/STL-vs-2022-17.14/tests/std/tests/GH_001858_iostream_exception/test.cpp#L518) 仍有依赖标准库表达式和 void_t 的变量模板偏特化无法选出唯一目标。排除三个标准的共同位置后，各自剩余子集也仍未达到 95%。

## 原有样本的同期复测

| 模式 | 原样本 | 参考 | 正确 / 总数 | 一致率 |
|---|---|---|---:|---:|
| C++17 | 157 个 Abseil 文件 | Clang | 29,427 / 30,254 | 97.27% |
| C++20 | 22 个 STL 文件 | MSVC 与 Clang 合并 | 6,663 / 6,682 | 99.72% |
| C++23 | 18 个 STL 文件 | MSVC 与 Clang 合并 | 6,617 / 6,647 | 99.55% |

这 197 个文件复用原有参考数据，按标准检查编译配置并核对各组输入摘要。C++17 比首轮多命中一处，20 和 23 的汇总不变。先前 40 个 STL 文件中的一个 MSVC 静态断言失败和两个 SBR 读取限制仍然适用。[C++17 开发组](../build/standard_matrix/verified/abseil/dev-stats.json) · [C++17 复测组](../build/standard_matrix/verified/abseil/holdout-stats.json) · [C++20 和 23 汇总](../build/standard_matrix/verified/stl/summary.json)

隔离的 VS Code 宿主在一个工作区内同时打开 27 个文档，从每个文件选首个前端一致的位置及相较较低标准新增的首个一致位置，去重后通过 37/37。分别为 C++17 的 9 项、C++20 的 15 项、C++23 的 13 项。[宿主记录](../build/standard_matrix/host.json) · [用例](host_tests/standards.js)

## 复现

最终版本连续运行两次。[重复运行汇总](../build/standard_matrix/repeat/summary.json)、同源码分文件统计和六份逐项差异均与第一次最终运行完全相同。

[参考采集](standard_corpus.py)仅做静态解析，没有链接或运行第三方程序。[联合评分](standard_matrix.py)可直接复用已有参考，在 mkvoc_type_probe 目录下运行以下命令会将结果另存至 build/standard_matrix/replay。

```powershell
& 'C:\No_Install_Apps\python\.pixi\envs\default\python.exe' -E -s -B -X utf8 .\standard_matrix.py replay
```
