# Kwon 隐式头文件索引审查与纯静态方案

2026-12-15。范围为当前 Kwon Python 后端、VS Code 入口、MKUI 的 Release 编译清单和对应源码。已安装的 [Kwon 0.7.5 入口](%USERPROFILE%/.vscode/extensions/kwon-local.kwon-cpp-ifc-0.7.5/extension.js#L8)指向此工作区。下文第 1 至 5 节保留修改前的审查和验证计划。

## 0.8.2 的实现与实测

[搜索路径](cpp_include_paths.py)和[编译环境](cpp_environment.py)按编译单元恢复显式和隐式包含目录。没有构建记录时，本机安装目录只能提供推测的候选。实际解析根据包含顺序和源码位置建立[头文件索引](cpp_header_index.py)。配置、响应文件和依赖文件变化可触发重新解析。已有 AST 从缓存恢复时也保留编译环境。

Gallery 两处调用均落在本机 SDK 的 `errhandlingapi.h` 第 74 行。[实测记录](../build/mkvoc_type_probe/functional/navigation/results.json)包含 7 份 MKUI 文件和第 63 课的 63 项定向检查。[14 项边界用例](benchmarks/test_navigation_edges.py)单独统计。以下原计划中的其他工具链、平台和组合仍需相应环境复核。

## 1　已复现的问题

[gallery_run.cpp 第 38、39 行](%USERPROFILE%/Desktop/imgui_mk/apps/gallery/llvm/gallery_run.cpp#L38)都调用 `SetUnhandledExceptionFilter`。全局模块片段在 `_WIN32` 分支包含 [windows.h 第 176 行](<C:/Program Files (x86)/Windows Kits/10/Include/10.0.26100.0/um/windows.h#L176>)，继续包含 [winbase.h 第 47 行](<C:/Program Files (x86)/Windows Kits/10/Include/10.0.26100.0/um/winbase.h#L47>)，最终到 [errhandlingapi.h 第 74 行](<C:/Program Files (x86)/Windows Kits/10/Include/10.0.26100.0/um/errhandlingapi.h#L74>)。这里有 SDK 声明，不能据此推断本机有 Windows 内部实现源码。

1. [编译清单](%USERPROFILE%/Desktop/imgui_mk/build/release/compile_commands.json)使用 MSVC 14.52.37025，命令中没有显式包含目录。`.modmap` 与 `.ddi` 有模块信息，这次查询的 Ninja 依赖记录没有头文件边。
2. [CMakeCXXCompiler.cmake 第 95 行](%USERPROFILE%/Desktop/imgui_mk/build/release/CMakeFiles/4.5.1/CMakeCXXCompiler.cmake#L95)的隐式目录为空。[CMakeConfigureLog.yaml 第 1009 至 1018 行](%USERPROFILE%/Desktop/imgui_mk/build/release/CMakeFiles/CMakeConfigureLog.yaml#L1009)却记录了有序的 `ENV{INCLUDE}`，可见 MSVC 14.52.37025、ATLMFC、VS、Windows SDK 10.0.26100.0 的 ucrt、um、shared、winrt、cppwinrt 和 NETFXSDK。日志里有多次配置事件，须匹配配置与工具链，不能简单取最后一组。这是配置时的环境，不能单独证明每次构建进程使用相同环境。
3. [快速预处理](cpp_environment.py#L416)找到并记录了 `windows.h`。[头文件名称导航](cpp_header_index.py#L20)也能单独找系统目录。但[建表入口](cpp_header_index.py#L117)要求至少一个已记录的外部头落在 `ext or env.includes` 中。该文件两组显式目录都为空，直接返回空表，根本没有发起后面的声明索引。
4. 已授权的隔离复现中，两处定义请求均为空。只在内存里将 SDK 的 `um` 目录加入外部目录，两个请求均落在上述第 74 行。前后同一项语法诊断仍在。这个对照验证了现有 libclang 路径的入口问题，不能算作新纯静态后端的通过记录。

## 2　同一工程的相似情况

只读核对 `build/release/compile_commands.json` 中 `apps/`、`imgui_mk/`、`test/` 下 112 个去重现存源文件，跳过第三方及生成目录。逐行查找直接、字面量、尖括号形式的包含，对照当前 SDK 的 um、shared、winrt、cppwinrt 文件。7 个文件有 12 处匹配，命令都没有 Windows Kits 显式路径。此口径不含宏拼接、间接包含、UCRT、STL，不等于逐点失败数。

| 文件与直接包含数 | 观察点 | 当前建表条件的影响 |
|---|---|---|
| [gallery_run.cpp](%USERPROFILE%/Desktop/imgui_mk/apps/gallery/llvm/gallery_run.cpp#L3)　1 | 第 38、39 行函数，另有第 29 行栈回溯、类型和宏 | 两处函数调用已复现。其他符号待逐点复核 |
| [platform_impl.cpp](%USERPROFILE%/Desktop/imgui_mk/imgui_mk/llvm/platform_impl.cpp#L21)　3 | 第 50 行 MultiByteToWideChar、第 58 行 GetFileAttributesW、第 96 行 SHOpenFolderAndSelectItems | 外部目录仅列 Vulkan，直接包含的 cstdlib、windows.h、shellapi.h、shlobj.h 均不在其中。按当前逻辑该索引分支被跳过 |
| [bench_acceptance.cpp](%USERPROFILE%/Desktop/imgui_mk/test/bench_acceptance.cpp#L2)　1 | 第 181 行 GetProcessTimes、GetCurrentProcess | 两个项目头用 ../ 回到兄弟目录。快速扫描对非特定项目只允许回到显式包含根，这里会丢失 native_calls.h 到 Vulkan 的边，剩余 SDK 头无法启动索引 |
| [platform_sdl3.cpp](%USERPROFILE%/Desktop/imgui_mk/imgui_mk/llvm/platform_sdl3.cpp#L10)　1 | 第 31 行 SetEvent、第 36 行 CreateWaitableTimerExW | sdl_window.h 和 native_calls.h 间接包含 Vulkan，可能使整份文件进入索引 |
| [window_impl.cpp](%USERPROFILE%/Desktop/imgui_mk/imgui_mk/llvm/window_impl.cpp#L18)　3 | 第 53、54 行 timeBeginPeriod、timeEndPeriod | 同样依赖间接 Vulkan 路径能被扫描到 |
| [wg2_window_post_native_test.cpp](%USERPROFILE%/Desktop/imgui_mk/test/wg2_window_post_native_test.cpp#L4)　1 | gtest 与 windows.h 共存 | gtest 位于显式外部目录，能触发建表，但不证明 SDK 落点正确 |
| [wg2_native_acceptance_test.cpp](%USERPROFILE%/Desktop/imgui_mk/test/wg2_native_acceptance_test.cpp#L4)　2 | windows.h、imm.h 和 ../ 项目头 | gtest 可以掩盖入口问题，父目录引用仍需单独核对 |

除 Gallery 两处外，表中均为静态审查。其他导航分支可能有独立落点，未运行这六个文件的 F12。删除一个无关外部头不应改变已有 Windows API 的可见性。

## 3　Kwon 中相同模式的风险

| 优先级 | 现有位置 | 风险和修改方向 |
|---|---|---|
| P0 | [头文件表](cpp_header_index.py#L117)、[定义与悬停](semantic_server.py#L629)、[语义着色](cpp_tokens.py#L393) | `ext or env.includes` 是二选一，还把目录分类当成是否建立索引的开关。已有部分保存结果也会截断整表。按当前引用是否已有可信结果决定补查，所有入口共享同一个解析上下文 |
| P0 | [环境提取](cpp_environment.py#L117)、[系统根](cpp_environment.py#L232)、[硬编码 SDK](msvc_frontend.py#L19)、[离线参数](cpp_clang_build.py#L63) | 机器装有 14.51、14.52、14.53。在线按目录倒序选到 14.53.36930，离线已有从 cl.exe 回溯工具集的逻辑。SDK 固定版本，um 和 shared 的顺序也与此工程日志不同。统一从实际目标取值 |
| P0 | [判定包含](cpp23_phases.py#L23)、[快速包含](cpp_environment.py#L378)、[依赖图](cpp_dependencies.py#L216)、[文件打开](cpp_header_index.py#L20) | 对 ../、绝对路径、未配置工程、系统目录及目录外依赖各自判断。项目图可以限制递归范围，但应保留指向外部头的边。不能把 STL 名称表当作物理存在依据 |
| P0 | [缓存和异步结果](cpp_header_index.py#L108)、[重新绑定](cpp_live_workspace.py#L254)、[监听](vscode/extension.js#L314) | 异常可变成空表，空输入的 valid 返回真。只看已命中文件，漏掉新生成或更靠前的头。重绑时配置相同未必重算已打开的树。任务、缓存和刷新均须校验输入代次 |
| P1 | [目标发现](cpp_build_context.py#L91)、[构建目录选择](cpp_build_context.py#L216)、[编辑入口](semantic_server.py#L190) | 只展开 .modmap、未消费一般 .rsp 及 File API 编译组。多个目录可能先命中旧配置。仅有 # include、强制包含、打开 .h 或 .inl 时可能没有目标上下文。头文件需继承实际使用者的配置 |
| P1 | [编译环境](cpp_environment.py#L101)、[调用参数](cpp_header_index.py#L68) | 固定 x64、_MSC_VER、C++23 等信息，未忠实反映 /X、/FI、语言模式、目标架构。/D 与 /U 按完整字符串去重会破坏重复定义的最终顺序 |
| P1 | [模块后备](cpp_module_events.py#L23)、[通用后备](semantic_server.py#L632)、[模块扫描](cpp_dependencies.py#L88) | 有 # 或全局模块片段的文件被模块后备拒绝，普通后备又跳过模块文件。import <header> 能记录依赖，快速头索引只消费 #include，二者之间仍有缺口 |
| P1 | [坐标过滤](cpp_header_index.py#L98)、[手动预处理映射](cpp_headers.py#L15) | 源词和目标必须相同会漏掉 A/W 别名和拼接宏。手动映射按名称收集，不能代替作用域和重载匹配。分开保存宏定义、展开链、最终声明 |
| P2 | [快速头扫描](cpp_environment.py#L361)、[后台队列](cpp_header_index.py#L16) | 深度 12、总量 4 MiB 上限可能中断，外部头只提取少数宏。当前单 worker 加同步等待可能卡住后续请求。遇到预算上限应保留待处理边，前台可取消并提升优先级 |

## 4　纯静态方案

### 第一步　恢复当前翻译单元的搜索环境

纯静态路径只读源码、编辑器缓冲、本地配置和可用元数据，不启动 cl、Clang、Ninja、CMake 或构建脚本，不要求 IFC、OBJ、PCH 或联网。区分“从哪里找到候选目录”和“编译器按什么顺序搜索”。前者按可信度取证，后者服从目标工具链的规则。

1. 用工程、构建目录、配置、目标、平台、翻译单元及工作目录确定上下文。优先用户已选配置。多个目标的搜索序列不一致时分别求解，不合并目录。头文件由包含它的翻译单元提供上下文，独立打开且有多个使用者时展示差异。
2. 从该翻译单元的命令与已保存环境读取有序参数。支持带空格的路径、引号、响应文件编码、重复项、相对目录、/I、/external:I、/external:env、/D、/U、/FI、/X、/std、/Zc、/Yu、/Fp 和头单元映射。按驱动语义在原位处理响应文件，遇到丢失、循环或不支持的嵌套记录不完整，绝不执行其内容。
3. 按匹配的目标读取 CMake File API 的编译组、工具链、编译器文件、缓存、配置日志和可静态展开的预设。记录来自哪个文件和哪次配置。隐式目录可不出现在命令行，见 [CMake 隐式包含目录](https://cmake.org/cmake/help/latest/variable/CMAKE_LANG_IMPLICIT_INCLUDE_DIRECTORIES.html)。已存在的依赖跟踪只证明当时读过哪些文件，空记录不证明没有头文件。
4. 没有构建目录时，先看项目明示的静态配置、工具链路径和可确定的源码相对路径。再从实际 cl.exe 路径回溯同一版本的 VC/include，结合 WindowsSdkDir、WindowsSDKVersion、本机只读 KitsRoot10 和已安装版本目录。VS Code 进程环境与配置日志都是有来源的候选。不要盲选最新 SDK，不从其他目标借目录，不把下载的测试库加入全局搜索路径。
5. 没有任何外部线索时，只能证明当前可见的文件关系。同样的源文件和命令可在两个终端使用不同的 INCLUDE，分别选中 A 和 B 下的同名头。观察输入相同，纯静态算法无法判定真实构建用哪份。提供目标级覆盖与候选说明，避免静默选中错误版本。

### 第二步　用一个解析器决定文件和可见性

- 对 MSVC 的引号包含，依次考虑发起文件目录、实际包含栈的父目录、显式目录及有效的隐式环境。尖括号跳过本地包含栈。/X 禁止隐式标准路径，仍保留合法显式路径。参见 [MSVC 的搜索顺序](https://learn.microsoft.com/en-us/cpp/build/reference/i-additional-include-directories?view=msvc-170)和 [/X](https://learn.microsoft.com/en-us/cpp/build/reference/x-ignore-standard-include-paths?view=msvc-170)。其他驱动另用各自规则。
- 保留原始拼写和规范路径。允许合法 ../ 指向工作区或已信任根，处理大小写、空格、盘符、长路径、链接和目录连接。未授权网络路径、根外跳转、权限错误、文件写入中与真正不存在分开记录。已经选中的头如果暂时不可读，不能偷偷改选后面的同名头。
- 头文件 F12、__has_include、依赖扫描、预处理、声明索引、悬停和着色消费同一份结果。分开记录命中、未命中、歧义、受限、正在生成、预算耗尽。目录分类只控制展示和缓存策略。即使只有一个隐式头也能开始解析。
- 按包含顺序传递宏和条件状态。支持续行、注释、对象宏、函数宏、变参、字符串化、标记拼接、宏形式包含和 __has_include。未知分支保存条件，不能当成同时可见。处理 include guard、pragma once、重复包含和 X-macro，循环检测按活动栈和状态进行，不能用全局文件去重代替。
- 只展开查询所需的可达头，索引函数、类型、别名、宏、命名空间、作用域、参数及可见条件。保留 SAL、WINAPI、__declspec、extern "C" 的物理坐标，区分 UTF-8 字节、UTF-16 列和 #line。处理局部遮蔽、重载与别名后再决定落点。宏名默认跳宏定义，另提供展开后声明。纯名称匹配只能产生候选。
- 全局模块片段的包含对本单元有效，不应自动传播给导入者。分别处理命名模块、导出、分区、头单元和 PCH。区分文本包含、头单元导入和命名模块的宏可见性。只有二进制且没有原始头或映射时明确说明缺失信息。

### 第三步　增量更新与可解释结果

按目标上下文、工具链、搜索顺序、条件宏、包含栈、文件内容和编辑版本缓存。共享词法结果，按上下文分开保存预处理和绑定。记录命中路径之前检查过的缺失路径，监听文件新建、删除、改名、生成目录与响应文件变化。发生变更沿反向边只使受影响的单元失效。

异步任务携带版本，发布前复核。临时错误短期重试，待生成和失败结果不能持久化为成功的空表。文件已变动时旧结果不能直接返回。限制队列、内存和递归，按依赖层并发，前台 F12 可抢占预热工作，冷启动允许显示索引进度。

建议增加“解释此处 F12”。显示选中目标、每个搜索根的来源和顺序、跳过理由、命中的物理头、条件宏、包含链、声明坐标、缓存时间以及失败阶段。将“已确认”“按配置推断”“有歧义”“无源码或缺少上下文”分开，路径可信度与符号绑定可信度独立报告。

## 5　验收顺序

以下为最初的验收范围，实际覆盖见上方记录。固定小样例写入独立测试集，变化中的 MKUI 只做功能验证。

1. 先测仅隐式 SDK、加无关 /I、加未使用 /external:I、再加入或撤掉 gtest 和 Vulkan。原 API 的文件与 UTF-16 坐标应不变。核对本表 7 个文件，覆盖函数、类型、常量、宏和 ../。
2. 交换两个同名头顺序，切换 Debug/Release、x64/ARM64、SDK、多目标、/X、/FI、响应文件、无构建目录和不完整配置。无法消歧时必须说明候选来源。
3. 加入条件宏、UNICODE A/W、动态包含、局部同名、非活动分支、头单元、PCH、循环、深层目录、坏编码、同路径原子替换、中文和非 BMP 字符。未保存编辑与磁盘结果分别核对。
4. 每项在冷缓存、热缓存、生成前后、重开文件和旧任务延迟完成时复查。对照包含文件、目标符号、悬停和着色。漏跳、错跳、多余候选、无证据和无物理源码分别计数，不把编译成功或候选中包含正确项当作唯一落点正确。
