# MSVC STL F12 固定样本回归

## 如何读结果

[初始观测](../history/dev-20261220-3d6683c.json)保存原 dev clangd 对 297,223 处的回答。[原始源码判据](README.md)与[问题复核](review/priority-869.md)分别保存源码证据和人工修正。回归先看手工判据，尚未核实的普通位置只检查行为有没有变化。即使结果全部稳定，也不能据此宣称所有位置都经过语义证明。

[固定集合](cohort.js)只在当前 MSVC 14.52.37025、SDK 10.0.26100.0、默认宏配置下排除[复核表](review/priority-869.csv)优先级 7 的八个断言参数。它们在预处理时已消失，不再发送 F12 或 symbolInfo 请求。有效位置固定为 297,215 处。其他同名标识符、间接导航、缺少完整证据的位置和所有修过的问题均继续测试。配置改变后须重新检查排除条件。

[历次记录](review/series.json)按执行顺序列出每次归档。每份归档存放与初始观测不同的原始范围，包含顺序、重复、范围终点、自身和空结果。未出现的编号只有在该轮确实覆盖该位置时才能按初始值还原。重放逐轮重建原始响应，核对完整摘要、位置清单、头文件、资源、客户端、语言模式和请求完成情况。原有头文件诊断数量单独比较，不把它们解释为本次新增的导航故障。

## 手工核实规则

1. 每个位置与初始版及最近一次实测比较。相同目标换序或重复次数变化也进入复核。新增、删除、换错、空结果、只返回自身、恢复原值和预期修复均需逐条留证。定向只判断所测位置。
2. 查看该处源码、接收者、约束及每个候选声明。需要实例时，以原位置增加类型证据，不增加 F12 样本。按同一原因审阅多处时仍分别记录编号、使用点、完整旧值与新值、理由和结论。检查原稿与实测时不覆盖初始评分。
3. `review/check-*.jsonl` 的每一行对应一次变化。`prev` 是此前最后一次改变该位置的轮次，`original` 表示原始观测。`before` 和 `after` 都按完整范围检验。没有手工结论时报告为待核实。回退和仍有问题的状态跨轮保留。后续实测即使回到早先某个版本的目标，也须对这一次变化再核实。
4. 既有必需目标和禁止目标持续有效。补充证明的必要目标累积检查。`execution:1604` 中原始迭代器决定正向分支，解包后的迭代器决定结果存储，实现可达 422 和 484。`safeint.h:338` 的自由函数还允许布尔类型输入与输出，因此 12 种整数模型之外的 366、376 在此处也必须保留。这个结论不外推到 `SafeInt<bool>`。
5. 确认通过要求有效集合覆盖完整，错误、未核实变化、请求失败、诊断数量变化均为零。同一二进制连续两次全量的非自身目标集合还须一致，空和仅自身分别比较。原始顺序或重复次数的差异仍需人工确认。间接落点只说明已保持其经核实的行为。

## 本地重放

在仓库根目录用 Node 重放已归档数据。无需启动 clangd 或编辑器。

~~~powershell
$o = 'tests/clangd/stl23/oracle'
$d = 'build/dev/native/p3'
node --max-old-space-size=4608 "$o/cycle.js" "$d/stl-report"
~~~

`positions.csv` 是最后一次全量的逐点来源、结果和依据，含八个配置排除项。`changes.csv` 覆盖历次变化。`scores.json` 保留各轮得分。命令仅在末轮满足连续通过条件时返回 0。

## 后续复测

使用匹配的 SDK 清单，`vc` 为 VC 头文件目录，`byName` 映射到实际文件，`files` 按 `source.json` 的头文件顺序提供 `path`。目录名须以 `stl-` 开头，每轮用独立的 dev 工作目录。`order.json.gz` 按固定编号保存原来两组优先请求，其他位置按原始顺序发送。

~~~powershell
node "$o/run.js" $manifest stl-next-selected tracked
node "$o/capture.js" "$d/stl-next-selected" "$o/review/next-selected.json"
node "$o/run.js" $manifest stl-next-full full
node "$o/capture.js" "$d/stl-next-full" "$o/review/next-full.json"
$prior = (Get-Content "$o/review/series.json" -Raw | ConvertFrom-Json).runs
node --max-old-space-size=4608 "$o/cycle.js" "$d/stl-report" @prior next-selected next-full
~~~

先分析失败和不确定项，再改实现。`tracked` 选择原来有效的 861 个优先位置和历次发生过变化的位置，包括已恢复到原值的位置。`after-` 选择既有复核位置及指定轮与初始观测存在原始差异的位置。可在末尾加 `reverse-string` 改变字符串查询顺序。新变化逐点检查后另写手工复核记录，确认复测通过再追加归档顺序和摘要。任何旧轮的漏审都不能通过重跑掩盖。
