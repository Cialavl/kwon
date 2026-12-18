# MSVC C++23 标准库 F12 复核，第 19 至 24 轮

**还剩 2,281 处无法跳转。** 原来的 2,944 处中有 663 处恢复跳转，包含 630 处重点表达式。新恢复的 663 处中，535 处与新增参照完全一致，12 处候选集合有差异，116 处缺少可靠参照。

**全量实际正确率未达到 99.9%。** 在 297,223 处均须跳到其他物理源码位置的要求下，只容许 297 处失败。单是前端提供且没有源码定义的符号就有 438 处。即便其余全部正确，这个分母下也最多达到 99.8526%。未把返回原地、虚拟文件、同名调用位置或未核验候选计为成功。

## 每轮结果

| 轮次 | 无落点总数 | 原 1,249 处中恢复跳转 | 其中新参照完全一致 | 原 1,154 处中新增完全一致 |
|---|---:|---:|---:|---:|
| 18 | 2,944 | 0 | 0 | 0 |
| 19 | 2,643 | 300 | 279 | 122 |
| 20 | 2,477 | 464 | 367 | 153 |
| 21 | 2,347 | 578 | 453 | 160 |
| 22 | 2,293 | 622 | 499 | 243 |
| 23 | 2,282 | 630 | 511 | 244 |
| 24 | 2,281 | 630 | 512 | 247 |

第 19 轮发现具体实例错误覆盖了 7 处 SafeInt 主模板绑定，已纠正。第 20 轮曾有复核样例将元组两个类型都设为 `long`，修正重复类型并重跑后才纳入结果。第 24 轮验证了固定维度 `mdspan:419` 到 `mdspan:51` 的跳转。当前 4,098 处跟踪位置里，已有新增编译器参照而仍然没有落点的数量为零。

## 如何理解正确率

| 口径 | 命中 / 总数 | 比例 |
|---|---:|---:|
| 有返回位置，未判断正误 | 294,942 / 297,223 | 99.2326% |
| 有参照，原始候选坐标完全一致 | 290,537 / 293,963 | 98.8345% |
| 有参照，沿用先前的声明身份和重载复核规则 | 293,854 / 293,963 | 99.9629% |
| 有参照，再扣除复核中出现新分歧的 25 处 | 293,829 / 293,963 | 99.9544% |
| 同样保守处理，全部查询留在分母 | 293,829 / 297,223 | 98.8581% |

按原复核规则，固定参照命中 291,275 / 291,289，第 18 轮补充参照命中 1,797 / 1,836，这次新增参照命中 782 / 838。三组互不重复。旧的 14 处差异虽与后续独立实例一致，仍按固定口径保留。原有 1,836 处中，39 处多出候选，38 处可由新实例完整解释，未给这 38 处加分。另有 25 处原本与旧参照相同，但新实例暴露了缺失的其他候选，在更保守的两行中扣除。

这些数值衡量有限配置下的观测与复核结果。不同模板实参可能选中不同声明，不能把已复核子集的一致率推断成所有实际使用场景的正确率。

## 剩余位置

- 原 1,249 处表达式恢复 630 处。新遍历在全部 630 处找到了物理声明，其中 512 处候选完全一致，111 处缺少调用绑定参照，7 处集合存在差异。差异位于 `flat_map:982`、`flat_set:540`、`xmemory:1489` 和 `xutility:2988–2989`。没有把仅有交集的情况算作一致。
- 剩下 619 处表达式中，37 处是 `cmath` 里的宏生成声明本身，25 处是 `random` 中只用于生成字符串的实参，557 处仍待解析。其余 1,662 个无落点位置按先前的分类包括 438 处前端符号、374 处同址、296 处只解析到自身、219 处属性、167 处未绑定、108 处缺注解、59 处所在单元有诊断及 1 处宏。
- 在不包含头文件的翻译单元里复查了上述 438 处及另 1 处宏。其中 328 处在 MSVC 和 LLVM 两套配置中都已定义，107 处只在 LLVM 中出现，包括 106 处 `__clang__` 和 1 处 `__has_builtin`。另外 4 处属于 `__type_pack_element` 和 `__make_integer_seq` 内建模板。
- 原先已有落点但缺少参照的 1,154 处均保留跳转，247 处新增参照完全一致，44 处多出候选，863 处仍缺少调用绑定证据。独立遍历确认其中 1,148 处的所有目标均为实体声明。加上这次恢复而仍未核验的 116 处，现有 979 处有返回但无可靠参照。

## 宿主复测

独立 Kwon Code 0.7.7 使用工作区的后端和 SDK 索引，最终 79 项检查通过。5 项执行实际跳转命令并检查文件、光标和标签页，其余检查定义接口，包括应当无结果的内建函数。用例在无扩展名文件切换为 C++ 后等待编辑器稳定，解决了测试中 `conj` 已给出正确目标但光标尚未移动的时序问题。未修改原版 VS Code、用户项目或 SDK，未链接或运行 C++ 样例。

## 全量范围

以 [第 18 轮](stl_f12_followup.md)的 297,223 处查询为固定分母。使用本机 MSVC 14.52.37025 的 C++23 模式。标准库入口和样例用 `/Zs /showIncludes` 检查，覆盖实际传递包含的 269 个文件。再单独检查 3 个替代头 `__msvc_inttypes.hpp`、`__msvc_math.hpp` 和 `__msvc_stdlib.hpp`。共 272 个文件。这是该 SDK 和配置下的全量基线，不能外推到所有架构、条件编译分支和用户自定义类型。替代数学头仍有编译器诊断，相关位置单列。样例编译有 C4244 数值转换和 C4996 弃用警告。

每轮都从 `Project.request` 查询实际定义，分为 276,578 处主测试和 20,645 处补充查询。位置按物理文件、行、UTF-16 列匹配，多个候选按集合比较。主测试的参照已做过重载复核，原始坐标一致率另列。每轮数字都是该轮快照，不累加。

## 索引如何变化

- [类型推导](cpp_sdk_types.py)沿别名、继承参数、重载返回值、嵌套偏特化和显式特化查找成员。保留只有前置声明的主模板，避免把递归 `tuple` 当成空元组。对直接断言、逻辑与、简单概念转发和由主模板及偏特化构成的特征做有限推导。
- [实例化语法树读取](cpp_instantiated.py)把完整 AST 中的成员引用和声明编号配对。跳过隐式声明，核对两端源码拼写，排除原地跳转。[MSVC 浏览记录读取](msvc_browse.py)也过滤把内建函数调用误记为声明的情况。
- [索引生成](build_std_dependent.py)结合常规配置和迭代器调试配置。新增[运算符](sdk_samples/operators.cpp)、[适配器](sdk_samples/adaptors.cpp)、[分配器和存储](sdk_samples/ownership.cpp)、[容器修改和协程](sdk_samples/mutations.cpp)实例。生成过程使用本地编译器，复用预编译头与按输入缓存的结果。F12 请求直接查询本地索引。未向索引写入测评答案。
- [新增参照](stl_trees.py)使用不同元素类型、独立包含上下文、MSVC 浏览记录及[单独的调试实例](stl_checked.cpp)。部分输入、编译器和提取逻辑共用，编译器之间也会产生不同的合法候选。[声明复查](stl_contexts.py)另遍历翻译单元，检查声明的精确拼写及仅供宏字符串化的参数。命中真实声明只证明地址存在，无法单独证明当前表达式应当选中它。

## 逐点数据

- [4,098 处待复核查询](../build/mkvoc_type_probe/stdlib-f12/native/round24/expressions.csv)与[分组统计](../build/mkvoc_type_probe/stdlib-f12/native/round24/expressions.json)
- [无跳转位置](../build/mkvoc_type_probe/stdlib-f12/native/round24/no_location.csv)、[有返回但缺少参照](../build/mkvoc_type_probe/stdlib-f12/native/round24/no_evidence.csv)、[新参照候选差异](../build/mkvoc_type_probe/stdlib-f12/native/round24/expression_differences.csv)
- [旧参照与新实例交叉复核](../build/mkvoc_type_probe/stdlib-f12/native/round24/rechecked.csv)、[物理声明复查](../build/mkvoc_type_probe/stdlib-f12/native/round24/contexts.csv)、[预定义宏检查](../build/mkvoc_type_probe/stdlib-f12/native/instantiation/predefined.csv)
- [主测试](../build/mkvoc_type_probe/stdlib-f12/native/round24-main/counts.json)、[补充查询](../build/mkvoc_type_probe/stdlib-f12/native/round24/summary.json)、[固定参照统计](../build/mkvoc_type_probe/stdlib-f12/native/round24/audit.json)、[宿主检查](../build/mkvoc_type_probe/voc-editor/stdlib.json)

## 复现

后续验证请使用 [SQLite 回归流程](f12_history.md) 自动记录、比对并检查合并条件。下面的分步命令用于检查原始测量过程。

在仓库根目录运行，复用现有 SDK 缓存和第 18 轮的固定参照。测评脚本不被编辑器加载。采用新的轮次名保留历史结果。

```powershell
$pythonExe = 'C:/No_Install_Apps/python/.pixi/envs/default/python.exe'
function Invoke-KwonStlCheck {
    param([string]$ScriptName)
    & $pythonExe -E -s -B -X utf8 -u "mkvoc_type_probe/$ScriptName.py" @args
    if ($LASTEXITCODE -ne 0) { throw $ScriptName }
}
Invoke-KwonStlCheck stl_msvc
Invoke-KwonStlCheck stl_predefines
Invoke-KwonStlCheck build_std_dependent
Invoke-KwonStlCheck stl_trees
Invoke-KwonStlCheck stl_f12 repeat24-main --reviewed
Invoke-KwonStlCheck stl_unresolved --folder repeat24
Invoke-KwonStlCheck stl_audit repeat24 --base repeat24-main
Invoke-KwonStlCheck stl_followup repeat24
Invoke-KwonStlCheck stl_locations repeat24
Invoke-KwonStlCheck stl_expressions repeat24
Invoke-KwonStlCheck stl_contexts repeat24
```
