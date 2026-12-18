# Kwon 0.8.2 工作区索引

## 增量更新

- [隐式头文件](implicit_headers.md)按当前编译单元查找，保留 CMake 环境记录、强制包含和按顺序搜索的目录。当前环境可能与历史构建环境有差异。
- [构造函数跳转](constructor_navigation.md)区分定义中的构造调用与后续变量引用。依赖闭包或重载证据不完整时保留变量身份。
- [原版 VS Code 插件](vscode/README.md)提供可选的 Kwon Tide 主题。主题由用户自行选择。
- 本轮仅验证指定文件与边界样例，未统计全库跳转正确率。

## 为什么重建后仍然跳不进去

早期实现用入口文件同级目录找模块。第 63 课的 `src/main.cpp` 导入 `desk.history`，它的接口在 `src/windows/history.cppm`。同课的 `src/ui/history.cppm` 声明的是 `desk.ui:history`。仅看文件名会混淆这两个位置。预先打开接口会把声明放入会话，让问题暂时消失。

此外，旧的 mkvoc 实时会话会把早期验证用的源码和 IFC 载入当前工程。模块文件搬迁后，过期路径和新路径可能同时出现在 F12 结果里。现在只允许明确选用的快照会话使用归档坐标。

## 如何查找

1. [构建上下文](cpp_build_context.py)从 CMake File API 的 codemodel v2、编译数据库、目标的模块文件集及依赖中确定当前翻译单元可见的源文件，读取 MSVC 的 `.modmap`、`.ddi` 和 `CXXModules.json`。不运行工程提供的命令。
2. [源码索引](cpp_live_workspace.py)按项目、构建目录、配置和目标隔离。同一目标按模块声明建立映射，处理分区和循环依赖，按依赖顺序载入可达的单元。缺少构建信息时在当前 CMake 源码范围或 `src` 目录扫描。没有文件依据时不猜相同文件名。
3. 编辑器中未保存的声明覆盖磁盘版本。读取 IFC 提供的源码地址前核对文件哈希。发现截断的构建记录时保留仍有效的源码索引，待文件稳定再读。
4. [头文件索引](cpp_header_index.py)按翻译单元的搜索顺序处理引号和尖括号，识别外部包含目录。第三方头文件内的声明可以通过经过源码校验的引用表或按需 libclang 查询定位。首次分析大型库可能需要等待。
5. [扩展](vscode/extension.js)合并文件事件，在窗口重新获得焦点、前台定时轮询和查找定义时复核变更。重新生成模块无需重启编辑器。
6. [SQLite 运行时缓存](cpp_workspace_cache.py)位于 `build/mkvoc_type_probe/workspace/kwon-index.sqlite3`。内存中编辑的内容不作为已验证的磁盘索引发布。回归库 `f12-history/verified.sqlite3` 单独保存每轮证据，运行时不会读取测试答案。

## 设置与边界

同一个文件属于多个目标时，使用工作区设置明确选择目标和配置，例子如下。

```json
{
  "kwon.cpp.buildDirectory": "out/build/release",
  "kwon.cpp.configuration": "Release",
  "kwon.cpp.target": "lesson63"
}
```

普通工程可将三项留空。支持直接指定构建目录和常见预设路径。复杂预设继承、生成器表达式和任意构建脚本没有通过执行 CMake 来求值。源码扫描不能重建所有编译选项。混合头文件和模块的 libclang 分析不直接加载 MSVC 的 BMI，模板和宏仍可能缺少独立类型证据。

## 验证

从 Kwon 仓库根目录执行。完整工程测试用独立的轮次目录。绑定刷新在 Kwon 缓存中保留旧记录，再发布仍与磁盘输入相符的新记录。

```powershell
$exe = 'C:/No_Install_Apps/python/.pixi/envs/default/python.exe'
$id = Get-Date -Format 'yyyyMMdd-HHmmss'
& $exe -E -s -B -X utf8 mkvoc_type_probe/benchmarks/workspace_verify.py
& $exe -E -s -B -X utf8 mkvoc_type_probe/learn_refresh.py
& $exe -E -s -B -X utf8 mkvoc_type_probe/learn_f12.py "learn-$id" --suite mkui-learn-expanded
& $exe -E -s -B -X utf8 mkvoc_type_probe/benchmarks/refresh_voc.py "bindings-$id" --jobs 2
& $exe -E -s -B -X utf8 mkvoc_type_probe/voc_f12.py "full-$id" --jobs 4
& $exe -E -s -B -X utf8 mkvoc_type_probe/benchmarks/workspace_audit.py "full-$id" "audit-$id"
```

[工作区核查](benchmarks/workspace_audit.py)分别报告模块路径与位置、头文件路径、AST 诊断和查询异常。没有物理文件的相对路径会导致核查失败。非活动分支需有相同源码的预处理记录才能单列。普通符号的漏跳、跳回自身和可疑坐标单列在 `unresolved.csv`，有落点不能证明语义正确。

[VS Code 扩展宿主测试](host_tests/workspace.js)使用隔离工作区，核对 F12 实际落点和定义、补全、悬停、引用、语义令牌、原生大纲。另见[课程回归](learn_f12.md)和[标准库验证](f12_history.md)。

## 0.8.1 本机验证记录

验证使用 [VSIX](../build/mkvoc_type_probe/vscode/kwon-cpp-ifc-0.8.1.vsix) 和本机 Kwon 仓库中的分析服务。隔离扩展宿主为 VS Code 1.150.0。

| 范围 | 结果 |
|---|---|
| [工作区测试](../build/mkvoc_type_probe/workspace-verify/report.json) | 74 项通过。包括先打开入口、无构建目录、新建目录、IFC 写入中断、替换及删除、同名目标、移动接口、循环和共用依赖 |
| [旧版刷新用例](../build/mkvoc_type_probe/learn-f12/refresh.json) | 13 项通过 |
| [课程宿主](../build/mkui_type_probe/learn-editor/report-0.8.1.json)及[工作区宿主](../build/mkui_type_probe/workspace-host/report.json) | 35 项及 13 项落点核对通过，实际 F12 分别打开第 47 课 workbench.cppm 第 33 行和第 63 课 windows/history.cppm 第 1 行。后者另检验五个编辑器接口 |
| [LibTorch 宿主](../build/mkui_type_probe/workspace-host/headers-report.json) | 两个 script.h、Module、eval 和两处 load 均落在预期文件及行号。隔离副本的首次类型查询耗时 18.05 秒，后续三次为 71、7、8 毫秒 |
| [mkui_learn](../build/mkvoc_type_probe/f12-history/reports/mkui-learn-expanded/expanded04/coverage.json) | 64 课、126 个文件、5,054 处均有落点。3,045 处独立预期一致，SQLite 保护样例无回退，2,009 处待核实 |
| [mkvoc](../build/mkvoc_type_probe/voc-f12/workspace07/workspace.json) | 774 个文件、172,443 行，AST 诊断与查询异常均为零。[模块](../build/mkvoc_type_probe/voc-f12/workspace07/modules.csv) 2,897 处和[头文件](../build/mkvoc_type_probe/voc-f12/workspace07/includes.csv) 1,218 处命中，另两处 POSIX 头文件位于 Windows 非活动分支 |
| [MSVC 固定样例](../build/mkvoc_type_probe/f12-history/reports/msvc-stl-cxx23/round37/physical.json) | 272 个文件，排除 1,513 处无独立落点后，按已有复核规则确认 295,430 / 295,710，约 99.9053% |

### 结果边界

- mkvoc 对应 [SHA-256 清单](../build/mkvoc_type_probe/voc-f12/workspace07/manifest-sha256.json)与 [774 个文件副本](../build/mkvoc_type_probe/voc-f12/workspace06-source)。采集开始、结束和副本哈希一致。后续后端变动需另测。只改了原项目 test_rank_sync.cpp 第 4 行的相对路径。辅助 libclang 在该文件中仍未绑定 BucketSampler，类型声明见 voc.compute.training。该项需要结合编译上下文核实。
- [普通符号明细](../build/mkvoc_type_probe/voc-f12/workspace07/unresolved.csv)保留 4,932 处无目标、160 处回到自身。包含属性、编译器扩展及声明位置。另有 134 处多候选。模块、头文件导航验证通过不能推导出所有 C++ 符号都正确。
- 标准库采用已有复核规则，属于固定样例回归。[未排除样例的统计](../build/mkvoc_type_probe/f12-history/reports/msvc-stl-cxx23/round37/coverage.json)为 99.0519%。[物理位置剩余项](../build/mkvoc_type_probe/f12-history/reports/msvc-stl-cxx23/round37/open.csv)有 155 处无位置、108 处未确认、17 处差异。[历史比较](../build/mkvoc_type_probe/f12-history/reports/msvc-stl-cxx23/round37/summary.json)与第 36 轮无变化，156 项未批准，未合并到标准库保护库。部分独立头文件预处理输出缺少传递包含文件的提示。
- [超时测试](host_tests/watchdog.js)通过模拟时钟确认，排队中的悬停不会中断持续有响应的查找定义请求。连续 120 秒无响应才回收进程。运行命令为 `node --test mkvoc_type_probe/host_tests/watchdog.js`。
