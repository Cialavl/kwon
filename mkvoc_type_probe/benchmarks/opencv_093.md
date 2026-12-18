# Kwon 0.9.3 · OpenCV 5.1.0 全量复核

本轮以 [上一次报告](opencv_092.md) 的 885 个异常文件、163,976 条编辑器诊断和 33 个条件提示为起点。只读使用 [OpenCV 源码](../../codebuild)、MSVC Release 构建和原来的 LLVM 参照。未重编或运行 OpenCV。

## 编辑器 AST

| 位置 | 文件数 | 旧版有诊断的文件 | 旧版诊断 | 新版编辑器诊断 |
| --- | ---: | ---: | ---: | ---: |
| 直接编译 | 1,141 | 337 | 105,077 | 0 |
| 作为头文件或片段包含 | 584 | 200 | 16,745 | 0 |
| 本次构建未观察到 | 976 | 348 | 42,154 | 0 |
| 合计 | 2,701 | 885 | 163,976 | 0 |

第一次全量运行 `kwon093` 还剩 4 条。两个构建目标已有独立 AST，着色或查询普通符号时却又启动了单一配置的头文件索引。修复后，多目标视图只向需要单一符号的接口提供各生效目标一致的绑定。调用约定宏的重试单独更新符号表，保留已经验证的编辑器视图。

第二次全量运行 `kwon093final` 对全部 2,701 个文件直接请求了 `editorAst`。选区限制传输的节点数，诊断来自整棵文件树。14 个没有 F12 位置的文件也做了查询。共记录 9,054,730 个节点，各目标和分支视图可能包含相同的源码位置。

- 1,819 个文件使用 cxx-frontend。对列表和语句片段补上对应的外层语法，再将节点映射回原文。
- 534 个文件在快速解析出现诊断后使用真实构建入口的 libclang 树。只有编译入口、源文件与包含关系匹配且没有错误时才会切换。多个目标保留各自的子树，重复包含保留展开信息。
- 348 个构建外文件使用补充源码文法，其中 C++ 292 个、Objective-C 56 个。只有不含语法错误或缺失节点的树才可替换原树。

**统计边界**　打开文件时的快速解析仍报告 145,068 条诊断。调用约定等信息补齐后的内部绑定树仍记录 142,997 条。这些计数与最终编辑器 AST 分列保存在[逐文件清单](../../build/opencv-5.1.0/f12/kwon093final-editor.csv)中。快速解析器本身仍有局限。

源码视图不会推断缺失 SDK 的实际宏值。190 个构建外文件保留了 268 条缺失头文件提示和 48 条预处理 `#error` 信息。 缺少编译上下文仍然影响语义验证。详见[原始上下文提示](../../build/opencv-5.1.0/f12/kwon093final-context.csv)。源码方言适配保留扩展标记、宏的词法内容和物理范围，未展开的宏不具有已实例化的语义。无可靠解析树时保留初始诊断。

## F12 与构建范围

[全量查询](../../build/opencv-5.1.0/f12/kwon093final-audit.json)覆盖 2,379,184 个位置。52 个目标的 1,168 个编译单元包含 61,555 对 MSVC 文件关系。两次构建范围扫描的[行状态](../../build/opencv-5.1.0/f12/activity093final-lines.csv)和[文件统计](../../build/opencv-5.1.0/f12/activity093final-files.csv)的 SHA-256 完全相同。所有 320,626 个确定排除的位置都未返回落点。

| 可核对的项目内引用 | 数量 | 单一落点匹配 | 单一落点一致率 | 计入已核实集合 |
| --- | ---: | ---: | ---: | ---: |
| 全部 | 987,338 | 986,410 | 99.906010% | 100% |
| 跨文件 | 351,737 | 350,809 | 99.736167% | 100% |
| 头文件内发起 | 136,839 | 135,911 | 99.321831% | 100% |
| 直接编译文件内发起 | 850,499 | 850,499 | 100% | 100% |

[原有 33 个位置](../../build/opencv-5.1.0/f12/conditions093.json)包括 25 个多目标位置、7 个重复包含和 1 个嵌套宏。逐项核对了实际路径、行列和生效目标。[两个目标分别选择时](../../build/opencv-5.1.0/f12/targets093final.json)的检查为 62/62 和 44/44。重复展开确实存在多个物理落点的 [928 组候选](../../build/opencv-5.1.0/f12/kwon093final-sets.csv)仍保留。单一落点指标不把这些集合算作命中。

[与 0.9.2 的逐点差异](../../build/opencv-5.1.0/f12/kwon093final-changes.csv)覆盖旧版 `kwon092final` 和头文件刷新批次 `kwon092spell`。112 个位置的返回值或附加说明变化，33 个有条件的项目内单一落点全部转为直接匹配。只有 1 个位置改变了落点列表，是构建外 OpenVINO 片段的 `filterApplied` 从无结果变为有结果。没有丢失旧结果。较早的 `kwon1` 批次中有 16 个旧单一落点现为已核实的候选集合。

[2,199 次历史查询回放](../../build/opencv-5.1.0/f12/activity093final-verified.csv)覆盖 1,291 个位置，1,280 个直接匹配，10 个是同一个命名空间。余下一个是 [ALIKED::Params()](../../codebuild/modules/features/include/opencv2/features.hpp#L929)。旧记录选择第 908 行类型名，当前 Kwon 与本次使用的 LLVM 参照都选择第 910 行构造函数。

这里的 0 处待核实限于原来的 33 处及项目内可核对分母。全部请求中还有 11,481 条携带条件信息，其中 8,834 条在构建范围外，2,647 条来自头文件，包含已核实的多落点、声明本身和无可靠单一参照的查询。条件提示功能仍然保留。

分母限定为同一构建、同一入口、LLVM 能提供项目内可靠落点的位置。编译环境缺失、构建外、外部库、未决重载、恢复解析和无可靠参照的位置不计入该分母。Kwon 的构建视图和参照都使用了 Clang，这项一致率不能证明所有源码的独立语义正确率。

## 复查入口

- [诊断汇总](../../build/opencv-5.1.0/f12/kwon093final-diagnostics.json)和[诊断基线](../../build/opencv-5.1.0/f12/ast093fullbase.sqlite3)
- [最终版本的原版 VS Code 隔离宿主记录](../../build/opencv-5.1.0/f12/activity093-final-host.json)和[宿主用例](../host_tests/activity093.js)
- [全量脚本](opencv_built.py)、[条件验证](opencv_conditions.py)、[回归审计](opencv_ast_audit.py)和[汇总脚本](opencv_trace_summary.py)
- [上下文 AST](../cpp_context_tree.py)、[构建外源码语法](../cpp_source_tree.py)和[固定文法版本](../ast_frontend/requirements-syntax.txt)

本机扩展从 Kwon 工作区加载 Python 后端。附加文法安装在 `build/mkvoc_type_probe/ast/grammars`。在与构建相同的 x64 MSVC 环境中运行以下命令可复查本轮数据。新跑批次需换标签以免复用已有记录。

```powershell
$exe = 'C:\No_Install_Apps\python\.pixi\envs\default\python.exe'
$bench = 'mkvoc_type_probe/benchmarks'
& $exe -E -s -B -X utf8 "$bench/opencv_conditions.py"
& $exe -E -s -B -X utf8 "$bench/opencv_ast_audit.py" --label kwon093final
& $exe -E -s -B -X utf8 "$bench/opencv_trace_summary.py" --kwon kwon093final --oracle llvm092 --prefix activity093final
```
