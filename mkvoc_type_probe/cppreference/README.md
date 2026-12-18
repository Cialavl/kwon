# cppreference 示例工程

[打开 VS 工程](C:/Cpp_Libs/src/cppreference-20250209/KwonCppReference.vcxproj) · [来源清单](C:/Cpp_Libs/src/cppreference-20250209/manifest.json) · [固定测试集](../benchmarks/fixed_sources.md)

## 归档和输入

来源为 cppreference.com 贡献者编写的英文站 C++ 部分。使用[归档页](https://en.cppreference.com/cppreference:Archives)列出的 [PeterFeicht 2025-02-09 非官方快照](https://github.com/PeterFeicht/cppreference-doc/releases/tag/v20250209)。保留源码、页面地址、页内代码块序号及 SHA-256。原压缩包和生成物已移除。压缩包大小为 6,650,380 字节，首次获取后记录的 SHA-256 为 `ac50671a1f52d7f0ab0911d14450eb35e8c2f812edd0e426b2cd1e3d9db91d6f`。

`corpus.py` 从 C++ 目录和入口页提取标为 `cpp source-cpp` 的独立预格式化代码块，去除高亮标签，解码实体，规范化空白行和末尾换行。范围不含普通行内代码、API 声明表、输出文本、C 目录及归档后的更新。按规范化原文去重，每份文件的名字来自其内容哈希。同一示例在不同页面中的位置都可从报告跳转。

## 生成与使用

源文件和工程存放在 `C:/Cpp_Libs/src/cppreference-20250209/`。编译缓存和报告按需生成至 `build/cppreference/`。工具链为 VS 2026 MSVC 14.53.36930、Windows SDK 10.0.26100.0、LLVM 的 `llvm-objcopy` 及 Kwon 现有的 Node/WASM 前端。`Release|x64` 工程使用 NMake 构建命令，调用本项目的批量构建脚本。部分示例本来就展示不合法的代码，因此构建按每一份源码记录编译结果，单独处理无法链接的样例。编译器内部错误或工具链错误会中止构建。

在 kwon 根目录执行以下命令。`prepare` 核对固定源码并生成工程，已有项目可跳过。`build` 使用已有的逐文件编译记录。`analyze` 运行 Kwon 和独立的语法补充检查，再生成报告。使用 VS 的“生成”只执行 `build`。

```powershell
$python = 'C:\No_Install_Apps\python\.pixi\envs\default\python.exe'
$script = 'mkvoc_type_probe/cppreference/project.py'
& $python -E -s -B -X utf8 $script prepare
& $python -E -s -B -X utf8 $script build
& $python -E -s -B -X utf8 $script analyze
& $python -E -s -B -X utf8 $script grammar
```

`grammar` 使用 [N4950 文法快照](grammar.md)检查手写片段、组合分支、错误样例和现有归档源码，更新报告。该步骤不重新编译工程。

`src` 下的样例供对照阅读。构建会拒绝内容与清单不符的输入。新增定向样例应写在 `controls.py`。不要运行聚合的 EXE。该文件用于静态检查与链接验证，入口直接退出，不调度示例。工程没有运行任何示例，不能把生成 EXE 等同于运行行为正确。

## 历史结果（已清理生成报告）

| 阶段 | 结果 |
| --- | ---: |
| 扫描 C++ 页面 | 6,011 |
| 含标记代码块的页面 | 3,377 |
| 代码块 / 去重原文 | 5,816 / 5,552 |
| 去重原文行数 | 141,926 |
| MSVC 独立编译通过 / 未通过 | 3,183 / 2,369 |
| 最终参与链接的样例对象 / 外部符号未解析 | 3,116 / 67 |
| MAP 核对到的独立示例入口 | 2,697 |
| 原始样例完成 Kwon AST 和声明索引 | 5,552 / 5,552 |
| MSVC 通过且 Kwon 无语法诊断 | 3,179 / 3,183 |
| 同时无语法诊断和头文件诊断 | 3,173 / 3,183 |
| 编辑器无语法诊断且通过节点范围和名称检查 | 3,179 / 3,179 |
| 展开宏后按 N4950 严格接受 / 带诊断恢复 | 3,174 / 9 |
| 额外编译和 AST 检查 | 37 / 37 |

静态分析前后对照的初始基线为 3,147 份，0.5.0 和 0.6.0 均为 3,179 份。0.6.0 另检查父子范围、空节点、名称拼写及宏展开后的文法树。额外样例单独计数，包含模块分区、模块接口、消费者、宏参数和约束范围，未混入参考站样例或聚合 EXE。

### 如何解读

- 原始 `.cpp` 文件分别按 `cl /std:c++23 /c` 编译，Kwon 直接处理这些源文件。保留独立模式下的失败结果，避免拼接代码、预先补头文件或移除错误语句影响对照。MSVC 通过只能说明当前工具链接受，未通过也可能与片段不完整、标准版本或实现支持有关。
- [链接器脚本](link_samples.py)读取 MSVC 的 x64 大对象符号表，借助 [LLVM objcopy](https://www.llvm.org/docs/CommandGuide/llvm-objcopy.html) 给目标文件副本中的强外部定义加独立名称。保留导入和 COMDAT。未用强制链接选项。相同的内联实体和模板实例可能由链接器合并。部分编译单元只有声明，没有可保留的机器码。`linked.json` 列出每份对象、入口名和被排除的链接错误。
- 生成的报告默认显示 4 份 MSVC 能编译但 Kwon 有语法诊断的原文。列表支持按来源、AST 节点名称、编译诊断和链接状态筛选。点击源码文件名查看原文，点击 MSVC 列查看逐文件日志。节点筛选包含错误恢复产生的节点，覆盖统计只采用无语法诊断的树。标准头文件缺失和警告分列处理。
- Kwon 使用的前端列出 221 类节点。无语法诊断的归档样例观察到 202 类，加补充样例为 206 类。仅计算同时通过 MSVC 和 Kwon 语法筛选的输入，加补充样例为 203 类。剩余节点包含厂商扩展和内部表示。前端节点和 [C++23 草案 N4950 附录 A](https://timsong-cpp.github.io/cppwp/n4950/gram) 的文法产生式没有一一对应关系。本报告不宣称 C++23 语法全覆盖，也未测 F12 一致率或可执行行为。
