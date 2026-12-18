# MSVC C++23 有源码目标的 F12 测试

这组回归测试固定使用 MSVC 14.52.37025 及同一份 Windows SDK 快照。全量后端测试与 VS Code 宿主的抽查分别统计。标准库的类型依赖名可能随模板实参和预处理配置而改变，结果只表示下面这批源码和预期集合的匹配率。

## 2026 年 12 月 17 日的 dev 复测

[微软完整展开和 Clang AST 对照](../../tests/clangd/stl23/README.md)与本节使用两条独立的输入路径。MSVC 先启用 C++23 和可常量求值的数学函数，dev Clang 对展开文件执行语义检查、AST 保存和重载。F12 回放继续使用原始头文件、原编译命令与固定历史坐标，未覆盖原始评分。

| 范围 | 原始结果 |
| --- | --- |
| [先测 2,106 个回退位置](../../build/dev/native/p3/stl-full/dev-regress-170/summary.json) | 2,087 完全相同，6 有交集，13 不重合，0 无跳转。单独[语义核对](../../build/dev/native/p3/stl-full/dev-regress-170/semantic.csv)记录 12 个内建定义和 1 个相同保护宏。 |
| [再测全部 297,223 个位置](../../build/dev/native/p3/stl-full/dev-round44-170/progress.json) | 262 个有查询的文件，单个 dev clangd，159.44 秒。644 空返回，692 仅原地，0 请求错误。上述回退组在全量上下文中为 2,087 完全相同、7 有交集和 12 个内建定义。 |
| [排除历史无独立目标后的 295,710 个位置](../../build/dev/native/p3/stl-full/dev-round44-170/delta.json) | 286,448 完全相同，5,610 有交集，1,299 有落点无历史参照，94 无有效跳转，2,259 无交集。94 个中 50 个有参照，另 44 个没有参照，其中有 13 个预期为空的反例。 |

全量中的 [2,259 个差异](../../build/dev/native/p3/stl-full/dev-round44-170/semantic.csv)包括 889 个相同 USR、504 个当前有效的宏、197 个主模板与特化关联、19 个直接绑定、15 个 Clang 内建符号、621 个待核实和 14 个拼写不一致。主模板与特化关联本身不足以证明实际实参匹配。相较 dev158，先前匹配的 26 个位置当前与历史目标无交集。完整回放保留这些差异。

[用微软展开的 AST 交叉核对](../../build/dev/native/p3/stl-full/dev-msvc23-170b/expanded-bindings.csv)只记录能唯一映射的直接引用。与历史目标重合的 289 项包含重声明或模板差异。结果与上表重叠，不能累加。没有把所有差异判为跳错，也没有将未核实的结果改判通过。

## 之前的 clangd 定向复测

在仓库根目录构建独立的测试服务。按 [P3 顺序](../../AGENTS.md)运行指定范围的脚本。`stl.js` 使用固定头文件清单，核对 6 个类型的声明和类体共 12 个位置。`stlContext.js` 直接打开物理 SDK 头文件，检查类型、宏、未保存的编辑及同名工程文件隔离。结果写入 `build/dev/native/p3/` 下的独立目录。不启动 VS Code。

```powershell
cmake --build build/native/kwon-x64 --target kwon-clangd-dev
node tests/clangd/stl.js
node tests/clangd/stlContext.js
```

### 标准库头文件的最小导航用例

改动依赖类型、重载或宏查找时，先运行下列脚本。最后一项在独立 dev 临时目录生成系统头文件，包含同名成员、偏特化、`if constexpr`、嵌套别名、指针限定符、宏取消定义及停用分支等正反用例。运行不改写 SDK。

```powershell
& 'C:/No_Install_Apps/python/.pixi/envs/default/python.exe' -E -s -B -X utf8 tests/clangd/syntax.py --case stdlib
node tests/clangd/dependent.js
node tests/clangd/sdkLookup.js
```

按 [clangd 标准库索引流程](https://clang.llvm.org/extra/doxygen/StdLib_8cpp_source.html)，索引器会生成包含多个标准头的临时输入。首个打开的文件本身可能就是其中一个头，临时输入使用独立文件名，避免遮蔽该头。MSVC 模式下，索引额外记录标准库调用中的实参类型和公开别名。查询只在同一 SDK 目录内使用这些信息。对[无法完整推导的依赖名](https://clang.llvm.org/doxygen/HeuristicResolver_8h_source.html)，按实际目标集合计分，候选与参考仅有交集时不计入精确匹配。

### 开发版 158 对 19 个剩余位置的复测

[两次独立复测](../../build/dev/native/p3/stl-full/dev-recover-158/README.md)逐项一致。7 个位置有目标，另外 12 个符合[既有空结果用例](../stl_absent_cases.json)。按历史参考比较，反向迭代器保留当前实例并命中两个受检迭代器目标，4 处 SAL 宏缺少独立参考，2 处内建函数仍计为差异。内建函数现在指向所用 LLVM 的 `Builtins.td` 记录，原参考指向其他调用点。历史结果和分母保持不变。

在仓库根目录执行 `node tests/clangd/stlSdkModes.js`，使用 dev clangd 检查这 7 个目标和全部 13 个既有空结果用例。脚本需要本地 SDK 清单和开发版资源。单独浏览推断编译命令的 SDK 头文件时，clangd 还可以为被擦除的 SAL 注解和依赖模板参数的迭代器校验提供其他配置的候选。它们不改变工程编译参数。

### 开发版 155 对 163 个剩余位置的复测

按[上游关于依赖类型的讨论](https://github.com/clangd/clangd/issues/1095)和 [Clang HeuristicResolver 的适用范围](https://clang.llvm.org/doxygen/HeuristicResolver_8h_source.html)，缺少模板实参时，源码可能允许多种绑定。开发版在独立打开的 MSVC 系统头中按需让 Clang 实例化典型用法，按原标识符位置提取绑定。约束表达式可使用具体类型的成员候选。实例化结果取决于模板参数和编译开关，不能据此认定所有调用都指向同一个目标。

[定向报告](../../build/dev/native/p3/stl-full/dev-recover-155/README.md)保留开发版 150 的 93 个未跳转和 70 个目标差异。前者恢复跳转 75 个，其中 35 个缺少独立参考，1 个与参考无交集。后者 47 个完全匹配，23 个部分匹配。原配置下共 18 个未跳转，1 个目标差异。开启迭代器调试的对照单独记录。未执行全量测试或更新基线。

### 开发版 150 对失败位置的复测

标准库索引复用了[前导解析](https://clang.llvm.org/extra/doxygen/Preamble_8cpp_source.html)的编译参数。MSVC 模式下，独立索引调用恢复函数体解析，并采用[主文件解析](https://github.com/llvm/llvm-project/blob/main/clang-tools-extra/clangd/ParsedAST.cpp)的延迟模板解析设置。这样可以看到非 `constexpr` 的 `erase_if` 向泛型函数传入的实际容器类型。普通工程编译命令保持原样。

[定向报告](../../build/dev/native/p3/stl-full/dev-recover-150/README.md)覆盖开发版 133 仍未通过的 338 个位置。204 个未跳转中还有 93 个未跳转。134 个目标差异中还有 68 个与参考无交集，另有 2 个原来未跳转的位置新出现差异。合计 103 个精确匹配、43 个有交集、29 个有结果但缺少独立参考。本轮没有更新全量基线。

### 开发版 121 的内部头文件导航

按照 [clangd 的编译命令设计](https://clangd.llvm.org/design/compile-commands)，头文件可以借用源文件的命令，仍会独立解析。包含方的声明和宏环境见[上游讨论](https://github.com/clangd/clangd/issues/1534)。当前补丁只在缺少显式命令且 Clang 确认属于系统搜索目录的相应 MSVC、UCRT 头文件中，使用 SDK 入口补充导航信息。对被 Clang 资源头遮蔽的 MSVC intrinsic 头，单独解析 `intrin.h` 时使用 `-nobuiltininc`。普通工程的编译命令保持原样。按实际文件和拼写范围收集引用，宏使用 Clang 的预处理记录，隐式 typedef 使用 Clang 的重声明链。结果随当前 AST 失效。

[定向复测](../../build/dev/native/p3/stl-full/dev-context-121/README.md)只回放开发版 119 的 10,217 个无法跳到别处的位置和 8,304 个与历史参考无交集的位置。有效未跳转从 8,982 个降至 2,023 个。恢复的 6,959 个中，6,950 个与历史目标完全一致，9 个跳到了其他 `size_t` 声明。原有参考差异中 4,224 个精确匹配，余下 4,080 个待核对。未复测其余位置，未更新全量基线。

## 旧版全量后端流程（历史记录）

```powershell
$pythonExe = 'C:/No_Install_Apps/python/.pixi/envs/default/python.exe'
$id = 'stl-' + (Get-Date -Format 'yyyyMMdd-HHmmss')
& $pythonExe -E -s -B -X utf8 mkvoc_type_probe/stl_cycle.py run $id
& $pythonExe -E -s -B -X utf8 mkvoc_type_probe/stl_cycle.py --suite msvc-stl-scope cases $id --input mkvoc_type_probe/stl_scope_cases.json
& $pythonExe -E -s -B -X utf8 mkvoc_type_probe/stl_cycle.py --suite msvc-stl-pair cases $id --input mkvoc_type_probe/stl_pair_cases.json
& $pythonExe -E -s -B -X utf8 mkvoc_type_probe/benchmarks/stl_coverage.py $id --check "msvc-stl-scope/$id" --check "msvc-stl-pair/$id"
& $pythonExe -E -s -B -X utf8 mkvoc_type_probe/benchmarks/stl_symbols.py
& $pythonExe -E -s -B -X utf8 mkvoc_type_probe/benchmarks/stl_physical.py $id
```

第一步使用现有 SQLite、源文件快照和编译缓存。完整执行但仍有未批准的历史差异时会返回 1，检查该轮的 `summary.json`。第三方源码无需修改。第 4 步仍按原始 297,223 个请求判定，未通过原始门槛时同样返回 1。只有完整后端测试和两组相同版本的声明断言都写入了 SQLite 才能生成完整报告。第 5 步直接从头文件生成独立的声明清单，已有相同工具链及源码的清单时可以复用。第 6 步另行判定有物理目标时是否达到 99.9%。各步骤的退出状态各自保留。不要在全量比较有未决记录时强制合并。

## 历史宿主抽查的断言来源

第 39 轮增加两组独立断言覆盖宏、模板和继承关系。第 40 轮另加一组同名 CRT 声明断言。第 43 轮加入 255 项候选集断言和 14 项空结果对照。[第 44 轮](stl_round44.md)增加 194 项历史复核，其中 58 项与已有断言重叠。新断言不改写原有全量分数。下列命令仅列出旧版测试数据的生成步骤。

```powershell
& $pythonExe -E -s -B -X utf8 mkvoc_type_probe/stl_cycle.py --suite msvc-stl-receivers cases $id --input mkvoc_type_probe/stl_receiver_cases.json
& $pythonExe -E -s -B -X utf8 mkvoc_type_probe/stl_cycle.py --suite msvc-stl-macros cases $id --input mkvoc_type_probe/stl_macro_cases.json
& $pythonExe -E -s -B -X utf8 mkvoc_type_probe/stl_cycle.py --suite msvc-stl-local cases $id --input mkvoc_type_probe/stl_local_cases.json
& $pythonExe -E -s -B -X utf8 mkvoc_type_probe/stl_cycle.py --suite msvc-stl-dispatch cases $id --input mkvoc_type_probe/stl_dispatch_cases.json
& $pythonExe -E -s -B -X utf8 mkvoc_type_probe/stl_cycle.py --suite msvc-stl-baseline cases $id --input mkvoc_type_probe/stl_baseline_cases.json
& $pythonExe -E -s -B -X utf8 mkvoc_type_probe/benchmarks/stl_baseline_probes.py $id
& $pythonExe -E -s -B -X utf8 mkvoc_type_probe/benchmarks/stl_no_target.py $id
```

旧版宿主测试以 C++ 语言模式调用 `vscode.executeDefinitionProvider`，比较全部候选的绝对路径、行和 UTF-16 列。这里验证提供器的输出，不计入键盘事件或标签页切换。交叉核对要求全量结果与独立断言使用相同后端和 SDK，且逐点与宿主一致。报告 `host-audit.json` 的 `open_overlap` 表示新增证据与旧版未决清单的交集，不能再叠加到全量分母上。

## 复查模板分派和预处理

`stl_dispatch_audit.py` 会先执行宿主核对，再对照第 40 轮的 SQLite 记录和 [267 个固定位置](stl_dispatch_sites.csv)。它逐项检查完整路径、行、列和候选集合，并校验另外 35 处以及第 44 轮涉及的 5 处整型约束。对原先的通过项，仅允许替换经源码核实为假的整型主模板，替换结果必须与独立断言完全相符。其他已确认落点丢失、漏测、未复核变化或返回错误，都会导致检查失败。详细结果位于该轮的 `dispatch.csv`，汇总见 `dispatch.json`。新脚本保留原始比较和 `physical.json` 的判分。

- `fixed` 表示接收者可以确定，或实现有封闭的分派分支。`previous_fixture` 使用此前已有的独立断言。
- `models` 只比较固定工具链中已明确列出的具体类型和配置。这类位置允许多个候选。用户新增的实现仍可能改变集合。
- `absent` 的 13 处通过 MSVC 预处理逐项检查。`external` 的 1 处由两个自定义指针和原生指针的编译期断言验证。这 14 项不作为成功跳转计数。
- [断言依据](stl_dispatch.txt)由测试脚本独立读取。只有复核工具链或修改预期后才手动执行 `benchmarks/stl_dispatch.py freeze` 更新断言文件。日常回归直接使用现有文件，不从 F12 返回值生成预期。

MSVC 以 C++23 模式对原有输入和两组表达式做 `/Zs` 检查。Clang 为每种具体类型提取源码落点。默认的 `stl_cycle.py run` 顺序执行主集和补充集，每组最多三个进程，避免两组同时占用过多内存。Windows 提交内存紧张时可以在分别调用 `stl_f12.py` 与 `stl_unresolved.py` 时传入 `--jobs 1`。中断的轮次保留在构建目录内，不能用于合并。

## 判定边界

- 以第 30 轮的 `remaining.csv` 固定需要复核的 2,831 处。新出现的问题也计入。排除项按文件、行、UTF-16 列、名称核对，只允许在没有返回目标时排除。编译器内建、属性、没有其他声明的原位声明、仅用于诊断文本的字符串化参数等各有独立原因。`requires` 参数的 USR 可能重复，参数只在所在表达式中绑定。两个有不同约束的函数即使 USR 相同，也需要分别看声明和函数体。
- 仍有可能绑定到真实成员的依赖表达式、尚未实例化的模板、候选集合有分歧、编译器不给参照、语法错误，都不会仅因这个原因排除。
- 复核规则在 [成员](physical_members.txt)、[模板](physical_templates.txt) 和 [接口](physical_protocols.txt) 三个文件中。左边是源文件、标识符及可选调用行，右边是逐组审阅的目标头文件和声明行。审阅按调用类型分组，部分规则在查看编辑器结果后制定。因此这是同一语料上的回归指标，不能作为盲测准确率。仅当声明清单能独立给出唯一的声明列、且全部候选完全相同时，才能增加确认数。无法单凭声明推出任意用户类型会实例化哪个重载。评估以当前 SDK 中能验证的类型族为限。
- [编辑器索引](../build_sdk_members.py)与[补充推导](../cpp_sdk_contracts.py)使用安装的 SDK 和预编译头。两者都不读取回归规则或验证数据库。类型族识别依赖 MSVC STL 的内部命名和表达式写法，换版本需重新评估。
- 物理目标复核只读旧基线。报告位于 `build/mkvoc_type_probe/f12-history/reports/msvc-stl-cxx23/<轮次>/`。其中 `physical.json` 是汇总，`physical.csv` 是逐项证据，`excluded.csv` 仅收录排除的点，`open.csv` 保留所有未过点。未通过的目标集合和历史累计差异可能重叠，不能直接相加。

## 第 38 至 40 轮

本次在第 38 轮执行 MSVC 语法检查，269 个原生头文件全部覆盖。第 39 和 40 轮只改了查找逻辑，复用同一套编译结果和预处理索引。每轮完整重查 276,578 个主测试位置及 20,645 个补充位置。物理落点复核仍排除 1,513 个没有独立目标的位置，沿用此前的判定文件。第 40 轮的 [原始报告](../../build/mkvoc_type_probe/f12-history/reports/msvc-stl-cxx23/round40/coverage.json) 仍为 294,405 / 297,223，约 99.0519%。

| 轮次 | 确认 | 无落点 | 目标差异 | 待核实 | 复核匹配率 |
|---|---:|---:|---:|---:|---:|
| 37 | 295,430 | 155 | 17 | 108 | 99.9053% |
| 38 | 295,441 | 140 | 17 | 112 | 99.9090% |
| 39 | 295,417 | 110 | 43 | 140 | 99.9009% |
| 40 | 295,443 | 110 | 17 | 140 | 99.9097% |

第 39 轮发现独立解析的 CRT 接口会跳到另一份头文件的同名声明。第 40 轮优先保留本地声明和已有接收者类型。与第 38 轮相比曾经失效的 20 个已通过位置全部恢复。与第 37 轮相比，45 个位置新增落点，`_unlink` 改为当前头文件内的声明，没有丢失已通过的位置。原始覆盖率与累计历史检查仍返回 1，物理复核返回 0。主库 156 个历史差异未批准，未强制合并。

[宿主核对](../../build/mkvoc_type_probe/f12-history/reports/msvc-stl-cxx23/round40/host-audit.json) 的 242 个位置在 VS Code 1.150.0、Kwon 0.8.7、全量结果和独立断言中一致。三个新套件的 69 项已单独加入 SQLite 保护基线。其中 33 个位置仍列在旧规则的未决表里，保留旧口径以供比较。例如 `execution` 第 1602 行的 `_Populate` 只有两个实参，核对时只匹配第 871 和 908 行。旧表还列出了两个需要三个实参的重载。

补充解析仍对 `corecrt_math.h` 的 `__has_builtin` 产生预处理诊断。该文件主测试的 1,082 处均匹配，15 个补充结果与第 37 轮一致。没有因此追加排除项。

可查看[第 40 轮汇总](../../build/mkvoc_type_probe/f12-history/reports/msvc-stl-cxx23/round40/physical.json)、[逐项未决清单](../../build/mkvoc_type_probe/f12-history/reports/msvc-stl-cxx23/round40/open.csv)和[与第 37 轮的对比](../../build/mkvoc_type_probe/f12-history/reports/msvc-stl-cxx23/round40/vs-round37.csv)。

## 第 31 至 32 轮

本轮沿用 269 个原生头文件及 3 个替代头文件。单独用 libclang 读取替代头 `__msvc_math.hpp` 时，有些内建函数不受支持。诊断本身不构成排除理由。对锁、迭代器、格式化器以及部分依赖模板实参的转换，列出本机 SDK 中同名的候选不足以确认全部落点，26 处保留为未核实。

用相同规则复算三轮。297,223 次请求中，1,513 个位置没有独立的物理跳转目标，其中 691 个是没有其他声明或实现的原位声明。其余 295,710 个位置全部进入分母。

| 轮次 | 确认 | 无落点 | 目标差异 | 待核实 | 复核匹配率 |
|---|---:|---:|---:|---:|---:|
| 30 | 295,020 | 572 | 47 | 71 | 99.7667% |
| 31 | 295,389 | 154 | 59 | 108 | 99.8914% |
| 32 | 295,430 | 155 | 17 | 108 | 99.9053% |

第 32 轮原始比较连同作用域和默认参数断言确认 294,405 / 297,223（99.0519%）。复核再确认 1,025 个位置。第 30 轮的 2,085 个空结果中有 417 个恢复了跳转，其中 377 个通过复核。原来 601 个待核实位置中确认 564 个，145 个有差异的位置中确认 97 个。没有将剩余 280 个位置记为通过。

第 32 轮对应 `scope05` 和 `pair06` 的 161 和 12 项断言全部通过。隔离 VS Code 宿主用 0.7.7 检查了 111 项。SQLite 与第 31 轮比较发现 1 个原有结果丢失，之前已经通过的位置没有发生变化。累计基线仍有 156 项待批准，未合并。原始全量脚本和覆盖率脚本返回 1，按物理落点复核的脚本返回 0。

参见[原始覆盖率](../../build/mkvoc_type_probe/f12-history/reports/msvc-stl-cxx23/round32/coverage.json)、[复核汇总](../../build/mkvoc_type_probe/f12-history/reports/msvc-stl-cxx23/round32/physical.json)、[排除项](../../build/mkvoc_type_probe/f12-history/reports/msvc-stl-cxx23/round32/excluded.csv)、[未确认位置](../../build/mkvoc_type_probe/f12-history/reports/msvc-stl-cxx23/round32/open.csv)和[历史比较](../../build/mkvoc_type_probe/f12-history/reports/msvc-stl-cxx23/round32/summary.json)。这里的查询只覆盖固定语料里的标识符。它们没有验证编译单元中每一条 `#include` 文件名导航，也不覆盖 LibTorch 的头文件。
