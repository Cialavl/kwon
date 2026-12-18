# Kwon F12 的 SQLite 回归库

新批次的程序版本、数据版本和旧记录隔离规则见[测试与版本查询](../tests/README.md)。下文的历史轮次保留当时的判定。

[SQLite 数据库](../build/mkvoc_type_probe/f12-history/verified.sqlite3)保留每轮逐点结果、历史预期、复核和修复记录。编辑器不读取这些答案。日常全量验证统一从 [stl_cycle.py](stl_cycle.py) 进入。

[固定源码](benchmarks/fixed_sources.md)在使用前核对版本和内容。变化的工程不加入累计基线。课程项目只用 [learn_f12.py](learn_f12.py) 做功能验证，旧记录留档，详见 [mkui_learn 测试说明](learn_f12.md)。标准库最新结果见[表达式推导复核](stl_f12_rounds.md)。

## 第 44 轮以后的历史比较

[第 44 轮复核](benchmarks/stl_round44.md)保留了主库的历史参照和实际结果。对于原始参照存在分歧的样例，另建严格测试集 `msvc-stl-baseline`。每个批准项都关联到同一 SDK 和后端、同一位置、已经独立通过并合并的断言。若相同的原始冲突再次出现，只有落点、原参照、状态和证据来源都未变才复用该判断。少了候选、多出候选、换了落点、失去参照或漏测都会重新报告。严格套件本身始终要求实际结果与独立期望一致。

`review_witnesses` 关联主测试和独立断言。原始状态仍可从 `results` 查看，历史事件在 `problems` 里保留原值及 `fixed_by`。日常回归按[完整复测步骤](benchmarks/stl_physical.md)运行。第 44 轮的合并脚本只处理该轮的固定证据，不适用于将来的轮次。

## 截至第 24 轮的历史导入

已导入第 1 至 24 轮。第 2、3 轮只保留实际完成的补充测试，其他 22 轮有主测试和补充测试。共 297,223 个唯一位置，6,580,196 条结果。历史上至少一次通过并被锁定的有 293,944 个。这个累计数不能当作当前通过数。

- [历史汇总](../build/mkvoc_type_probe/f12-history/reports/msvc-stl-cxx23/history.csv)按轮次统计测试、加入基线、异常及后来恢复的数量。
- [异常历史](../build/mkvoc_type_probe/f12-history/reports/msvc-stl-cxx23/events.csv)逐条保留首次验证轮次、实际目标、历史预期和修复轮次。重复失败在每轮各有记录，按 sample 去重后才是问题数。
- [第 24 轮与累计基线的 153 处差异](../build/mkvoc_type_probe/f12-history/reports/msvc-stl-cxx23/round24/regressions.csv)包括 120 处多出候选、6 处缺少候选、2 处无共同落点、25 处原落点未变但新参照存在分歧。没有将这些差异自动批准。候选增多可能来自新的合法实例。
- [第 24 轮与第 23 轮全部变化](../build/mkvoc_type_probe/f12-history/reports/msvc-stl-cxx23/round24/vs-round23.csv)及[第 19 轮相对第 18 轮原已通过样例的变化](../build/mkvoc_type_probe/f12-history/reports/msvc-stl-cxx23/round19/previous-pass-round18.csv)。第 19 轮的 7 个 SafeInt 落点替换已在第 20 轮恢复。
- [第 24 轮未验证或未通过的记录](../build/mkvoc_type_probe/f12-history/reports/msvc-stl-cxx23/round24/unverified.csv)包括没有可靠参照的样例。历史通过后又失去依据的记录仍可出现在累计基线中。

## 每次修改后

在仓库根目录用 PowerShell 运行。以下轮次名仅作示例，每次新验证使用新名称。数据库和测试结果位于 `build/mkvoc_type_probe`，与 Visual Studio 输出隔离。

```powershell
$pythonExe = 'C:/No_Install_Apps/python/.pixi/envs/default/python.exe'
$cycle = 'mkvoc_type_probe/stl_cycle.py'
$run = 'stl-' + (Get-Date -Format 'yyyyMMdd-HHmmss')
& $pythonExe -E -s -B -X utf8 $cycle run $run
```

`run` 顺序执行 MSVC 语法检查、SDK 索引、实例对照、主测试、补充查询和复核。结果入库后同时对比上一轮和累计基线。退出码 0 表示本次检查没有阻止合并的问题，1 表示存在回归、范围不全或原有测试阈值未通过，2 表示命令或数据有误。原有测试程序的非零退出也要处理。遇到后续审查中止，已完整产出的原始查询会尽量存为部分记录，禁止合并。

输出位于 `build/mkvoc_type_probe/f12-history/reports/<suite>/<run>/`。

| 文件 | 用途 |
|---|---|
| `regressions.csv` | 与累计预期不同的样例。连续失败不会因为上一轮也失败而消失 |
| `previous-pass-<轮次>.csv` | 对比轮次曾通过，本轮未通过、漏测或落点变化的样例 |
| `vs-<轮次>.csv` | 两次查询中状态、候选、参照发生变化的所有位置 |
| `unverified.csv` | 没通过或没有可靠参照的样例 |
| `summary.json` | 最近一次比对的分类计数及未批准数量 |

定位问题时可以直接重放保存的历史预期。定向重放只输出 CSV，不修改基线，不替代完整复测。

```powershell
& $pythonExe -E -s -B -X utf8 $cycle compare round24 --against round18
& $pythonExe -E -s -B -X utf8 mkvoc_type_probe/f12_replay.py --incidents round19 --reason wrong --file safeint_internal.h
& $pythonExe -E -s -B -X utf8 mkvoc_type_probe/f12_replay.py --incidents round24
& $pythonExe -E -s -B -X utf8 mkvoc_type_probe/f12_replay.py --sample 288095
```

修复后用新轮次复测。只有最新一次完整检查、没有未处理回归且后端和索引未变化时才能合并。

```powershell
$next = 'stl-' + (Get-Date -Format 'yyyyMMdd-HHmmss')
& $pythonExe -E -s -B -X utf8 $cycle run $next
if ($LASTEXITCODE -eq 0) {
    & $pythonExe -E -s -B -X utf8 $cycle merge $next
}
& $pythonExe -E -s -B -X utf8 $cycle history
```

合并在一个 SQLite 事务内完成，新增已通过样例，记录原预期与复核理由，并用 `fixed_by` 标记解决的异常。历史观测不变。一次未通过的完整测试里，新通过的样例也会受到临时保护，后续丢失会阻止合并。归档回放仅固定每个样例第一次通过的结果，不允许后来的输出覆盖它。

如果主测试本身已获得独立通过的参照，且确认原预期不完整，例如出现新模板特化，可逐项使用 `review <轮次> <sample> --expected '<目标>' --reason '<依据>'`。目标采用 CSV 的 `文件:行:列 | 文件:行:列` 格式，必须与本轮的独立通过结果一致。空结果、缺测、异常及仍有参照冲突的项不能批准。复核记录只对当前轮次有效，最终仍须单独合并。禁止批量用实际值替换历史预期。

## 添加手写样例

[stl_cases.json](stl_cases.json)包含固定维度、跨文件别名和多候选原子操作。按现有格式追加独立核实的预期，原有条目继续保留。文件名须在 SDK 清单内唯一。行、列从 1 开始，列以 UTF-16 代码单元计。相同查询只能出现一次。手写集使用单独的套件，避免和全量测试相互覆盖。

```powershell
& $pythonExe -E -s -B -X utf8 $cycle --suite stl-hand cases hand01
if ($LASTEXITCODE -eq 0) {
    & $pythonExe -E -s -B -X utf8 $cycle --suite stl-hand merge hand01
}
```

后续追加后换用 `hand02` 等名称，可用 `--input` 指定另一个完整样例文件。新用例首次就失败、漏掉旧样例或目标集合改变均会阻止合并。

## 数据和边界

- `runs`、`samples`、`results` 保存轮次、位置与每次观测。按套件、规范化路径、行、列、标识符去重。候选先排序去重再整组比较。
- `verified` 视图用于查累计预期。`problems` 视图可查前后目标、历史依据和修复轮次。`provisional` 保存尚未合并的新通过样例。`reviews` 和 `promotions` 保存逐项复核和合并记录。
- 历史主测试只保存差异。导入时核对原有文件表、分组计数和差异总数，与当时保留的 reviewed 参照还原其余命中。旧文件没有逐文件参照哈希。新版主测试为每个文件保存参照哈希，新轮次同时检查后端和索引指纹。库按 SDK 内容指纹隔离，升级 SDK 后用新套件重新验证，不能直接按旧行号覆盖。
- 数据库已初始化，无需重复导入。若将历史成果迁移到空数据库，可用 `bootstrap` 导入第 1 至 24 轮。后续完整脚本已有所有新格式产物时可用 `capture <轮次>` 入库。仅统计或只跑差异的输出不能作为完整基线。
- [存储测试](test_f12_history.py)和[产物导入测试](test_stl_history.py)使用临时数据库。[重放脚本](f12_replay.py)直接发起当前 Kwon 的定义查询。运行测试前遵守项目的验证授权约定。
