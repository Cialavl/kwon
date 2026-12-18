# mkvoc 源码的 F12 全量巡检

仅在要求验证当前版本时，从 Kwon 仓库根目录执行。下列命令使用专用 Python。扫描只向 Kwon 的定义接口发请求，源码中的程序不会运行。输出目录为 `build/mkvoc_type_probe/voc-f12`。

```powershell
$python = 'C:/No_Install_Apps/python/.pixi/envs/default/python.exe'
$run = 'current-' + (Get-Date -Format 'yyyyMMdd-HHmmss')
& $python -E -s -B -X utf8 mkvoc_type_probe/voc_f12.py $run --jobs 6
& $python -E -s -B -X utf8 mkvoc_type_probe/voc_report.py $run
& $python -E -s -B -X utf8 mkvoc_type_probe/voc_pairs.py $run
& $python -E -s -B -X utf8 mkvoc_type_probe/voc_review.py $run
```

## 如何读结果

用浏览器打开对应轮次的 `review.html`，可以按源文件、符号名或代码筛选无目标、多候选和落点分歧。位置链接使用 VS Code 的文件协议。只在本机查看，页面中包括源码片段及本机路径。

- 全量扫描使用新的轮次名。只比较本轮开始、结束及生成报告时的源码清单与 SHA-256。旧位置不参与复核，辅助索引只有在输入仍匹配时才使用。
- `report.json` 和 `issues.csv` 保留所有原始状态。每个模块名只请求一次。关键字、字符串、注释、预处理指令行和最初已识别的纯声明不计入引用。函数声明与函数体单列。
- `audit.json` 把后续解析确认的新声明、属性、编译器扩展与引用分开。无目标、跳回自身、字面坐标不匹配都不计为成功。宏生成的标识符记录实际宏调用点。列号从 1 开始。
- `unresolved.csv` 为待查引用，`candidates.csv` 保留候选集合，`non-references.csv` 保留无可跳转目标的声明、属性等。每份文件的完整请求和目标存于相对路径对应的 `.json.gz`。
- `functions.csv` 列出全部函数入口。`pairs.csv` 只复核限定名、所属模块、签名均匹配，而且声明与定义各有一处的入口。签名匹配和导航共享 Kwon 的签名模型。
- `different-targets.csv` 按文件、行、列严格比较 Kwon 与辅助表。命名空间可以多次打开，同一类型也可能分别命中前置声明和完整定义。辅助表参与了实际跳转，不能把两者的重合率当作独立正确率。

以下是旧版本的索引和复核流程记录。历史轮次已停用，当前功能验证不使用这些对照命令。

## 辅助索引

### 大纲与语义颜色

从已有 bindings 补充外部库的标识符类别时，运行 `voc_kinds.py`。它根据物理声明位置选择输入，保留外部头文件修改时间、大小、UTF-16 行列和名字。不会执行编译数据库中的命令。更新 F12 缓存后，可在下一次扫描中选择相应的对照目录。

```powershell
& $python -E -s -B -X utf8 mkvoc_type_probe/voc_kinds.py --jobs 4
& $python -E -s -B -X utf8 mkvoc_type_probe/voc_kinds.py --jobs 4 --refine-files build/mkvoc_type_probe/voc-editor/needs-roles.txt
& $python -E -s -B -X utf8 mkvoc_type_probe/voc_kinds.py --jobs 4 --branches --refine-files build/mkvoc_type_probe/voc-editor/needs-branches.txt
& $python -E -s -B -X utf8 mkvoc_type_probe/voc_editor.py current --reference round9 --jobs 6
```

结果位于 `build/mkvoc_type_probe/voc-editor/current`。issues.csv 检查标识符坐标、大纲排序、父子范围、可选中名字和声明缺失。references.csv 对比能找到项目声明的单一落点。uncolored.csv 保留单一同名 F12 目标里未着色的位置。没有独立声明的外部库位置只统计覆盖率。返回同一语义类别不代表类型完全正确。

上面两份可选的增量列表只包含待处理源文件的相对路径，每行一个。可从 uncolored.csv 的 file 列去重得到。第一遍通过引用方获得符号类别。增量模式直接读取声明坐标，`--branches` 还会在隔离的条件分支中查找声明。索引不保存待测位置的预期颜色。

### 编译器辅助表

`voc_clang.py` 将模块接口投影到隔离的头文件副本。它读取 Ninja 中的宏、包含路径和架构选项，使用 MSVC 的标准库头文件与本机 LLVM 23 建立语义索引。当前机器的 DLL、Python 接口和预编译头保存在输出目录。工具不会安装依赖。语法投影会改变模块可见性，关闭分支的结果仅用于该分支，存在诊断的翻译单元需单独审查。

```powershell
& $python -E -s -B -X utf8 mkvoc_type_probe/voc_clang.py --prepare --detailed --refine --instantiate --jobs 4
& $python -E -s -B -X utf8 mkvoc_type_probe/voc_instances.py --jobs 4
```

可用 `--list` 限定需要重新建表的文件，列表每行一个相对于 mkvoc/code 的路径。`voc_instances.py` 从导入方提取实例化时绑定的模板名称，将同一个引用的不同目标并列保存。Kwon 读取已保存的表时核对源文本摘要、记录的依赖文件时间和大小以及编辑器内存版本。索引缺失、过期或缓冲区已改动时，使用现有实时解析器。重新生成辅助表需要显式运行建表脚本。

`--instantiate` 启用隐式实例化的引用采集。对宏体引用，读取实际拼写位置。对 std::ranges 的一部分按值谓词，可从导入方已经实例化的标准容器元素查找唯一的公开无参成员。编译器仍未绑定时，工具也会尝试在内存中给直接调用的谓词写出范围值类型。若嵌套类默认成员初始化导致解析失败，则仅在头文件投影里尝试同类型默认参数。两个补充视图都要求没有错误诊断，只用于补空，记录在 `predicate_sites` 和 `recovery_sites`。这些视图和实例化辅助表都不构成独立编译器基准。

库的 SDK 接口和实现不在 mkvoc 源码统计范围内。`host_tests/sdk_implementation.js` 单独检查从调用到 SDK 声明、从 SDK 到源码、从调用直达实现以及从源码回到接口的 VS Code 查询。源码映射见 `source_roots.json`。

## 编辑器 AST 和补充导航

voc_ast_audit.py 按原始文件字节记录 SHA-256、每条诊断的物理位置、节点和声明数量、项目头文件和外部头文件路径。独立的初始化项片段以列表形式解析并移除临时声明。编辑器只投影头文件指令和能从辅助表追溯的 ABI 标注，完整的编译诊断另行统计。voc_ast_checks.py 包含错误源码、缺失头、片段坐标和未保存缓冲区的正反例。

voc_specializations.py 的两个参数为相对 code 的导入方和接口文件。它用导入方的实际模板实例化遍历调用链，包括标准库转发的闭包。只在内存投影中尝试补全依赖成员调用缺少的 template，并要求复查无编译器错误。只记录可映射回原源码、且原始辅助表尚未覆盖的成员。输出位于 voc-f12/specializations。

voc_posix.py 接受相对 code 的源文件和可选的 --sysroot 路径。默认使用 build/mkvoc_type_probe/sysroots/linux-amd64/usr/include 的隔离头文件，按 x86_64-linux-gnu 的配置对非 Windows 分支所引用的头文件进行独立索引。输出位于 voc-f12/posix，仅用于已确定的关闭分支。两个补充表都检查源文件摘要、依赖文件时间和大小以及当前未保存的文档。更改相关源码后需要重新提取对应的补充表。

原始扫描的 origins 单列宏形参、拼接函数和未实例化的候选。host_tests/remaining.js 通过隔离扩展宿主复查之前的 24 个位置，比较实际文件行号、拼写、候选数量和语义分类。

## 0.7.2 的符号身份复核

voc_definitions.py 从当前 bindings 记录提取前置声明。它用现有 PCH 查找同一 USR 的完整定义，仅保存声明到定义的物理位置、已验证的预编译头配置及文件时间和大小。该表存放在 voc-f12/type-definitions.json，原始编译器落点保持不变。源文件或头文件改动后，失效的补充索引不参与导航。

全量运行 voc_f12.py、voc_report.py 和 voc_pairs.py 后，以同一轮次名运行 voc_adjudicate.py，再运行 voc_review.py。默认对照 round11，原始行列变化和未确认候选分别保存在 different-targets.csv、overlap.csv。adjudication.csv 保留原分歧、复核依据及双方坐标。

复核会从头文件重新读取编译器声明，不加载导航用的类型映射或 PCH。对标准库还核对当前 MSVC 的 std IFC。项目内按所属命名空间、模块、链接属性及函数签名判断。候选集存在交集但不能确认唯一目标的引用全数计为未确认。该指标使用了辅助表，不能外推为独立的 C++ 正确率。

## 0.7.4 的重载与模板跳转

原始 Clang 记录可能同时列出模板定义处的全部重载和具体实例中的实际引用。原始表继续独立保存。补充索引只接受已经在原候选内、具有具体绑定证据的目标。一个模板在不同实例中实际引用了多个目标时，F12 保留这些目标。

1. voc_overloads.py 从 bindings 找到有多个目标的源码位置和引用其模块的单元。`--list` 列出工作项，`--select` 和 `--skip` 按相对路径过滤。扫描时使用 CXIndex 的实际引用和实例化函数体。OVERLOADED_DECL_REF 本身不能证明选中了哪个重载。各单元记录写入 overload-traces。
2. 遇到只暴露模式的回调，可用 voc_lambda_overloads.py 传入 `相对源码路径=函数作用域`，从同一份 Clang JSON AST 对照 foundReferencedDecl 身份和第二处已绑定的调用。不同进程的 AST 地址不能互相比较。
3. voc_msvc_overloads.py 对 Clang 报重载歧义且符合条件的单行命名空间函数，在全局模块片段中追加带不同诊断标记的等价重声明，仅操作私有副本。MSVC /Zs 读取已有 IFC，只有诊断对应准确的文件、行、列且检查成功时才收录。没有编译项目目标、链接或调用可执行程序。
4. voc_overloads.py --merge 检查源码摘要、输入文件状态、原始候选和各项证据，生成 overloads 索引。若有漏项或冲突则停止合并。读取时检查原绑定表、源文件、导入方和目标依赖的状态及编辑器中的未保存版本。补充结果只能收窄原始集合。
5. 运行 voc_f12.py、voc_report.py、voc_pairs.py 和 voc_adjudicate.py 后，运行 voc_overload_audit.py 和 voc_review.py，均传入同一轮次名。voc_overload_audit.py 默认与 round13 逐项比较，检查是否存在范围外的变化。verified-results.csv 按位置记录证据，overlap.csv 保留未经消歧的 Clang 集合。两张表使用不同口径。

扩展宿主的 host_tests/overloads.js 核对已保存的 87 处完整目标集合，host_tests/outline_edge.js 核对整行装饰及边缘居中，host_tests/tabs.js 核对原生跳转后的标签位置、返回历史和固定标签。
