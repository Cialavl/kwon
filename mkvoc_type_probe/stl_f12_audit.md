# Kwon 0.7.7 的 MSVC C++23 标准库 F12 复核

八轮修复后，在有编译器参照的 291,289 处，291,275 处符合复核规则，**一致率为 99.9952%**。另外 5,934 处没有可靠的自动参照。现有证据不足以证明全部 297,223 处的实际正确率达到 99.9%。

## 如何读这些数字

| 统计方式 | 一致数 / 分母 | 比例 |
|---|---:|---:|
| 原始目标集合逐文件、行、UTF-16 列完全相同 | 287,958 / 291,289 | 98.8565% |
| 复核同一声明和可行重载后 | 291,275 / 291,289 | 99.9952% |
| 单看这次新取得参照的部分 | 14,697 / 14,711 | 99.9048% |
| 把全部未核验项都保留在分母里，仅计自动复核通过的位置 | 291,275 / 297,223 | 97.9988% |

最后一行表示已获支持的比例。它不估算其余位置的真实正确率。按全部位置计算，99.9% 最多允许 297 处差异，仅无物理定义的宏相关位置已有 436 处。编译器内建宏和没有实参的模板依赖名无法一概强制落到某一个源码地址。

保留了[上一轮的原始检查口径](stl_f12_results.md)。276,578 个已建立参照的位置全部复测通过，包括 50,282 个宏位置和 59,863 个模板位置。原始候选集合与复核结果的差别来自先前的 2,793 次重载签名复核，以及本轮 513 次相同声明身份确认和 11 次仅有一个候选接受单实参的核验。完整结果见[固定样本统计](../build/mkvoc_type_probe/stdlib-f12/native/round8/audit.json)和[原始重载清单](../build/mkvoc_type_probe/stdlib-f12/native/overloads.csv)。

## 原来的 20,645 处

| 初始状态 | 复核后情况 |
|---|---|
| 18,678 处没有位置 | 14,350 处现在能返回目标。其中 12,807 处与自动参照一致，14 处仍有目标差异，1,529 处有目标但证据不足。仍有 4,328 处没有目标。 |
| 1,967 处已有位置 | 1,890 处取得自动参照，其中 1,757 处原本一致，133 处已修正。剩余 77 处逐项查阅源码，54 处原结果有依据，11 处已修正，12 处取决于具体实例。人工复核没有加入上表的自动分数。 |

原有 1,967 处中，合计 1,811 处原结果有依据，144 处差异已修正，12 处待确定。实际改变了 151 个位置的候选集，包含 7 处暂时不能核定全部候选的 SafeCastHelper::Cast。其余 5 处涉及依赖实参查找、迭代器类型和模板有效性检测。

| 回归轮次 | 补充组有目标 | 补充组无目标 |
|---|---:|---:|
| 初始 | 1,967 | 18,678 |
| 1 | 15,532 | 5,113 |
| 2 | 15,933 | 4,712 |
| 3 | 16,221 | 4,424 |
| 4 | 16,229 | 4,416 |
| 5 | 16,231 | 4,414 |
| 6 | 16,250 | 4,395 |
| 7 | 16,271 | 4,374 |
| 8 | 16,317 | 4,328 |

### 剩余问题

- 4,328 处无目标。436 处是没有物理定义的宏相关位置，334 处是宏生成参数，219 处是属性或上下文关键字，51 处是内建符号，306 处能读到符号身份但没有另一个可确认的位置。其余 2,982 处待解，包含 1,530 个成员表达式和 642 个声明引用表达式。分类沿用原始游标，不能推断这 2,982 处都有唯一正确落点。
- 1,606 处虽有返回位置，但没有自动参照。此组包含上述 77 处人工核查项。同名查找或两个工具的模糊搜索结果相同，均不能单独确认为命中。
- 固定样本剩下 13 处候选集合部分一致和 1 处目标不重合，涉及 put、get、max、isInt、Cast。部分差异随样例的整数种类而变化。将完整输入输出算术类型同时加入对照样例后，[扩展口径](../build/mkvoc_type_probe/stdlib-f12/native/round8/extended/audit.json)还剩 6 处差异。主表保留扩展流样例前的固定参照。
- 单头文件解析时，部分内部头缺少父头提供的前置声明。建索引时丢弃了有错误的 4 个断言视图、2 个调试视图和 16 个补齐后续头文件的视图。这些视图存在重叠。三个单独的替代头也进入测试，其中 __msvc_math.hpp 出现 22 条 clangd 内建函数诊断，相关结果没有用作强参照。

### 可定位的例子

- ranges 第 6719 行的 _Parent->_Stride 指向父视图的第 6685 行。第 6712 行是迭代器自己的同名字段。
- safeint_internal.h 第 997 行的 SafeIntOnOverflow 在已实例化的默认策略下指向 safeint.h 第 302 行。原先跳到了另一处调用。
- thread 第 314 行的 _Parse 跟随声明找到 format 第 3712 行的定义。
- ranges 第 4783 行的 get 保留 27 个可见候选，排除了后来引入的 8 个 variant 重载，补回 using 引入点。
- variant 第 491 行的 _Tail 在两种存储偏特化中有对应字段，F12 提供第 349 和 384 行。

## 测试范围与复现

本机工具集 MSVC 14.52.37025，x64、静态 CRT、C++23。MSVC /Zs 和 /showIncludes 检查标准库汇总入口及样例，真实包含清单 269 / 269，另列 3 个替代实现头，共 272 个文件。没有链接或运行样例。Kwon 后端逐点调用 Project.request 的 definition 操作。在独立 Kwon Code 副本里安装了 [0.7.7 VSIX](../build/mkvoc_type_probe/vscode/kwon-cpp-ifc-0.7.7.vsix)，隔离扩展宿主的 [22 个检查](../build/mkvoc_type_probe/voc-editor/stdlib.json)通过。未改动主 VS Code 安装。完整语料在后端请求层测试，宿主仅做针对性验证。

对照用 clangd 23.1.7 的合并头视图和符号身份、启用内部断言的源文件 AST、额外类型实例化。扩展检索使用头文件本身、补齐声明的翻译单元、宏拼写位置、接收对象的类型与基类、真实实例化信息。索引生成器没有读取回归答案，双方共享 LLVM 前端和部分实例化提取代码。MSVC 提供编译检查和包含文件范围，不能充当每个位置的 F12 真值。当前配置未穷举不同平台、宏和用户提供的模板特化。

保留原始 residual、reviewed 及 audit 目录。以下命令复用本机环境和已有对照数据。首次建索引还依赖 build/mkvoc_type_probe/stdlib-f12/clang-tools/clangd.exe 及已有的 SDK 预编译头。

```powershell
$pythonExe = 'C:/No_Install_Apps/python/.pixi/envs/default/python.exe'
function Invoke-KwonHeaderStep {
    param([string]$ScriptName)
    & $pythonExe -E -s -B -X utf8 -u "mkvoc_type_probe/$ScriptName.py" @args
    if ($LASTEXITCODE -ne 0) { throw $ScriptName }
}
Invoke-KwonHeaderStep stl_msvc
Invoke-KwonHeaderStep build_std_dependent
Invoke-KwonHeaderStep stl_f12 recheck-main --reviewed
Invoke-KwonHeaderStep stl_unresolved --folder recheck
Invoke-KwonHeaderStep stl_audit recheck --base recheck-main
```

### 逐点清单

- [全部补充位置和各路参照](../build/mkvoc_type_probe/stdlib-f12/native/round8/review.csv)
- [原有 1,967 处逐项结果](../build/mkvoc_type_probe/stdlib-f12/native/round8/previous.csv)和[77 处源码复核记录](../build/mkvoc_type_probe/stdlib-f12/native/round8/manual.csv)
- [14 处固定参照差异](../build/mkvoc_type_probe/stdlib-f12/native/round8/differences.csv)
- [4,328 处无目标清单](../build/mkvoc_type_probe/stdlib-f12/native/round8/missing.csv)
- [5,934 处无自动参照清单](../build/mkvoc_type_probe/stdlib-f12/native/round8/unverified.csv)
