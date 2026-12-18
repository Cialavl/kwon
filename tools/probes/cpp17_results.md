# Kwon 与 Clang 的 C++17 F12 对照

按引用位置统计，Kwon 给出的唯一目标和 Clang 引用的声明位置完全相同的比例为 **97.26%**。开发集和留出集都超过 95%。本次测量只覆盖下述项目内引用，不能用来估计完整 C++ 语义、模块或类型推导的覆盖率。

## 固定样本与结果

| 分组 | 文件数 | 可计分位置 | 正确 | 漏跳 | 错跳 | 多目标 | 一致率 |
|---|---:|---:|---:|---:|---:|---:|---:|
| [开发集](../build/cpp17_compare/confirmed/dev-stats.json) | 123 | 26,755 | 26,061 | 596 | 63 | 35 | 97.41% |
| [留出集](../build/cpp17_compare/confirmed/holdout-stats.json) | 34 | 3,499 | 3,365 | 103 | 25 | 6 | 96.17% |
| 合计 | 157 | 30,254 | 29,426 | 699 | 88 | 41 | 97.26% |

Clang 23.1.7 在 Windows x64 下对 [Abseil 20250814.1 源码](https://github.com/abseil/abseil-cpp/releases/tag/20250814.1) 执行 C++17 静态解析。压缩包 SHA-256 为 `1692f77d1739bacf3f94337188b78583cf09bab7e420d2dc6c5605a4f86785a1`，与 [Bazel 注册表](https://raw.githubusercontent.com/bazelbuild/bazel-central-registry/main/modules/abseil-cpp/20250814.1/source.json) 一致。`absl/` 的 809 个 .h 和 .cc 文件共约 25.6 万行。按 [参考脚本](cpp17_reference.py) 的文件名规则排除测试、模拟对象、模糊测试、基准、示例及依赖 gmock 的 status_matchers，选取 157 个 .cc 文件，共约 4.95 万行。所有文件均解析成功，137 个文件有可计分位置，另 20 个文件在当前配置下没有合格的引用。[解析选项与空文件清单](../build/cpp17_compare/reference.json)

按相对路径的 SHA-256 对 5 取模，余数为 0 的文件留出。使用 Clang 的 `-fsyntax-only` 和 JSON AST，过滤名称包含 absl 的声明树。提取 .cc 主文件中的 `DeclRefExpr` 和 `MemberExpr`，要求引用和目标在项目内都有可核对的同名标识符。相同引用位置去重，多实例化产生冲突目标的位置排除。排除了 8,361 个没有直接标识符位置的表达式节点、3,154 个没有项目内有效目标的节点和 162 个冲突位置。前两项在去重前计数。宏展开、运算符、类型名、系统库、头文件内部的使用点等未充分覆盖。

[对照脚本](cpp17_compare.py) 仅将源码、语言配置和查询坐标交给 Kwon 的编辑器接口。Clang 的目标数据只参与判分。文件路径、行、UTF-16 列必须同时一致，多个目标即使包含正确项也判失败。参考目标取 Clang AST 的实际引用声明，可能与 IDE 优先跳到函数体的偏好不同。另在隔离 VS Code 宿主中对四个文件按符号类别取首个样本，[20 项均通过](../build/cpp17_compare/host.json)。

## 差距分布

| 目标 | 正确 / 总数 | 一致率 |
|---|---:|---:|
| 参数 | 8,230 / 8,258 | 99.66% |
| 变量 | 11,117 / 11,218 | 99.10% |
| 字段 | 3,921 / 4,123 | 95.10% |
| 普通函数 | 3,091 / 3,264 | 94.70% |
| 成员函数 | 2,332 / 2,649 | 88.03% |
| 枚举值 | 627 / 634 | 98.90% |
| 非类型模板参数和结构化绑定 | 108 / 108 | 100.00% |

按文件位置另分，同文件为 23,601 / 23,834，约 99.02%。跨文件为 5,825 / 6,420，约 90.73%。成员函数的接收者类型、重载选择和跨头文件可见性仍是主要风险。头文件补充查找会在不止一个候选时放弃唯一定位，也可能受条件编译分支影响。[开发集差异](../build/cpp17_compare/confirmed/dev-errors.json) · [留出集差异](../build/cpp17_compare/confirmed/holdout-errors.json)

## 迭代与复现

开发集最初未提供编译数据库时为 [62.00%](../build/cpp17_compare/baseline/dev-stats.json)。提供相同包含目录与宏配置并处理编译器标注后为 [73.42%](../build/cpp17_compare/macro/dev-stats.json)。加入头文件索引后为 [91.98%](../build/cpp17_compare/headers/dev-stats.json)。修正深层目录、匿名 typedef 和字段归属后为 [96.03%](../build/cpp17_compare/owners/dev-stats.json)。首次留出集为 [94.60%](../build/cpp17_compare/owners/holdout-stats.json)。继续依据开发集修正误识别的数组赋值、友元声明、C++ 标准宏、const 成员和重载后，再次评估同一留出集。留出集总分参与停止判断，未依据其中具体错误调参。

[项目副本](../build/cpp17_compare/abseil-cpp-20250814.1) 和参考位置保留在 build 目录。从 mkvoc_type_probe 目录运行以下命令可复用参考数据并单独生成一份对照结果。脚本不构建、不链接、不运行 Abseil。

```powershell
$python = 'C:\No_Install_Apps\python\.pixi\envs\default\python.exe'
& $python -E -s -B -X utf8 .\cpp17_reference.py
& $python -E -s -B -X utf8 .\cpp17_compare.py replay dev holdout
```
