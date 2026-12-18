# OpenCV 5.1.0 全量 F12 静态测试

固定源码提交 `e4f78fbcf1a773fbed69e14500e8b734963eb585`。从先前的 [81 个定向位置](opencv_round2.md)扩展到全部 3,485 个 C++ 源文件和头文件。这部分共 1,573,030 行，提取出 2,938,073 个候选位置，含 13,022 处字面量头文件路径。C 和 CUDA 的 559 个源文件只建立了清单，未作为 C++ 查询。

## 查询范围

- 对每个文件读取快照，按 UTF-16 列调用实际后端的 `Project.change` 和 `Project.request`。只对固定源码关闭编辑器轮询。没有驱动 VS Code 界面逐个按键，没有编译或运行 OpenCV。
- 以清单指纹、文件相对路径和源文件字符偏移标识位置。每个文件核对内容散列和查询位置集合后独立提交，脚本中断后可按文件续跑。基准源码、工作后端和试验版本的结果均分开保存。
- [SQLite 结果库](../../build/mkvoc_type_probe/functional/opencv-5.1.0/full/symbols.sqlite3)独立存放。没有合并进正式已验证基线。
- `reference1` 用 LLVM 23 的 C++17 模式逐文件解析，补充本机 OpenCV SDK 的生成头。Kwon 只从快照和系统工具链发现路径，未指定标准时使用 C++23。两者都使用 libclang。此处衡量的是两个入口在给定环境下的落点一致性，不能证明用户在真实构建配置下的跳转正确率。
- 参照目标必须对应物理文件上相符的拼写。对没有编译错误的 1,190 个文件，只统计其中有物理目标的 338,871 个引用。其他文件的 943,728 处参考位置和 7,234 处报错行位置单列。声明、未启用代码、未决重载与无参照位置均未作为正确命中。
- 唯一落点按文件、行、列比较，接受同一编译器符号标识对应的已验证函数定义。多目标包括期望值时仍单列。根据未知宏给出的候选带有 `kwonCondition`，不计入确定命中。
- [独立复查脚本](opencv_identity.py)在无错误的共同翻译单元内读取两个物理位置，核对声明的拼写、精确位置和编译器符号标识。复查结果保留在单独的表中。命名空间可有多个定义位置，类可以有前向声明和类体，符号相同不代表两处物理位置相同。
- [环境复查脚本](opencv_review.py)可重放 C++17、C++23 和移除 SDK 路径后的 C++23 三种条件。切换环境后命中的位置只作为差异线索。早期小批次 `trial089b` 已用这三种条件复查。

## 工作版本与交付版本

`kwon088` 和 `kwon088snapshot` 是安装 0.8.8 后的短测。前者保留逐次文件检查，后者在固定快照内复用缓存。`kwon089` 是首轮修正后的全量工作版本。`fixes089` 用第二轮修正重放出现差异的文件。`release089` 为最后一轮的定向复测，加入无 include 宏、简单析取条件以及非活动分支缓存。不能将不同版本各自较好的结果拼成全量成绩。

### 全量结果

[主测明细](../../build/mkvoc_type_probe/functional/opencv-5.1.0/full/kwon089-summary.json)已记录 3,485 个文件、2,938,073 个位置。其中可直接比较的 338,871 个引用中，320,307 个位置一致，比例为 **94.522%**。其余位置的分布如下。

| 情况 | 位置数 |
|---|---:|
| 未返回落点 | 13,539 |
| 返回的是当前位置 | 89 |
| 条件候选与参照一致 | 487 |
| 多候选包含参照 | 6 |
| 返回位置不同或没有包括参照 | 4,443 |
| 后端请求抛出异常 | 0 |

[逐项差异](../../build/mkvoc_type_probe/functional/opencv-5.1.0/full/kwon089-issues.csv)和[按符号、范围分组](../../build/mkvoc_type_probe/functional/opencv-5.1.0/full/kwon089-breakdown.csv)分别列出了无错误参照、局部参照与报错行。

| 参照目标范围 | 落点一致 | 可比较 | 一致率 |
|---|---:|---:|---:|
| 同一个文件 | 182,535 | 184,346 | 99.018% |
| 快照内的其他文件 | 115,292 | 127,277 | 90.584% |
| 快照外的头文件 | 22,480 | 27,248 | 82.501% |

[逐对核对 4,443 处落点差异](../../build/mkvoc_type_probe/functional/opencv-5.1.0/full/kwon089-identity.csv)时，对 4,399 处非宏位置在共同翻译单元中比较符号标识。3,093 处指向同一实体的声明，21 处指向相应定义，1,147 处属于同名空间的不同定义位置，合计 4,261 处。另有 25 处符号标识不同、113 处尚不能确认，44 处宏没有参加这一身份比对。这些情况均保留原始落点差异。未验证的其余位置也没有计入成功。

最后一个头文件 `modules/ts/include/opencv2/ts/ts_gtest.h` 采用 [24 个分段](opencv_segments.py)，各进程加载完整文档和相同版本的后端。62,055 次请求中，184 次边界重复的查询状态、目标和附加信息一致。按[相同代码与输入指纹合并](opencv_join.py)后写入 61,871 个唯一位置，来源为 `split089`。已停止两份还在串行查询同一文件的重复任务。两侧均有 2,938,073 条唯一位置记录，3,485 个文件全部完成比对。再次核对快照的 4,044 个文件，SQLite 的 `quick_check` 返回 `ok`。

### 定向重放

- [494 个文件的新旧对比](../../build/mkvoc_type_probe/functional/opencv-5.1.0/full/kwon089-to-fixes089.json)覆盖 334,535 个位置。218,080 个可核对位置的直接命中数由 199,537 增至 202,732。新增 3,571 处，原来一致而现在物理落点发生变化的 376 处，经[符号标识核对](../../build/mkvoc_type_probe/functional/opencv-5.1.0/full/fixes089-identity.csv)全部从声明跳到了对应定义。单列 11,504 处条件命中。此批在前 3,480 个文件的差异文件重放完后结束。
- [最终代码的定向复测](../../build/mkvoc_type_probe/functional/opencv-5.1.0/full/release089-summary.json)选取了 21 个问题文件，共 24,674 个位置。14,593 个可核对位置中，11,583 处直接命中、2,655 处条件命中、252 处物理落点不同、103 处没有返回目标。选取的范围集中在缺失生成头、条件分支与宏，不能外推到全库。
- [复查 252 处落点变化](../../build/mkvoc_type_probe/functional/opencv-5.1.0/full/release089-identity.csv)发现 214 处命名空间重开、28 处定义和 7 处声明的身份一致。两处不同符号为 ALIKED 和 LightGlueMatcher。一处 str 在 C++23 环境下匹配。对 [103 处漏跳](../../build/mkvoc_type_probe/functional/opencv-5.1.0/full/release089-review.csv)移除参照侧的 SDK 路径后，58 处成为非活动代码，22 处目标位于 SDK，剩下 23 处包括 find、begin、end、work_type、ElementType、id。所有原始差异保留。
- [交付代码与全量工作版本的共同位置对比](../../build/mkvoc_type_probe/functional/opencv-5.1.0/full/kwon089-to-release089.json)显示，直接命中由 11,218 增至 11,583，新增 393 处，另有 28 处从声明转向定义。
- [11 项源码索引定向测试](test_source_index.py)全部通过。两个 HarfBuzz 生成头均发现备用 AST 解析失败。已缓存此类失败以避免同一文档分支重复重启解析器。该处理不修复底层解析器对这些分支的失败。被捕获的备用解析异常不会计入表中后端请求抛出的异常。


## 复现

在 `mkvoc_type_probe` 目录运行以下 PowerShell 命令。文件清单固定在当前机器上，须保持语料、MSVC 工具链、LLVM 和 SDK 不变。已有同名批次会跳过成功提交的文件。再次执行时给新的测试批次取新名，保留旧结果。使用相同的源码清单即可运行新旧位置比对。

```powershell
$py = 'C:\No_Install_Apps\python\.pixi\envs\default\python.exe'
& $py -E -s -B -X utf8 benchmarks/opencv_inputs.py
& $py -E -s -B -X utf8 benchmarks/opencv_sites.py
& $py -E -s -B -X utf8 benchmarks/opencv_full.py llvm reference1 -j 6
& $py -E -s -B -X utf8 benchmarks/opencv_full.py kwon next -j 6
& $py -E -s -B -X utf8 benchmarks/opencv_score.py next --export
& $py -E -s -B -X utf8 benchmarks/opencv_regression.py kwon089 next
& $py -E -s -B -X utf8 benchmarks/opencv_identity.py next
```

[按文件重放](opencv_replay.py)默认选择指定批次出现可比差异的文件，重新查遍该文件的所有位置。可用 `--file` 指定路径片段或 `--all` 重跑全部。工作版本被替换的四个模块存于 `../build/mkvoc_type_probe/functional/opencv-5.1.0/full/baseline089/`，可通过 `--overlay` 指定。SQLite 表 `passes` 记录代码散列和快照指纹。首次运行时请确认当前解释器和工程依赖与本地 Kwon 配置一致。
