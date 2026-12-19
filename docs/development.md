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
- 工程信息来自 CMake/compile_commands/模块图，缓存只写入工程自己的 `.kwon/`；
- 导航回退规则位于 `nativeNavigation.js`：优先 clangd 真实定义，模块图负责 import 目标与同模块实现回退，类/内联定义不被文本匹配覆盖。

### llvm/

- 这是随仓库维护的修改版 LLVM 源码，不是仅补丁占位目录；
- 主要修改集中在 `llvm/clang/`、`llvm/clang-tools-extra/clangd/`；
- 上游版本和本地差异记录在 `docs/third_party/lock.json` 与 `docs/third_party/patches/clangd-p3.patch`；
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

## 统一跳转正确性审计

`tests/clangd/navigationAudit.js` 直接驱动真实扩展 provider（不是只查裸 clangd）：

- 全部工程 import 指令 → 模块图目标接口的 `module` 声明位置；
- 全部 `gsv_caption` 使用点（430 处）按限定名/导入家族映射到精确允许集合：具体 `.cpp` 定义或该符号的原生声明落点，禁止落到其他同名命名空间函数；
- 历史冲突回归：`Workbench` 类与模板实参、`annotation_ui::layout` 内联定义、`import voc.audio.wav` 各段；
- 失败时脚本非零退出并写 `build/dev/native/p3/navigation-audit/result.json`，每次导航/模块图修改后必须保持 2822/2822。

AST 权威：生产 `definition` / `implementation` 路径不再调用文本实现回退，不再用同名函数、后缀或跨目标扫描改写 clangd AST 结果；只保留模块图权威路由、源码镜像 `sourceLocations`、显式 `using` 再导出折叠，以及 `implementation` 的当前自身命中过滤。这样缺少 SymbolID/依赖证明时保留 AST 原生声明或空实现，而不是猜测 `.cpp`。保留文档按“关闭 + 全新 didOpen”处理；空/仅声明实现结果不再进入重开缓存；引用补查的临时文档查询后关闭。

全量严格 AST 对照：`node tests/clangd/fullNavigationVsAst.js 4` 在等待 clangd `Project index: restored` 与 `Background index idle` 后，用真实扩展 provider 遍历全部 721 个本地编译单元（429 `.cpp`、291 `.ixx`、1 生成 `.cc`）的每个 Outline 符号并比较 `definition` 的最终目标集合与 clangd AST 原始目标集合（SDK 镜像按文件内容哈希归一）。最终结果：**721 个 TU、20,344 个符号、20,344 个完全一致（exactMatches）、0 个目标集合差异、0 个失败**，耗时 937,326 ms；生产路径既无 `interface→cpp` 文本替换也无凭空新增目标。此前未等待索引就绪的同一严格测试曾暴露 352 处文本回退改写，已通过改为 AST 权威消除。结果写入 `build/dev/native/p3/full-navigation-vs-ast/result.json`。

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
