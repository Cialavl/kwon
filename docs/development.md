# 开发与架构

## 分层

```text
VS Code 原版扩展（extension/）
  └─ LSP 客户端（clangd.js）
       └─ clangd（llvm/clang-tools-extra/clangd/）
            └─ Clang / LLVM（llvm/clang/, llvm/llvm/）
```

### extension/

- 只通过原生 clangd LSP 提供语义能力和导航；
- 不包含 Python 运行时，不启动 `semantic_server.py` 或旧 MSVC Python 辅助进程；
- 从 CMake 编译数据库和模块图读取工程信息。正式缓存写入工程的 `.kwon/`，测试缓存写入 `build/dev/`。
- `nativeNavigation.js` 使用模块图定位导入，普通导航保留 clangd 候选，只在确认源码镜像一致时转换路径。

#### 可选构建目标与头文件

主构建没有启用工具或测试目标时，可以将同一源码树的其他 CMake 构建目录填入 `kwon.cpp.additionalBuildDirectories`。默认值为 `[]`。目录可相对工作区，也可使用 `${workspaceFolder}`。扩展只读取已有的编译数据库和 CMake File API，不执行配置或构建。

主构建优先保留同一源文件的全部命令。补充目录按顺序提供主构建缺少的工程内源文件，同一文件首次命中时保留该目录的目标变体。两个构建目录的 `CMakeCache.txt` 必须指向同一源码树，且生成器、工具链、编译器和构建配置相符。显式的目标或配置筛选仍生效。没有归属目标的独立源码需要由工程为它提供真实的编译环境。

工程内的头文件和 `.inc` 片段不要求单独编译。独立解析出错时，clangd 按索引记录的真实包含关系和稳定顺序选择最近的包含方，用原始编译命令解析整个翻译单元。当前头文件的草稿覆盖相同路径。预处理和语义分析完成后，用实际进入的头文件筛选声明、定位诊断和标记，保留命名空间、链接方式与模块可见性。若没有真实包含方、片段未被激活或无法核对内容，则保留独立解析结果。

对于内容与索引一致的片段，F12 会核对多个包含方。普通引用要求绑定一致，依赖成员只收集实际实例化的位置。重放结果在文件、包含方集合和索引版本不变时复用。首次访问的耗时随包含方数量和编译成本增加，尤其在需要构建前置模块时。

带独立编译命令的未保存源文件由 Clang 的 P1689 依赖扫描器读取当前快照。草稿覆盖只在这次扫描中有效。直接模块集合变化时，后续 AST 读取等待新的模块就绪。保存后刷新工程的模块扫描记录。发生类型错误且接收者无法确定时，不从全局索引按同名成员猜测目标。

定向脚本 [contextNavigation.js](../tests/clangd/contextNavigation.js) 覆盖补充命令、模块声明与导入、同名字段、别名、多个实例和未实例化成员。[draftContext.js](../tests/clangd/draftContext.js) 检查包含片段大纲、草稿真实错误和连续编辑导入后的第一次 F12。两个脚本均验证首次加载和复用缓存。

### llvm/

- 这是随仓库维护的修改版 LLVM 源码，不是仅补丁占位目录；
- 主要修改集中在 `llvm/clang/`、`llvm/clang-tools-extra/clangd/`；
- 上游版本、补丁顺序和摘要见 `docs/third_party/lock.json`。导航与缓存改动记录在 `docs/third_party/patches/clangd-navigation.patch`。
- 构建产物输出到 `build/`，源码树不保存编译器二进制或对象文件。

### tools/ 与 tests/

| 目录 | 用途 |
| --- | --- |
| `tools/package_clangd.py` | 打包正式 VSIX |
| `tools/versions.py`、`tools/releases.py` | 版本与发布记录 |
| `tools/probes/` | 语法/STL/工程探针与固定语料 |
| `tests/clangd/` | 前端、AST、PCH、导航、缓存、并行语义测试 |

## 常见约束

- 自动测试使用 `build/dev` 下的开发二进制与独立缓存，不依赖 GUI；
- 正式交付只打包原版 VS Code 扩展 VSIX；
- 修改 Clang/clangd 前先核对上游实现和本地补丁；
- 历史设计、审计与旧 Python 后端文档见 [docs/archive/](archive/index.md)，路径描述以当时版本为准；
- 构建/缓存目录 `build/`、`codebuild/`、`.kwon/` 已在 `.gitignore` 排除。

## 导航验证

脚本使用 dev 二进制和模拟的编辑器接口，无需启动 VS Code。以下命令按用途单独执行。

| 脚本 | 范围 |
| --- | --- |
| `node tests/clangd/auditChecks.test.js` | 缺失样本、无返回值、目标范围变化、错误镜像和索引错误 |
| `node tests/clangd/navigationLifecycle.js` | 缓存归属、重开、并发引用查询和编辑器接管 |
| `node tests/clangd/retainedNavigation.js` | 真实 clangd 读取头文件修改、未保存内容和撤销后的 F12 落点 |
| `node tests/clangd/moduleImplementation.js` | 声明、同一行的重载、模块导入和实现位置 |
| `node tests/clangd/openmpIndex.js` | MSVC 投影下的正向导入、反向和非投影冲突 |
| `node tests/clangd/openmpNavigation.js` | 启用 OpenMP 时的 F12，核对指令子句、嵌套循环、并行循环和同名变量的目标 |
| `node tests/clangd/instantiatedNavigation.js` | 核对模板在多个调用方中的实际成员、冷启动与缓存复用、修改调用方后清除旧候选、模块导入、匿名命名空间别名及编译参数宏 |
| `node tests/clangd/qualifiedNavigation.js` | 冷启动和缓存恢复时核对限定名的全部实例、命名空间别名、带调用约定的函数指针、匿名联合体字段，以及无绑定时的预期空结果 |
| `node tests/clangd/openmpIndex.js <工程根目录>` | 当前工程的三个 OpenMP 翻译单元及其模块依赖，冷建库与热恢复 |
| `node tests/clangd/nativeNavigation.js <工程根目录> --focused` | 主程序和指定实现及其模块依赖，检查实际调用点的定义、声明、实现和引用 |

`navigationAudit.js` 直接检查模块图中可唯一定位的导入，再经扩展适配层检查 `gsv_caption` 调用、Workbench、内联 layout 和多段模块名。调用命中声明和定义分别计数。查看 `build/dev/native/p3/navigation-audit/result.json` 的 `ok`、`errors` 和 `failures`。

`fullNavigationVsAst.js` 比较大纲符号上的原始 clangd 定义候选与扩展最终返回值。相同内容的文件只有已登记为镜像且正文一致时才可互换，范围起止坐标都须一致。空大纲、缺失事件、空目标、索引错误和任何未解释的候选变化都会使脚本失败。可用 `node tests/clangd/fullNavigationVsAst.js 1 <相对文件名>` 单文件检查，报告与完整运行分别保存。该比较用于发现扩展改写或丢失候选，判断 clangd 语义仍需独立的调用点与预期落点。

重开文件会重新查询位置类导航。文件变更通知会撤掉已关闭文件的旧草稿，并让依赖它的文档在下一次查询时重建。并发引用补查共享临时文档，编辑器接手后由编辑器决定其生命周期。

## dev 缓存隔离

`tests/clangd/dev.js` 为脚本设置 `KWON_DEV_ROOT`。外部工程按规范化工程路径分配 `build/dev/projects/<工程标识>/.kwon/`，指定开发目录的冷暖测试在该目录下分组，dev 内自建夹具使用自己的 `.kwon/`。客户端将同一个缓存父目录交给 `--project-cache-root`，统一管理索引、PCM、锁、资源头、PCH、大纲、语义着色和缓存清理。LSP 工作区、源码与 CMake 命令仍指向原工程。旧二进制不认识新参数时应先更新 dev 二进制。

MSVC 主机索引时，启用 OpenMP 的翻译单元可以导入未启用 OpenMP 的显式命名模块。保留提供方实际的宏与 pragma 语义。该规则仅适用 Kwon 投影的 MSVC 命令，不放宽 PCH、反向导入、设备编译及不同 OpenMP 版本间的校验。

## `.kwon/` 缓存组成与大小控制

`.kwon/` 是可删除的工程本地派生缓存，不是源码。索引/模块缓存偏大主要来自以下部分：

| 目录 | 内容 | 为什么大 | 当前策略 |
| --- | --- | --- | --- |
| `.kwon/modules/` | clangd 生成的模块 BMI/PCM（持久缓存） | 按「模块接口源 × 完整编译命令哈希」保存二进制 PCM；大型工程数百模块，单个聚合接口 PCM 可达数十到 120 MB。2026-12-19 全量 VOC 测试实测：干净构建后 311 个稳定 PCM 约 3.72 GB；被杀死的 clangd 还会留下 copy-on-read 版本化副本 `M-<timestamp>.pcm`，一度累积 534 个、约 5.93 GB | 稳定 PCM 按命令哈希复用；Windows 上启动清理会立即删除可删除的孤儿 copy-on-read 版本化副本与旧 `.tmp-*`（被其他 clangd 映射的文件因占用删除失败会保留），不再等 3 天 GC；测试后实测缓存从 **9.69 GB 降到 3.79 GB**（modules 3.72 GB、index 47.6 MB、client 0.46 MB、PCH 3 MB），不动稳定 `M.pcm`；ABI/资源路径变化通过 `23-p1467` 标签隔离旧缓存 |
| `.kwon/index/` | clangd 后台索引分片 `.idx`（符号/引用） | 每个 TU 一个二进制分片，符号和引用随工程规模增长；不同工程/索引变体分别存放 | 保留用于暖启动/后台索引复用；源文件删除后遗留的旧分片不会在 3 天内自动回收，可按需删除整个 `.kwon/index` 或 `.kwon` 重新构建 |
| `.kwon/client-outline/`、`.kwon/client-tokens/` | 扩展保存的干净文件 Outline / 语义 token 结果 | 旧版按文件版本、工程指纹和文本哈希无限追加，工程重建/版本切换后旧指纹文件永不命中且不删除 | 启动时按 LRU 清理：每类最多保留 **64 MiB**，超过 **14 天**未使用的直接删除；活跃文件结果继续跨重启复用 |
| `.kwon/pch/` | 当前 clangd 子进程的临时磁盘 PCH | 正常退出时删除；崩溃/强杀可能留下 `kwon-pch-*` 目录 | 启动时清理修改时间超过 7 天的遗留 PCH 临时目录 |
| `.kwon/toolchain/clang/23-p1467/` | 编译命令中的稳定 resource-dir | 旧实现每个工程复制约 7.56 MB Clang 资源头，并在每次启动递归哈希全部头文件 | 新工程使用目录 junction 指向扩展随包资源头，不复制、不哈希；旧副本目录保留兼容校验 |

缓存维护由 [extension/clangd.js](../extension/clangd.js) 在 clangd 子进程启动后通过 `setImmediate` 延迟执行，不阻塞 clangd 启动或首请求；清理失败（例如文件仍被其他会话使用）会保留文件并继续。结果缓存的磁盘读取/写入改为异步 I/O，Token/Outline 大结果不再同步阻塞前台响应；写入仍使用临时文件 + 原子改名。`cacheFootprintSelf.js` 可在不启动 clangd 的情况下验证 junction、容量上限和过期/孤儿清理。
