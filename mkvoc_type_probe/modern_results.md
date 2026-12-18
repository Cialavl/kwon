# Kwon 的 C++20 和 C++23 模板 F12 对照

本轮以 MSVC 浏览信息中可还原唯一位置、未标为变量模板实例化的项目内记录为主要对照，另用 Clang AST 独立检查。两种语言模式下的目标一致率均高于 95%。如果把指向实例化点的记录也当作定义，C++23 的一致率为 **90.60%**，低于 95%。这两种口径均保留在[结果汇总](../build/modern_cpp_compare/release/summary.json)中。

## 结果

| 参考位置 | C++20 正确 / 总数 | 一致率 | C++23 正确 / 总数 | 一致率 |
|---|---:|---:|---:|---:|
| MSVC 单一位置，含实例化点 | 1,684 / 1,724 | 97.68% | 1,562 / 1,724 | 90.60% |
| MSVC 单一位置，剔除实例化点 | 1,684 / 1,696 | 99.29% | 1,562 / 1,584 | 98.61% |
| Clang 单一位置 | 5,919 / 5,931 | 99.80% | 5,839 / 5,856 | 99.71% |
| 两个前端指向相同位置 | 940 / 945 | 99.47% | 780 / 785 | 99.36% |
| 合并去重，排除冲突和歧义 | 6,663 / 6,682 | 99.72% | 6,617 / 6,647 | 99.55% |

主要 MSVC 对照中，C++20 漏跳 11 处、位置不一致 1 处，C++23 漏跳 9 处、位置不一致 13 处。合并去重后，13,329 个位置中 13,280 个一致，39 个漏跳，10 个位置不同。结果按使用位置计数，重复实例化的同一位置只计一次。同一变量的多处使用分别计分，因此不能按此推断功能覆盖率。

### 分组和演进

| 样本 | C++20 的 MSVC 对照 | C++23 的 MSVC 对照 | C++20 合并 | C++23 合并 |
|---|---:|---:|---:|---:|
| 32 个视图文件 | 1,545 / 1,553 | 1,463 / 1,485 | 4,720 / 4,731 | 6,218 / 6,248 |
| 8 个追加文件 | 139 / 143 | 99 / 99 | 1,943 / 1,951 | 399 / 399 |

- 32 个视图文件按目录名的 SHA-256 整数对 5 取余，余数为 0 的 7 个文件单列。25 个开发文件的 [MSVC 初测](../build/modern_cpp_compare/baseline/dev-stats.json)为 1,294/1,391 和 898/1,028，修复后为 1,386/1,391 和 1,016/1,028。
- 7 个复测文件的[首次结果](../build/modern_cpp_compare/phase2/holdout-stats.json)为 159/162 和 421/457。修复后为 159/162 和 447/457。后续使用了这组的失败样本排错。
- 追加组在首次评分前没有参与调试。[首次评分](../build/modern_cpp_compare/confirmed/extra-stats.json)的 C++20 合并一致率为 1,853/1,951，约 94.98%。补齐标准库语言宏后恢复了 90 个位置，达到 99.59%。这组最终结果也是复测结果。
- 开发、复测和追加组的主文件与参考 JSON 组合摘要分别和各自首次评分相同。最终[重复评分](../build/modern_cpp_compare/repeat/summary.json)的汇总和逐项错误完全相同。没有 Kwon 文件加载失败或查询异常。

## 如何处理前端分歧

1. 两个前端都只做静态解析。MSVC 接受 39/40 个文件，Clang 接受 40/40 个文件。MSVC 在 [ranges_iterator_machinery](../build/modern_cpp_compare/STL-vs-2022-17.14/tests/std/tests/P0896R4_ranges_iterator_machinery/test.cpp#L1075) 第 1079、1092 行报 C2607。旧测试按 `__clang__` 或 `__EDG__` 选择不同的函数引用或指针断言，不能据此判定 MSVC 解析错误。[原始诊断](../build/modern_cpp_compare/runs/P0896R4_ranges_iterator_machinery/msvc.json)保留。此文件只报告 Clang 对照，命中 1,367/1,371，两边的条件分支存在差异。
2. MSVC 接受的文件中，`views_zip_transform` 和 `stream_iterators` 的 SBR 文件栈无法在本轮读取器中闭合，未使用它们的 MSVC 目标。最终有 37 个文件提供可用的 MSVC 记录。这是读取限制，不代表编译器拒绝了这两份源码。
3. SBR 某些变量模板记录指向实例化位置。读取器在 Kwon 查询前按符号类别 4 和修饰名前缀 `?$` 标记，C++20 有 28 个，C++23 有 140 个。这是针对所用格式的启发式分类，不保证每条均为错误位置。[views_chunk](../build/modern_cpp_compare/STL-vs-2022-17.14/tests/std/tests/P2442R1_views_chunk/test.cpp#L109) 第 116 行的 `same_as` 被指向第 109 行的另一次使用。保留这些记录的得分见表首行。
4. MSVC 有 35 个多目标位置，Clang 有 23 个，各自不计入该前端的单一位置分母。两边都有唯一目标、但位置不同的 4 个点全部在 [views_zip](../build/modern_cpp_compare/STL-vs-2022-17.14/tests/std/tests/P2321R2_views_zip/test.cpp#L29)。第 46 行的三个非类型模板参数在第 29 行声明，MSVC 浏览记录指向第 33 至 35 行。第 146 行的 `Size` 在第 131 行声明，MSVC 记录指向第 135 行。Kwon 和 Clang 都指向声明。这 4 个位置在 MSVC 列仍计不一致，在合并列排除。

## 代码变更与覆盖边界

- [语法适配](cpp23_syntax.py)保留带约束的 `auto` 和 `decltype(auto)` 的源码范围。遇到 `(f) ({…})` 被误读成转换且破坏类体的情况，验证恢复后的调用节点。预处理没有留下声明的行单独记录未附着的占位符，不凭词法匹配生成语法错误。
- [预处理](cpp_environment.py)在 MSVC 编译配置下模拟常见标准库头文件的 `_HAS_CXX17`、`_HAS_CXX20` 和 `_HAS_CXX23`，遵守已有宏定义。当前只模拟部分头文件宏。
- [符号绑定](cpp_symbols.py)、[构造函数跳转](cpp_navigation.py)和[源码查找](cpp_source_links.py)处理类内名称、枚举、头文件别名、零实参函数模板、隐式对象和 `constexpr` 对象的常量性。在没有模块导入的翻译单元内，能沿显式模板模板实参转发和单继承追踪静态成员。遇到多个不同目标就放弃这条推断。
- 按 Clang 的声明类别细分，C++20 非类型模板参数命中 171/174，C++23 命中 253/253。C++23 成员函数从 24/40 提升到 40/40，新增命中集中在两个文件、同一种转发模式。变量和普通参数在 Clang 样本中占多数。最终仍有 13 条源码解析器语法诊断，另有 54 个未附着占位符在 C++20 下的 `#if _HAS_CXX23` 分支。
- 内存用例覆盖模板转发到共同基类、不同实现、没有实例、编辑后重新绑定，以及既有重载和跨模块模板跳转。隔离 VS Code 1.150.0 加载已安装的 Kwon 0.4.0，通过 [32 个 F12 用例](../build/modern_cpp_compare/host.json)。宿主用例是有针对性的抽查。
- 未覆盖完整标准库声明、全部宏展开、头文件内部使用点、所有运算符或任意跨模块实例化。这组源码来自同一上游项目，分数仅适用于本轮可核对的 F12 目标。

## 输入与复现

上游为 [Microsoft STL 的 vs-2022-17.14 发布版](https://github.com/microsoft/STL/releases/tag/vs-2022-17.14)。本地归档 SHA-256 是 `848542F4D92EA157DEC5E66E1F71CDE28675B34982390430AD11FCEC0CD35BB0`。使用 [tests/std](../build/modern_cpp_compare/STL-vs-2022-17.14/tests/std) 下非死亡测试的 `P*_views_*/test.cpp`，追加 P0896R4 中名称含 iterator 的文件和 P2278R4 非视图文件。C++20 共 22 个主文件、12,711 行，C++23 共 18 个主文件、11,119 行。两个 zip 用例仅选择上游矩阵中的 TEST_FORWARD。

[MSVC 采集](modern_frontends.py)使用工具集 14.53.36930，按语言模式传入 `/std:c++20` 或 `/std:c++23`，使用 `/Zs /FR /permissive- /Zc:preprocessor`。[SBR 读取器](modern_sbr.py)只接受可识别的 3.0 行记录，并要求引用行与目标行的同名标识符各自唯一，排除同文件同行记录。这里测量的是 [MSVC 浏览信息](https://learn.microsoft.com/en-us/cpp/build/reference/building-browse-information-files-overview?view=msvc-170)推得的位置，未调用 Visual Studio 的 F12。

[Clang 采集](modern_clang.py)使用 Clang 23.1.7 的 `-fsyntax-only -Xclang -ast-dump`，核对主文件内能定位同名标识符的 DeclRefExpr 与 MemberExpr。两种前端使用相同的 MSVC 标准库头文件目录。未链接或运行下载项目。

[评分脚本](modern_compare.py)仅把源码、编译配置和查询位置交给 Kwon。返回一个目标且文件、行和 UTF-16 列全部匹配才算通过，漏跳、错跳和多目标都计失败。在本机 `mkvoc_type_probe` 下可复用现有前端记录重新评分。

```powershell
& 'C:\No_Install_Apps\python\.pixi\envs\default\python.exe' -E -s -B -X utf8 .\modern_compare.py replay dev holdout extra
```

[开发组差异](../build/modern_cpp_compare/release/dev-errors.json) · [复测组差异](../build/modern_cpp_compare/release/holdout-errors.json) · [追加组差异](../build/modern_cpp_compare/release/extra-errors.json) · [VS Code 宿主用例](host_tests/modern.js)
