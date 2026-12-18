# LLVM / Clang 源码

[版本锁](lock.json)记录官方仓库、标签对象、提交、稀疏路径、许可证和 [P3 补丁](patches/clangd-p3.patch)的 SHA-256。`llvm-project/` 是独立浅克隆，父项目忽略整个目录。当前检出已应用补丁，包含新增的 `clang-tools-extra/clangd/ProjectTargets.h` 和 `clang/include/clang/Lex/MSVCModuleProjection.h`。不要重复应用。实际构建见 [P3 记录](../docs/native-p3.md)。

## 从项目根目录恢复

以下只适用于缺少该目录的情况。已有检出时先核对 HEAD 和工作区，不重新克隆或覆盖本地更改。根据项目网络约定先检查 TUN 与目标路由。Git 沿用本机已有路由及代理。

```powershell
$spec = (Get-Content -Raw -LiteralPath third_party/lock.json | ConvertFrom-Json).'llvm-project'
$dir = 'third_party/llvm-project'
if (Test-Path -LiteralPath $dir) { throw '目标已存在，请核对现有源码' }
git -c core.longpaths=true clone --depth=1 --single-branch --branch $spec.tag --filter=blob:none --no-checkout $spec.repository $dir
if ($LASTEXITCODE) { throw '获取上游失败' }
if ((git -C $dir rev-parse HEAD) -ne $spec.commit -or (git -C $dir rev-parse $spec.tag) -ne $spec.tag_object) { throw '上游版本不符' }
$paths = $spec.paths
git -C $dir -c core.longpaths=true sparse-checkout set --cone @paths
if ($LASTEXITCODE) { throw '稀疏路径设置失败' }
git -C $dir -c core.longpaths=true checkout --detach $spec.commit
if ($LASTEXITCODE) { throw '源码检出失败' }
git -C $dir rev-parse HEAD
git -C $dir sparse-checkout list
foreach ($entry in $spec.patches) {
    $file = (Resolve-Path (Join-Path third_party $entry.path)).Path
    if ((Get-FileHash $file).Hash -ne $entry.sha256) { throw '补丁摘要不符' }
    git -C $dir apply --check $file
    if ($LASTEXITCODE) { throw '补丁不适用于当前检出' }
    git -C $dir apply $file
    if ($LASTEXITCODE) { throw '补丁应用失败' }
}
```

已应用的工作树可由 `git -C third_party/llvm-project apply --reverse --check (Resolve-Path third_party/patches/clangd-p3.patch).Path` 只读检查。导出新补丁时把新增文件一并包含，普通 `git diff` 不含未跟踪文件。

## 阅读顺序

从 [CompilerInstance](llvm-project/clang/lib/Frontend/CompilerInstance.cpp) 和 [Tooling](llvm-project/clang/lib/Tooling/Tooling.cpp) 了解编译入口。沿 [Preprocessor](llvm-project/clang/lib/Lex/Preprocessor.cpp)、[Parser](llvm-project/clang/lib/Parse/Parser.cpp)、[Sema](llvm-project/clang/lib/Sema/Sema.cpp) 到 [ASTContext](llvm-project/clang/lib/AST/ASTContext.cpp)。模块反序列化入口在 [ASTReader](llvm-project/clang/lib/Serialization/ASTReader.cpp)。微软 IFC 另有[读取器](../mkui_type_probe/ifc_reader.py)，不要把 IFC 当作 Clang PCM 输入。

[P2 构建](../docs/native-p2.md)在同一提交上增加了 `llvm/projects` 以及 LLVM Support 所需的 libc 公共头。已有 P1 检出时，确认工作树干净、HEAD 与版本锁一致、网络路径符合项目约定后，按需执行 `git -C third_party/llvm-project -c core.longpaths=true sparse-checkout add llvm/projects libc/hdr libc/include libc/shared libc/src/__support libc/src/string/memory_utils`。只构建 `clangIndex` 及其依赖，不安装系统 LLVM，也不替换原有 libclang。
