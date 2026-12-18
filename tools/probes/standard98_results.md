# Kwon F12 同版本复测与 C++23 模板元项目

本轮目标为每组 F12 目标一致率至少 98%。按[上轮](standard_matrix_results.md)的合并去重口径，三个标准和新增反射项目均达标。单独对照 MSVC，C++17 和新增项目未达标。统计只覆盖能采集到项目内目标的位置，无法代表完整语言支持率。

## 主要结果

| 组别 | 改动前合并 | 改动后合并 | MSVC 单一目标，排除疑似实例化点 | Clang 单一目标 | 两者同意的目标 |
|---|---:|---:|---:|---:|---:|
| 同源码 C++17 | 96.60% | 2,955/2,998 · 98.57% | 718/737 · 97.42% | 2,734/2,761 · 99.02% | 497/500 · 99.40% |
| 同源码 C++20 | 95.25% | 3,255/3,308 · 98.40% | 952/971 · 98.04% | 2,967/3,004 · 98.77% | 664/667 · 99.55% |
| 同源码 C++23 | 95.18% | 3,413/3,462 · 98.58% | 1,027/1,046 · 98.18% | 3,104/3,137 · 98.95% | 718/721 · 99.58% |
| cpp-reflection C++23 | 94.39% | 1,842/1,870 · 98.50% | 574/611 · 93.94% | 1,758/1,773 · 99.15% | 466/466 · 100% |

保留全部 MSVC 单一目标，包括疑似实例化点时，依表中顺序得到 718/859（83.59%）、952/1,122（84.85%）、1,027/1,197（85.80%）、574/616（93.18%）。这四个数均低于 98%。

| 合并口径未命中 | 漏跳 | 目标不同 | 多目标 |
|---|---:|---:|---:|
| C++17 | 15 | 17 | 11 |
| C++20 | 15 | 17 | 21 |
| C++23 | 15 | 17 | 17 |
| cpp-reflection | 13 | 15 | 0 |

[本次汇总与版本指纹](../build/standard_matrix/final98/summary.json) · [同源码基线](../build/standard_matrix/verified/summary.json) · [反射项目基线](../build/standard_matrix/meta_base/meta-stats.json)

## 同源码与测试方法

[Microsoft STL vs-2022-17.14](https://github.com/microsoft/STL/releases/tag/vs-2022-17.14) 的 9 个文件按三种标准分别配置编译数据库。每个文件的三份内容逐字节相同。一次打开全部 27 个文档，在同一个索引中交替查询。即使行列相同，跳到其他标准的副本也算错误。

- Kwon 0.4.0，cxx-frontend 1.1.27。联合运行复用同一个语法工作进程。运行前后核对 42 个文件，包括后端、扩展入口、语法前端及本地 `std.ifc`。SHA-256 为 `70523da51d0454ff89eda45940e814e35eda827d4e6292d648cb4b0f410404ec`。
- MSVC 工具集 14.53.36930 使用 `/Zs /FR`，Clang 23.1.7 使用静态语法检查和 AST。复用已有参考并校验输入。没有链接或运行第三方程序。
- 每个源位置仅计一次，Kwon 必须唯一命中指定文件、行和 UTF-16 列。MSVC SBR 提供行记录，只采用使用行与目标行可分别唯一定位同名标识符的跨行或跨文件记录。在查询前依据符号类别 4 和修饰名前缀 `?$` 标出疑似实例化点。合并时排除同一前端多目标、两前端互相冲突及没有可用参考的位置，接受仅一方提供的唯一目标。各分母不同。[计分代码](modern_compare.py)
- 三种标准目标相同的 2,987 处均命中 2,948 处（98.69%）。去除这部分后，三组分别为 7/11、307/321、465/475，均低于 98%。按位置计分，重复断言多的文件权重较大。最终结果使用了排查期间看过的样本，属于复测。
- 相比上轮，三组各修复 61、106、120 个原失败位置，各新增两个漏跳，均是 [宏定义中的两处 value](../build/modern_cpp_compare/STL-vs-2022-17.14/tests/std/tests/VSO_0000000_type_traits/test.cpp#L19)。不同展开可指向不同类型，旧版命中的第 470 行无法作为所有展开的唯一声明。另有每组 16 处 MSVC 记录指向[第 729 行主模板](../build/modern_cpp_compare/STL-vs-2022-17.14/tests/std/tests/VSO_0000000_type_traits/test.cpp#L729)，Kwon 指向第 753 或 758 行偏特化，继续按目标不同计分。

[同源码逐文件结果](../build/standard_matrix/final98/shared-files.json) · [同源码差异](../build/standard_matrix/final98/shared-errors.json)

## C++23 模板元项目

[SculkCatalystMC/cpp-reflection](https://github.com/SculkCatalystMC/cpp-reflection/tree/c01c947de5bbc27f8d3b824420cefb3364df9fdb) 的 [CMake 配置](../build/meta23/cpp-reflection-c01c947de5bbc27f8d3b824420cefb3364df9fdb/CMakeLists.txt) 要求 C++23。固定提交 `c01c947de5bbc27f8d3b824420cefb3364df9fdb`，归档 SHA-256 为 `c27dbd6ee7c5222055ca4d0bfb530f148eb2b728e6e3a9cd6cfba259f7cafa40`。用原始 `test/main.cpp` 和 `test/test_properties.cpp` 作为静态解析入口，保留 Windows 宏 NOMINMAX、UNICODE，未开启可选格式适配器。两个入口在两套前端下均通过静态解析。

[采集程序](modern_meta_reference.py)合并了不同实例和翻译单元中的同一处引用，包含头文件内使用点。Clang 采集能回到项目源码的 DeclRefExpr 和 MemberExpr。共得到 1,912 个位置，排除 24 个两前端冲突、13 个 Clang 多目标和 5 个仅有疑似实例化记录的位置，剩余 1,870 个，分布在 17 个头文件和 2 个源文件中。其中 1,589 处在头文件里。跨文件子集为 169/175（96.57%），仍有 6 处差异。

24 处冲突中 Kwon 均与 Clang 一致。例如 [fixed_string.hpp 第 35 行](../build/meta23/cpp-reflection-c01c947de5bbc27f8d3b824420cefb3364df9fdb/include/sculk/reflection/fixed_string.hpp#L35) 的模板参数 `N` 声明在第 23 行，MSVC 浏览记录指向第 85 行的另一次使用。该现象只能说明浏览记录和源码目标存在分歧，不能据此推断 MSVC 编译器内部是否解析正确。

[原始参考](../build/meta23/reference.json) · [分文件统计](../build/standard_matrix/final98/meta-files.json) · [逐项差异](../build/standard_matrix/final98/meta-errors.json)

## 改动与复核

补充了条件声明作用域、宏参数和条件分支内查找、继承字段与方法、默认参数和引用限定的重载、显式实例化、跨文件模板成员定位。对部分 `void_t<decltype(...)>` 偏特化，按需读取现有 MSVC 标准库 IFC 获取成员或函数证据。该快照只辅助少数模式，不能完整代替每种语言模式的标准库环境。参考答案只供评分使用。

旧的 197 个文件中未新增失败位置。C++17 Abseil 按 Clang 单独计分为 29,859/30,254（98.69%），其中[复测组](../build/standard_matrix/final98/abseil/holdout-stats.json)为 3,447/3,499（98.51%）。[另 40 个 STL 文件](../build/standard_matrix/final98/stl/summary.json)的 C++20、23 合并结果分别为 6,674/6,682（99.88%）、6,621/6,647（99.61%）。[此前记录的 MSVC 静态断言及 SBR 读取限制](modern_results.md)仍然存在。

隔离 VS Code 1.150.0 宿主通过 `vscode.executeDefinitionProvider` 对[反射项目全部 1,870 处](../build/meta23/host.json)执行查询，命中 1,842 处，28 处失败的来源和返回位置均与后端一致。[同源码宿主抽查](../build/standard_matrix/host.json)通过 37/37。两次联合评分核对了总表、两份分文件统计与七份差异记录，结果一致。[第二次汇总](../build/standard_matrix/confirm98/summary.json)

在 `mkvoc_type_probe` 下可复用本机参考数据运行[联合评分](standard_matrix.py)，以新的标签保存结果。

```powershell
& 'C:\No_Install_Apps\python\.pixi\envs\default\python.exe' -E -s -B -X utf8 .\standard_matrix.py replay98
```
