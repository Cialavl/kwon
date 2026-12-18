# 第 44 轮 MSVC C++23 标准库 F12 历史复核

第 43 轮的 190 条历史差异在主库中均已由第 44 轮标记解决。纳入同一条件的另外 4 个构造函数后，共复核 194 处。第 427 行过去没有已锁定的正向记录，单独由严格测试集保护。其余 193 条都有主库复核记录，其中 183 条扩充候选，6 条收窄到一个重载，4 条替换了不满足条件的目标。此前各轮的原始结果和分数保留。

## 具体修复

| 位置 | 判断与证据 |
|---|---|
| `safeint.h` 第 418、427、435、442、449 行 | 五种构造形式要求 `NumericType<T>::isInt` 为真。原来三处指向值为假的主模板，另两处只返回 10 种整型。补全 `char` 和原生 `wchar_t` 后，五处均返回 12 个有效特化。 |
| `format:2814` | 增补 `stacktrace_entry` 的解析函数，保留 `basic_stacktrace` 等格式化器。 |
| `xmemory:88` | 顺着 `_Tidy_guard` 的使用位置识别 `_Mpunct` 和 `decltype(_Nfa)` 所指的 `_Builder3`，补上 `xlocmon:217` 和 `regex:3794` 两个函数体。 |
| `xmemory:607` | 普通分配器特征分支排除主模板 `std::allocator`，补上内部 CRT 和并行分配器的 `deallocate`。 |
| `__msvc_ostream.hpp` 第 262、362、380、398、434、452 行 | 六处按显式转换或第四个实参类型各匹配一个 `num_put::put` 重载。之前的具体落点正确，本轮用窄字符和宽字符表达式交叉核对。 |

本轮有 8 处 F12 目标集合与第 43 轮不同，另 297,215 处相同。重载和依赖名的结论限于本机的 MSVC 14.52.37025、Windows SDK 10.0.26100.0 和所列实例。有限样例不能穷尽外部特化。

## 验证与回归

- 全量查询覆盖 272 个文件和 297,223 个位置。269 个实际包含的头文件和两种配置共 2,736 个表达式通过 MSVC 语法检查。另外独立检查 12 种类型的五种构造形式，并用 Clang 读取 24 个具体声明。补充解析 `corecrt_math.h` 时仍有原有的 `__has_builtin` 诊断，本轮没有增加排除项。
- VS Code 1.150.0 隔离宿主调用 Kwon 0.8.7 定义提供器 705 次，其中 691 个正向请求对应 633 个不同位置，另有 14 个空结果对照。每个请求均匹配完整路径、行和 UTF-16 列集合。没有模拟键盘或检查标签打开行为。
- [原始覆盖率](../../build/mkvoc_type_probe/f12-history/reports/msvc-stl-cxx23/round44/coverage.json)为 294,386 / 297,223（99.0455%），旧门槛仍返回 1。[固定物理落点口径](../../build/mkvoc_type_probe/f12-history/reports/msvc-stl-cxx23/round44/physical.json)为 295,465 / 295,710（99.9171%）。旧口径的 245 个未决位置全部经过独立断言检查，包括 231 个正向结果和 14 个空结果对照，不把这些结果回填到旧分数。
- 14 个数据库与导入测试通过。副本按完整原始记录回放无误报。人为注入的 4 个漏跳、4 个错跳和独立集的 194 个落点丢失均被检测到。主库原有 293,944 项，新增 406 项，合并后保护 294,350 项。此次主库写入的 594 项包括 193 个逐点复核和另外 401 个与临时记录及当前参照都一致的正向样例。
- 合并后的[主库重查](../../build/mkvoc_type_probe/f12-history/reports/msvc-stl-cxx23/replay/baseline-20261215T081321841338Z.csv)为 594 / 594，[严格测试集重查](../../build/mkvoc_type_probe/f12-history/reports/msvc-stl-baseline/replay/baseline-20261215T081344653663Z.csv)为 194 / 194。两者有重叠。SQLite 外键与快速检查通过，合并前已存储的各轮摘要和阶段未变。待批准数为零只描述历史比较。

[逐点依据](../../build/mkvoc_type_probe/f12-history/reports/msvc-stl-cxx23/round44/decisions.csv) · [编译器证据](../../build/mkvoc_type_probe/f12-history/reports/msvc-stl-cxx23/round44/compiler-recheck/result.json) · [合并报告](../../build/mkvoc_type_probe/f12-history/reports/msvc-stl-cxx23/round44/merge.json) · [合并前快照](../../build/mkvoc_type_probe/f12-history/before-round44.sqlite3) · [复测步骤](stl_physical.md)
