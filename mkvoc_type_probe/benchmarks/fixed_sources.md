# 固定测试源码和功能验证

[锁定清单](fixed_sources.json)记录 30 个版本的源码，存放在 [C:/Cpp_Libs/src](C:/Cpp_Libs/src)。按当前扩展名和 STL 无扩展名头文件统计共 84,584 份文件。数字表示输入规模，不代表已核实的 F12 查询数。清单检查不编译或执行第三方代码。

## 如何使用

在 Kwon 仓库根目录运行，省略名称时核对整份清单。只有所选集合全部通过才输出结果，目录名和集合名称可能不同。

```powershell
$pythonExe = 'C:/No_Install_Apps/python/.pixi/envs/default/python.exe'
$script = 'mkvoc_type_probe/benchmarks/fixed_corpus.py'
& $pythonExe -E -s -B -X utf8 $script glaze-43b175e7 cppreference-20250209
& $pythonExe -E -s -B -X utf8 $script --files STL-vs-2022-17.14
```

[检查脚本](fixed_corpus.py)按相对路径排序，对路径和每份源文件的原始字节摘要再做 SHA-256。新增、改名、缺失、同长度修改和版本变化都会使检查失败。Git 集合另查 HEAD 和 Boost 子模块固定提交。构建脚本和其他非源码资产未计入源码摘要。固定结果比较时应另记目标、宏、工具链和编译参数。升级时另建不同名称的快照，避免更新旧目录或覆盖旧锁。清单本身不为任何代码位置生成正确答案。

## 范围

- 新取 23 个浅克隆及 158 个 Boost 库工作树，复用 SDL3 和 FunASR。工作树以代码、构建文件和授权材料为主，未保证所有项目可离线独立构建。CTranslate2 的两个安装配置共用同一份代码。不同提交的 llama.cpp 各自保留。
- OpenBLAS 和 PaddleOCR 使用与安装版本相近的固定快照，原 SDK 的精确提交尚未证实。tvlib 缺少可核实来源。g2pk2 和 tojyutping 的本地安装是数据。
- 从旧缓存迁入 Abseil 20250814.1、Microsoft STL 17.14、Glaze、cpp-reflection 和 cppreference，保留源码、必要构建文件及来源记录。旧压缩包、比较缓存、生成报告、VS 中间目录和聚合 EXE 已移除。[已验证的 SQLite 基线](../../build/mkvoc_type_probe/f12-history/verified.sqlite3)单独保留。旧版本的盲测脚本有自己的后端指纹限制。
- [课程](../learn_f12.md)、[mkvoc](../voc_f12.md) 和 MKUI 只做当前版本功能验证，报告与固定测试集分开，不能将源文件变化造成的行号漂移算成回归。[定向检查](test_fixed_corpus.py)使用临时样例和模拟报告，不读取真实动态项目。
