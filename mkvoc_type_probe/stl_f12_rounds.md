# MSVC C++23 标准库 F12 第 25 至 30 轮

后续结果见[第 31 至 32 轮物理落点复核](benchmarks/stl_physical.md#第-31-至-32-轮)。第 30 轮原始记录保留，复核额外给出可跳转位置的分母和未确认清单。

用本机 MSVC 14.52.37025 的 `/std:c++23 /Zs /FR` 检查示例和编译器引用。原生包含清单共 269 个文件，另计 3 个替代头文件，合计 272 个。沿用第 24 轮的 276,578 个主查询和 20,645 个补充查询。对比期间保留原始样例、旧快照及历史预期。

## 复现

在 Kwon 根目录执行。每次生成一个未使用的轮次名。

```powershell
$pythonExe = 'C:/No_Install_Apps/python/.pixi/envs/default/python.exe'
$run = 'stl-' + (Get-Date -Format 'yyyyMMdd-HHmmss')
& $pythonExe -E -s -B -X utf8 mkvoc_type_probe/stl_cycle.py run $run
```

[测试入口](stl_cycle.py)调用 MSVC、准备索引、建立不同类型与编译选项下的参照，再通过 Kwon 定义接口发出全量请求，执行复核并写入 [SQLite](f12_history.md)。退出码 1 可以表示测试已全部完成，但仍有未处理的历史差异。请看报告中的 `scope`、`results` 和 `unapproved`。不要用当前实际目标替换历史预期。

[默认模板实参测试](stl_pair_cases.json)另有 12 条人工核过的源码声明。每次重放也使用新的轮次名。

```powershell
& $pythonExe -E -s -B -X utf8 mkvoc_type_probe/stl_cycle.py --suite msvc-stl-pair cases $run --input mkvoc_type_probe/stl_pair_cases.json
& $pythonExe -E -s -B -X utf8 mkvoc_type_probe/stl_cycle.py --suite msvc-stl-scope cases $run --input mkvoc_type_probe/stl_scope_cases.json
& $pythonExe -E -s -B -X utf8 mkvoc_type_probe/benchmarks/stl_coverage.py $run --check "msvc-stl-scope/$run" --check "msvc-stl-pair/$run"
```

[全量统计](benchmarks/stl_coverage.py)只读 SQLite，要求三份结果使用相同的 SDK 和解析后端。按文件、行、列和标识符匹配原始样例，检查单独请求和全量请求返回的完整候选集合一致。只有原来缺少参照的查询可以增加确认数。报告写入本轮目录的 `coverage.json` 和 `remaining.csv`。全部查询的确认率未达 99.9% 时，统计脚本以 1 退出。

## 计数方式

按查询点比较去重后的完整目标集合，漏跳、自跳和候选不全都不计为通过。主测试沿用已复核的同一声明或特化等价规则。统计可信通过数时，扣除历史参照曾一致、补充实例却证明有分歧的位置。另保留未作等价处理的原始匹配数。单独的 `std::pair` 声明断言不并入编译器一致率。

| 轮次 | 全部无落点 | 初始 557 处剩余 | 初始 979 处仍无参照 | 可比较 | 扣除冲突后确认 | 可比较项通过率 | 全部查询确认率 |
|---|---:|---:|---:|---:|---:|---:|---:|
| 24 | 2,281 | 557 | 979 | 293,963 | 293,829 | 99.9544% | 98.8581% |
| 25 | 2,195 | 471 | 952 | 294,077 | 293,920 | 99.9466% | 98.8887% |
| 26 | 2,155 | 431 | 828 | 294,229 | 294,062 | 99.9432% | 98.9365% |
| 27 | 2,153 | 429 | 828 | 294,231 | 294,065 | 99.9436% | 98.9375% |

全量目标为 99.9%，最多允许 297 个位置失败。当前集合有 438 处前端符号，例如 `_M_X64`、`__cplusplus` 和 `_WIN64`，没有可以打开的物理源码定义。即使其余全部正确，物理跳转上限也只有 99.8526%。保留原分母，既没有插入虚拟声明，也没有把点击位置本身或其他调用点算作目标。

## 第 25 至 27 轮变更与证据

- [推导逻辑](cpp_sdk_types.py)在无实例证据时，沿函数模板声明上直接写出的默认类型和类型别名查找成员。`utility` 中的 `_Myself = pair` 对应 `first_type`、`second_type`、`first` 和 `second`。[单独重放的 12 个声明断言](../build/mkvoc_type_probe/f12-history/reports/msvc-stl-pair/pair02/summary.json)均通过。
- [流和时间](sdk_samples/streams.cpp)、[并发和并行算法](sdk_samples/concurrency.cpp)、[容器和节点](sdk_samples/node_storage.cpp)覆盖宽窄字符、四种原子宽度、分配器重绑定、逆向迭代器、哈希桶和变体操作。新增索引优先填补空白。只有实例化 AST 包含原浏览记录的所有候选并证明还有其他目标时，才扩充原有的行级浏览结果。
- [独立容器样例](stl_container_audit.cpp)仅用于复核，启用迭代器调试和容器注解。生产样例有部分与交叉验证共享调用形状，复查采用不同的类型组合、独立包含顺序、MSVC 浏览记录和另一组编译选项。编译器输出仍可能不完整。
- `xutility:2063` 的逆向迭代器调用触发实参依赖查找。底层迭代器是指针时命中 `xutility:1537`，是 vector 迭代器时命中 `vector:208`。已在 [VS Code 宿主](host_tests/stdlib.js)检查完整的两个目标。[85 项检查](../build/mkvoc_type_probe/voc-editor/stdlib.json)全部通过。
- MSVC 检查保留已有的 C4244 数值转换和 C4996 已弃用接口警告，来自既有的 `adaptors.cpp` 和 `storage.cpp` 样例。

## 第 27 轮结果明细

第 27 轮返回了 295,070 个非空位置集合。可比较的 294,231 个位置中，原始完全匹配 290,775 个，约 98.8254%。按既有等价规则并扣除 27 个额外冲突后确认 294,065 个。第 3 列只统计本轮开始时的 557 个表达式，第 4 列只跟踪原来的 979 个缺少参照的位置。

- [原 2,281 个漏跳](../build/mkvoc_type_probe/f12-history/reports/msvc-stl-cxx23/round27/missing-2281.csv)中有 128 个恢复，全部来自[原 557 个表达式](../build/mkvoc_type_probe/f12-history/reports/msvc-stl-cxx23/round27/expressions-557.csv)。其中 116 个与新增编译器参照完全一致，12 个由独立声明断言确认。
- [原 979 个待核实位置](../build/mkvoc_type_probe/f12-history/reports/msvc-stl-cxx23/round27/unconfirmed-979.csv)中有 135 个与参照完全一致，16 个多出候选，828 个仍缺少可靠参照。加上单列的 12 个声明断言，[编译器缺少参照的清单](../build/mkvoc_type_probe/stdlib-f12/native/round27/no_evidence.csv)共 840 个。
- [剩余无落点](../build/mkvoc_type_probe/stdlib-f12/native/round27/no_location.csv)中包含 429 个表达式、588 个声明、438 个前端符号和 219 个属性等。详见[上下文分类](../build/mkvoc_type_probe/stdlib-f12/native/round27/contexts.csv)。`barrier:113` 的 `intptr_t` 已有参照，仍未返回位置，因此 `no_location` 状态数和无落点总数相差一处。

[第 27 轮 SQLite 比对](../build/mkvoc_type_probe/f12-history/reports/msvc-stl-cxx23/round27/summary.json)中，上一轮已通过的样例没有发生变化，完整查询没有新增漏跳。但与累计基线仍有[170 个未批准的差异](../build/mkvoc_type_probe/f12-history/reports/msvc-stl-cxx23/round27/regressions.csv)，其中 121 个多出候选、6 个缺少候选、2 个与原目标没有交集、41 个参照冲突。全量脚本以 1 退出，保留历史基线，未强制合并。

## 第 28 至 30 轮

沿用原来的 297,223 个请求。所有请求都经过编辑器后端。另在隔离的 VS Code 宿主中抽查定义提供器和实际打开文件的行为。原始匹配要求目标集合完全相同。复核后确认一栏使用历次相同的等价规则，并剔除早期参照与补充实例冲突的位置。末列保留无落点和无可靠参照的查询。

| 轮次 | 无落点 | 有参照 | 原始匹配 | 复核后确认 | 有参照的确认率 | 全量确认率 |
|---|---:|---:|---:|---:|---:|---:|
| [28](../build/mkvoc_type_probe/f12-history/reports/msvc-stl-cxx23/round28/coverage.json) | 2,122 | 294,300 | 290,822 | 294,106 | 99.9341% | 98.9513% |
| [29](../build/mkvoc_type_probe/f12-history/reports/msvc-stl-cxx23/round29/coverage.json) | 2,085 | 294,367 | 290,925 | 294,217 | 99.9490% | 98.9886% |
| [30](../build/mkvoc_type_probe/f12-history/reports/msvc-stl-cxx23/round30/coverage.json) | 2,085 | 294,367 | 290,928 | 294,222 | 99.9507% | 98.9903% |

### 定位和修复

- [字段与宏](cpp_sdk_scope.py)沿构造函数的目标字段或函数返回类型解析指定初始化器。断言宏中的直接成员调用必须属于当前类，固定参数数量匹配后只剩一个目标。类型转换中缺失的 typedef 通过写出的名称和规范类型交叉核对。
- [范围和布局](sdk_samples/range_members.cpp)、[值类型](sdk_samples/value_members.cpp)和 [SafeInt](sdk_samples/dependent.cpp)增加了模板实例。[独立整数复核](stl_integer_audit.cpp)在 8 种整数类型的 64 种组合上收集源码引用。这个文件只在复核过程中使用。编译器与编辑器的实例化形状有部分重叠，这些结果不能证明任意实例的正确性。
- [合并模板实例](build_std_dependent.py)保留先前见过的目标。第 28 轮有 16 个原本通过的位置发生变化，第 29 轮恢复了其中 15 个。剩余的 `mdspan:1291` 和第 29 轮新发现的 `mdspan:1463` 都缺少 `layout_stride` 的声明。第 30 轮允许在已有多个类型实例的情况下继续合并新实例。宿主检查同时覆盖三个布局、四种原子宽度和三种时钟转换。
- [另行复核的声明](stl_scope_cases.json)和 [pair 断言](stl_pair_cases.json)各自维护独立的已验证表。第 29 轮的 173 个断言有 3 个已有参照，去重后额外确认 170 个，合计 294,387 个，占全部查询的 99.0458%。

### 第 30 轮验收

[原始候选](../build/mkvoc_type_probe/stdlib-f12/native/round30-main/counts.json)在 276,578 个主请求中完全一致 273,785 个。按既有规则复核后主请求全部匹配。加上 20,645 个补充请求，原始完全匹配 290,928 个，占全部的 97.8821%。[隔离 VS Code 宿主](../build/mkvoc_type_probe/voc-editor/stdlib.json)通过 96 项检查，包含没有源码定义时应返回空集合的负例。宿主检查不计入全量分子。

同一后端的 [161 个作用域用例](../build/mkvoc_type_probe/f12-history/reports/msvc-stl-scope/scope03/summary.json) 和 [12 个默认参数用例](../build/mkvoc_type_probe/f12-history/reports/msvc-stl-pair/pair04/summary.json) 全部通过。额外确认 170 个位置，合计 294,392 / 297,223，确认率 **99.0475%**。目标未达成。复算命令如下。

```powershell
& $pythonExe -E -s -B -X utf8 mkvoc_type_probe/benchmarks/stl_coverage.py round30 --check msvc-stl-scope/scope03 --check msvc-stl-pair/pair04
```

[剩余 2,831 处](../build/mkvoc_type_probe/f12-history/reports/msvc-stl-cxx23/round30/remaining.csv)包括 2,085 处无落点、601 处有落点但无可靠参照、95 处候选差异和 50 处早期参照冲突。无落点中有 403 处表达式、588 处声明、438 处编译器符号和 219 处属性。编译器符号包括命令行定义与内建宏。全量分母下即使只保留这 438 个空结果，物理跳转也达不到 99.9%。

[与第 27 轮直接比对](../build/mkvoc_type_probe/f12-history/reports/msvc-stl-cxx23/round30/vs-round27.csv)时有 17 处曾通过的候选集合扩大，均保留原目标且与新参照一致。[与第 29 轮比对](../build/mkvoc_type_probe/f12-history/reports/msvc-stl-cxx23/round30/summary.json)有 7 处恢复，没有已通过位置发生变化。[累计基线](../build/mkvoc_type_probe/f12-history/reports/msvc-stl-cxx23/round30/regressions.csv)仍有 158 处未批准差异，包含 126 处额外候选、24 处参照冲突、6 处候选缺失和 2 处与旧目标无交集。该统计与本轮剩余清单重叠，不能相加。例如 `safeint.h:449` 的旧基线指向兜底模板，当前实现返回整数特化。保留两份记录供复核。全量脚本和确认率检查均以 1 退出，未合并有争议的标准库基线。
