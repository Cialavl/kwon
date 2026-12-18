# MSVC C++23 标准库 F12 初始基线

后续八轮验证见 [Kwon 0.7.7 标准库跳转复核](stl_f12_audit.md)。本页保留修改前的分组和统计。请保留原始 residual 目录，复测使用新的输出名。

测试采用本机 14.52.37025 工具集、x64、C++23、静态 CRT、NDEBUG。清单取自 `modules/std.ixx` 与 `include/__msvc_all_public_headers.hpp`，包含 112 个无扩展名的公开头。用 MSVC `cl /Zs /showIncludes` 验证头文件和实例化样例，实际包含的 269 个微软头文件全部进入检查。另扫了 3 个供 MSVC 前端使用的替代实现头，共 272 个文件。13 个文件未产生可比较的引用。检查范围为当前配置下的头文件，没有遍历所有宏组合、CPU 架构或独立的标准库模块二进制。

## 一致率

Kwon 以独立文档加载各头文件，逐点调用编辑器后端 `Project.request` 的 `definition` 操作。比较完整的目标集合，每个目标由文件、行号与 UTF-16 列号确定。漏跳、错跳、增减候选、请求异常都算差异。列号和行号在 CSV 中从 1 开始，JSON 中从 0 开始。

| 检查范围 | 位置数 | 复核后差异 |
|---|---:|---:|
| 宏展开 | 50,282 | 0 |
| 模板引用与模板参数 | 59,863 | 0 |
| 重载 | 17,495 | 0 |
| 实例化事件追加 | 30 | 0 |
| 未参与建索引的类型追加 | 1,832 | 0 |
| 表达式与宏限定名复查追加 | 541 | 0 |
| 其他可定位引用 | 146,535 | 0 |
| 合计 | 276,578 | 0 |

其中有 93,984 个位置存在跨文件目标。对照端从原始头文件读取 Clang 的标识符标注、预处理展开、实例化事件和光标引用。Kwon 使用预编译头、补充索引与在线重载筛选。两端共享 libclang 及部分提取代码，结果只能说明当前样本的一致性，不能据此估计独立于 Clang 的语义正确率。MSVC 提供语法检查与文件覆盖依据，未输出本次比较用的 F12 答案。

**保留所有重载候选时**，273,785 / 276,578 一致，约 98.9902%。差异为 2,793 个位置。按源代码中的调用实参与签名复核，1,966 处只有一个能接收单个实参的签名，827 处显式模板调用中的具名实参为左值。复核使用单独的源码签名读取与编译器实参绑定，不读取 Kwon 的预测。所有原始候选与筛选依据都在 [overloads.csv](../build/mkvoc_type_probe/stdlib-f12/native/overloads.csv)。不做此项复核时，原始集合一致率低于 99.9%。

在 `noexcept` 等上下文中，光标可能只命中外层声明。复核时要求真实引用或单独的命名空间查找证据。例如 `_RANGES begin(_Range)` 的目标是范围定制点对象。不能确认的外层同名声明不充当参照。模板依赖名在不同实参下可能有多个实现，例如 `_Traits::_Allocate` 要同时保留默认和并行分配策略的可见实现。

## 对照端未给出可靠目标的位置

排除条件编译跳过的范围、预处理指令及标注为方法声明的标识符后，另外发出 20,645 次 F12 请求。18,678 处没有返回位置，1,967 处给出了位置，但无法确认正确性。此组包含没有物理源文件的内建宏、宏参数、未实例化的依赖名和部分声明，不能将每个位置都视作有效引用，也不能把它们计为命中。无结果中频繁出现的名称有 `size_t` 596 处、`_Myval2` 520 处、`size` 351 处和 `_Ptr` 264 处。

- [统计与诊断](../build/mkvoc_type_probe/stdlib-f12/native/summary.json)
- [按文件分组](../build/mkvoc_type_probe/stdlib-f12/native/by-file.csv)
- [无对照且无法跳转的行列清单](../build/mkvoc_type_probe/stdlib-f12/native/no-location.csv)
- [全部无对照位置与 Kwon 实际返回值](../build/mkvoc_type_probe/stdlib-f12/native/unverified.csv)
- [有对照的漏跳、错跳和候选差异](../build/mkvoc_type_probe/stdlib-f12/native/failures.csv)

## 修复与限制

第一轮使用原先的 254 文件清单，246,702 个位置中有 28,123 处漏跳、2,058 处错跳和 2,946 处集合差异。此后根据 MSVC 原生包含清单增补了头文件并扩展证据来源，前后分母不同。原始逐文件结果保存在 [baseline](../build/mkvoc_type_probe/stdlib-f12/baseline)。

- 为 MSVC 标准库单独建立不含 LLVM 替代头的预编译头，保留精确的宏展开和拼写位置。
- 对整个头文件做标识符绑定，从声明追到定义，补充模板别名、偏特化基类以及依赖表达式的位置。
- 对容器、范围和其他标准库模板使用不同元素类型实例化。只有两组类型给出同一个位置才写入补充索引。另取两组类型从源码重解析验证。同一个名字在不同上下文中出现不同的有效绑定时保留候选。
- 单独分析额外的 `__msvc_math.hpp` 时，Clang 对 MSVC 专用内建函数报告 22 条诊断。仅计入能验证源码位置的绑定。微软原生聚合输入和样例通过 MSVC 语法检查。

## 复现

从仓库根目录运行以下 PowerShell 命令。仅使用本机已有的工具链、分析库和离线配置。所有缓存与报告都在仓库的 build 目录下。

```powershell
$pythonExe = 'C:/No_Install_Apps/python/.pixi/envs/default/python.exe'
function Invoke-KwonStlStep {
    param([string]$ScriptName)
    & $pythonExe -E -s -B -X utf8 -u "mkvoc_type_probe/$ScriptName.py" @args
    if ($LASTEXITCODE -ne 0) { throw $ScriptName }
}
Invoke-KwonStlStep build_std_headers
Invoke-KwonStlStep build_std_instances
Invoke-KwonStlStep build_std_expressions
Invoke-KwonStlStep stl_reference
Invoke-KwonStlStep stl_msvc
Invoke-KwonStlStep stl_review
Invoke-KwonStlStep stl_f12 recheck-main --reviewed
Invoke-KwonStlStep stl_unresolved --folder recheck
Invoke-KwonStlStep stl_audit recheck --base recheck-main
```
