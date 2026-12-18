# Kwon MSVC C++23 STL 导航迭代修复报告（审计修订版）

日期：2026-12-17（Asia/Shanghai）

> 2026-12-18 [复核说明](engineering-lessons.md#本次复核的数字和边界)。原表分项相加为 106。逐项结果确认 108 处满足断言，其中 5 处另有新增候选待解释。第 3.4 和第 6 节的历史文件摘要与复核时的本地补丁、VSIX 不同，原值保留。

## 1. 摘要

本报告是归因审计后的修订版。审计发现此前 120/133 中有 12 条依赖 ADL `swap` 全局并集启发式，属于未按实参类型筛选的候选膨胀；已按用户要求回退，并清理限定符别名/类型泄漏、接收者 const 与派生名称隐藏等误报。详细归因见 [STL 导航归因审计报告](stl-navigation-audit-20261217.md)。

| 指标 | 结果 |
|---|---:|
| 冻结的确认问题账本 | 133 处 |
| 审计前通过（含已回退的 swap 并集） | 120 / 133 |
| 审计后通过 | **108 / 133** |
| 仍未解决 | **25 处** |
| 最终 dev clangd SHA-256（0.10.81） | `fefba41ef9d4b5b334af52279e093538cd6b1c412e5adc65169af7b9f97ebec4` |
| 官方定向回归（3,134 个物理位置） | `complete=true`，**0 failed、无崩溃**；187 处进入 review |
| 判定脚本单元测试 | 3 / 3 通过 |

108 处修复均伴随实际候选集合变化；25 处失败位置实际返回与基线一致，没有伪报通过。审计后的 187 个 review 位置已逐行分类：高置信 123、中置信模型扩展 56、低置信待核实 8；详见 [review187-audit.csv](../build/dev/native/p3/iteration-20261217/review187-audit.csv)。

## 2. 当前修复簇（共 108 处）

| 根因簇 | 通过数 | 类型 |
|---|---:|---|
| `span` 固定/动态长度基类成员 | 24 | 通用 clangd 依赖成员解析 |
| 分配器 `allocate`/`deallocate` 模型 | 20 | 模型证据（中置信启发式） |
| `_Default_allocator_traits` 分支 | 4 | 模型约束筛选 |
| `allocator_traits<...>::deallocate` | 1 | 通用限定静态调用筛选 |
| 容器基类代理方法与别名接收者 | 11 | 通用解析/类型关系 |
| `numeric_limits` 约束过滤 | 8 | 通用约束筛选 |
| 锁类型模型 | 7 | 模型证据（中置信） |
| optional/variant SMF 与 `_Get` | 4 | 通用值类别 + 模型 |
| 并行算法中间结果 `clear` | 4 | 通用返回类型追踪 |
| flat 容器 `_Dismiss` / 清理 | 4 | 偏特化成员补全/排序 |
| `ranges::equal_to` 命名空间歧义 | 5 | 通用文本回退过滤 |
| `_Allocate` / `_Allocate_aligned` 策略模型 | 4 | 模型证据（中置信） |
| `char_traits::length` | 1 | 模型证据（中置信） |
| `discard_block_engine` seed 转发 | 1 | 模型证据（中置信） |
| 限定静态成员闭包 | 4 | 通用基类模板/偏特化成员查找 |
| `mdspan` 继承的 `_Exts` | 2 | 通用基类偏特化字段查找 |
| `mdspan` 受约束模板参数的 `rank` | 2 | 通用约束读取（原始源码文本）+ 同名候选过滤 |
| **合计** | **108** | |

原 ADL `swap` 并集 12 处已回退，不计入上表。

## 3. 审计后的验证证据

### 3.1 确认账本

- 最终审计：[final-audit54/report.json](../build/dev/native/p3/iteration-20261217/final-audit54/report.json)
- `passed=108, failed=25`。25 处失败的实际返回与基线一致。108 个通过项中，`flat_set` 第 46、47 行和 `mutex` 第 155、189、195 行的 `unexplainedAdded` 非空。该字段不参与此脚本的通过判定。

### 3.2 官方定向回归（3,134 点）

- 最终运行：[results.json](../build/dev/native/p3/dev-stl-regression-T4IH9p/results.json)（`complete=true`, `error=null`）
- `watch/passed=1327`, `watch/pending=1331`, `watch/review=184`, `watch/failed=0`；
- `issue/passed=105`, `issue/review=1`, `issue/failed=0`；
- `guard/passed=184`, `guard/review=2`, `guard/failed=0`。
- 187 个 review：157 个原 pending、30 个原 passed；新增候选 176 条、移除 169 条。

### 3.3 前端检查与稳定性

- `tests/clangd/syntax.py`（C++23 语法、AST 与导航示例）退出码 0；
- 未发现剩余账本或 review 问题属于 Clang 前端缺少 C++23 解析/Sema/常量求值能力的证据；
- `XRefs.cpp` 无 `ITERDBG`、`DebugBaseMember`、`DebugTarget` 残留。

### 3.4 补丁一致性

- [clangd-p3.patch](../third_party/patches/clangd-p3.patch)：579,954 字节，SHA-256 `09220068ecdf015c1e780bdb16da37c5f2784073bfaf6cc777305f08fbc896e3`。
- [lock.json](../third_party/lock.json) 已同步；`git apply --reverse --check` 返回 0。

## 4. 剩余 25 处问题

| 类别 | 数量 | 原因 |
|---|---:|---|
| 格式化、字符与区域设置 | 8 | `_Fmt_write`、`_On_dynamic_width/precision`、`codecvt::do_in`、元组 formatter `parse` 的依赖调用/重载可见性缺口 |
| ADL `swap` | 12 | 已回退全局并集启发式；需要按具体实参类型/ADL 可行性筛选 |
| 限定名或迭代器约束 | 1 | `algorithm:9333 begin` 多带不可复制迭代器重载 |
| `mdspan stride` | 1 | `layout_stride::mapping::operator==` 内 `_Left.stride` 缺当前映射声明 |
| 异步任务实现 | 2 | `ppltasks.h` 的 `_HasUserException`/`_Cancel` 错选实现 |
| 反向迭代器 | 1 | `ranges:6600 base` 缺 `reverse_iterator::base`、多带 `adjacent_view::base` |

## 5. 风险与边界

1. **108/133 是审计后的保守结果，不是完整 STL 通过率。** 未重跑 297,223 点全量 F12；133 账本和 3,134 点官方回归是当前可复查分母。
2. **187 个 review 未全部裁定为正确。** 其中高置信 123 行有明确语义或账本依据；中置信 56 行主要是分配器/锁/atomic 模型扩展；低置信 8 行仍需按接收者类型复核。
3. **`XRefs.cpp` 中仍有启发式模型。** 它们解决的是 clangd 导航证据缺口，不是实现 Clang 前端 C++23 语言特性；后续应按 [审计报告](stl-navigation-audit-20261217.md) 继续把模型并集替换为类型/约束驱动的筛选。
4. **本轮未新做 GUI 实测或 297,223 全量扫描。** 正式扩展仅包含已验证的 dev clangd 与扩展修复。

## 6. 文件索引

- 正式扩展 0.10.81：[kwon-cpp-ifc-0.10.81.vsix](../build/mkvoc_type_probe/vscode/kwon-cpp-ifc-0.10.81.vsix)，VSIX SHA-256 `495d926d6614444b46b998886c9895b2f2cb5ca8c21863daf78ac88321c652f6`；包内 clangd SHA-256 `fefba41ef9d4b5b334af52279e093538cd6b1c412e5adc65169af7b9f97ebec4`
- 归因审计：[stl-navigation-audit-20261217.md](stl-navigation-audit-20261217.md)
- 逐行 review 审计表：[review187-audit.csv](../build/dev/native/p3/iteration-20261217/review187-audit.csv)
- 最终账本审计：[final-audit60/report.json](../build/dev/native/p3/iteration-20261217/final-audit60/report.json)
- 最终官方回归：[results.json](../build/dev/native/p3/dev-stl-regression-6eezcB/results.json)
- 代码与补丁：[XRefs.cpp](../third_party/llvm-project/clang-tools-extra/clangd/XRefs.cpp)、[clangd-p3.patch](../third_party/patches/clangd-p3.patch)、[lock.json](../third_party/lock.json)