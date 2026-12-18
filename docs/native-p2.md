# P2 原生服务构建与定向回放

[P3 和当前构建](native-p3.md) · [协议](../src/server/protocol.md) · [上游来源](../third_party/README.md)

> 本页是 P2 历史记录。旧 CMake 目标和五个 C++ 源文件已对照 [P2 源码归档](../build/versions/sources/17b1f4d02cacc3774a7375f875cdcc7a2006b6e479be5f5cf70625abdb23f7c8.zip)逐字节核验后移出当前源码。重建 P2 时须使用归档中的源码和原版上游提交，在单独目录操作。旧二进制和回放器保留。

## 2026-12-16 交付状态

本机已生成 [kwon-server.exe](../build/native/kwon-x64/kwon-server.exe) 和同目录的 `zstd.dll`。这是用于进程回放的内部组件。没有打包或安装新扩展，VS Code 0.9.4 扩展仍调用 Python。LLVM/Clang 固定在 `llvmorg-23.1.7` 的 `6532c21545b74e8dbc62183785d397da73e2442e`，没有上游补丁。按依赖图构建了 Clang 前端和索引库，未构建独立 `clang.exe`、clangd 或测试套件。

P2 的 `src/server/main.cpp` 在读入文档变更时作废旧结果。工作线程以 `src/workspace/snapshot.cpp` 的不可变快照为输入，由 `src/compiler/navigation.cpp` 构造包含编辑器内容的虚拟文件系统，解析单个翻译单元。该阶段只使用固定的 Windows x64 C++23 模式、相对包含和工程根目录。

## 本机构建

在根目录的 **MSVC x64 Native Tools PowerShell** 中运行，使用 CMake 4.5.1、Ninja 1.13.2、MSVC 19.52.37029 和 Windows SDK 10.0.26100.0。首先确认 [版本锁](../third_party/lock.json)与本地检出一致。首次构建前 C 盘约 192 GiB 可用，完成后 LLVM 构建树约 1.68 GiB。以下选项对应这台中文 MSVC 机器。CMake 自动探测的 `/showIncludes` 前缀曾乱码，使用构建目录中的本机设置纠正，避免在上游 CMake 中硬编码。

```powershell
$base = $PWD.Path.Replace('\','/')
$llvm = 'build/native/llvm-23.1.7-x64'
$kwon = 'build/native/kwon-x64'
$python = 'C:/No_Install_Apps/python/.pixi/envs/default/python.exe'
$prefixFile = "$base/build/native/msvc-zh.cmake"
New-Item -ItemType Directory -Force build/native | Out-Null
Set-Content -LiteralPath $prefixFile -Encoding utf8NoBOM -Value 'set(CMAKE_CL_SHOWINCLUDES_PREFIX "注意: 包含文件:")'
cmake -S third_party/llvm-project/llvm -B $llvm -G Ninja -DCMAKE_BUILD_TYPE=Release `
    "-DCMAKE_PROJECT_INCLUDE=$prefixFile" "-DPython3_EXECUTABLE=$python" `
    -DLLVM_ENABLE_PROJECTS=clang -DLLVM_TARGETS_TO_BUILD=X86 -DLLVM_INCLUDE_RUNTIMES=OFF `
    -DLLVM_INCLUDE_TESTS=OFF -DLLVM_INCLUDE_BENCHMARKS=OFF -DLLVM_INCLUDE_EXAMPLES=OFF `
    -DLLVM_INCLUDE_DOCS=OFF -DLLVM_ENABLE_BINDINGS=OFF -DLLVM_INCLUDE_UTILS=OFF `
    -DLLVM_BUILD_TOOLS=OFF -DCLANG_ENABLE_STATIC_ANALYZER=OFF `
    -DLLVM_PARALLEL_COMPILE_JOBS=12 -DLLVM_PARALLEL_LINK_JOBS=1
cmake --build $llvm --target clangIndex --parallel 12
cmake -S . -B $kwon -G Ninja -DCMAKE_BUILD_TYPE=Release `
    "-DClang_DIR=$base/$llvm/lib/cmake/clang" "-DCMAKE_PROJECT_INCLUDE=$prefixFile"
cmake --build $kwon --target kwon-server --parallel 3
```

已有构建树时保留缓存，按变更重配并增量构建对应目标。LLVM 尚未完成前不要链接服务。初始依赖图 1,905 步。补齐稀疏检出中缺失的 `llvm/projects`、libc 数学头及依赖后，在原目录继续完成余下 1,870 步。首批对象在修正中文前缀之前生成，部分头文件依赖记录不全。当前上游版本固定，今后修改这些 LLVM Support 头或预编译头前须复核对应 Ninja 依赖。后续生成的 `APFloat.cpp.obj` 已记录 974 项依赖。编译中有上游源文件的 MSVC C4819 代码页警告及头文件实例化警告。未安装额外系统工具。

MSVC 19.52 在 C++23 模式下提前实例化 Clang 头中的 `unique_ptr<DiagnosticConsumer>`，因此 Kwon 服务自身用 C++20，提交给 Clang 的源码用 `-std=c++23`。回放单独用 `static_assert(__cplusplus >= 202302L)` 确认输入语言模式。日志见 [Clang 构建](../build/native/build-index.log)和 [Kwon 构建](../build/native/build-kwon.log)。

## 回放与原始记录

```powershell
$python = 'C:/No_Install_Apps/python/.pixi/envs/default/python.exe'
& $python -E -s -B -X utf8 tools/replay/protocol.py navigation
& $python -E -s -B -X utf8 tools/replay/protocol.py lifecycle
```

[回放器](../tools/replay/protocol.py)对两个独立进程发送相同字节的导航请求，双方均无跨服务回退。[输入和独立预期](../tests/protocol/cases.py)按扩展格式构造。也可给 `navigation` 追加 `--trace 文件路径` 回放逐行原始请求，外部输入无预设答案。记录含文档全文，只使用可保存在本机的输入。原生预期失败时进程返回非零，Python 差异另记。控制消息仅发给原生服务。

| 最终批次 | 结果 |
| --- | --- |
| [双进程导航](../build/native/replay/20261216-064709-621751-navigation/summary.json) | 原生 17/17、Python 16/17 符合独立预期，含两个过期错误和一个避免自跳的空结果。覆盖同一文件及头文件、调用点、声明和实现、未保存修改、撤销、重开、磁盘恢复、不同文件同一光标、中文、emoji、BOM 和 CRLF |
| [原生协议](../build/native/replay/20261216-064708-311453-lifecycle/summary.json) | 28/28 符合预期。覆盖批量变更、错误恢复、取消、快速连续编辑、切换目标、工程根隔离、路径别名、强制终止后重连和正常关闭。强制终止仅针对回放器自己的进程 |

唯一差异为导航请求 16。调用 `compute(7)` 的 F12 在 [原生记录](../build/native/replay/20261216-064709-621751-navigation/native.jsonl)中指向 `api.hpp` 第 1 行声明，在 [Python 记录](../build/native/replay/20261216-064709-621751-navigation/python.jsonl)中指向 `caller.cpp` 第 2 行函数体。两者在请求 17 查实现时都指向函数体。预期遵循[现有扩展的跳转约定](../mkvoc_type_probe/vscode/README.md#L140)。旧版结果保留。

每批包含 `inputs.json`、`versions.json`、各进程的 JSONL 和 stderr。计时从写入到读到对应响应，峰值工作集只计该进程，不含其 Node 子进程。两批 [源码归档](../build/versions/sources/17b1f4d02cacc3774a7375f875cdcc7a2006b6e479be5f5cf70625abdb23f7c8.zip)相同，SHA-256 为 `17b1f4d02cacc3774a7375f875cdcc7a2006b6e479be5f5cf70625abdb23f7c8`，原生程序摘要为 `8690185ff7a5d3bd466b9e77cf007ad3deb693a96cb7dc290181a3b71b0f6050`。没有运行 STL、OpenCV 全量测试或 VS Code 宿主测试。上述小样例不计入生产版验收。

下一阶段先只读核对 `git -C third_party/llvm-project status --short --branch`、HEAD 和版本锁。若上游版本或本地改动与记录不符，先确定差异归属。按 [P3](clang-plan.md) 补齐同一版本的 clangd 并迁移导航逻辑。旧扩展继续使用 Python，当前无须回滚安装。
