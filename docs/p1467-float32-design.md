# P1467R9 真内建浮点类型设计记录（_Float32/_Float64/_Float128）

更新于 2026-12-18。状态：0.10.80 已实现 `_Float32/_Float64` 独立 BuiltinType 与 `_Float128` 标准拼写及字面量/宏/别名/PCH/mangling/Codegen 基础；`_Complex __bf16` 已在0.10.79进入；ABI/varargs运行库、complex32/64/128、完整库层仍待完成。第3/4节为后续 ABI/库与完整验证清单。

## 1. 已实现并验证的子集

- 类型：`_Float16`、`__bf16`（Clang 23.1.7 原有）。
- 字面量后缀：`f16/F16`、`bf16/BF16`（0.10.62）。
- 转换/算术：P1467 隐式 narrowing/unordered 拒绝、widening、常规算术、显式 static_cast（0.10.63/0.10.65）。
- 预定义宏：`__STDCPP_FLOAT16_T__`、`__STDCPP_BFLOAT16_T__`（0.10.64）。
- `<stdfloat>`：部分别名 `std::float16_t`、`std::bfloat16_t`（0.10.66）。
- 测试：`tests/clangd/p1467Semantics.js` 32 项、`p1467.js` 4 项、`p1467Stdfloat.js` 3 项、`p1467Codegen.js` 1 项。
- 缺口：`_Float32/_Float64/_Float128` 关键字/类型、`f32/f64/f128` 后缀、对应宏、完整 rank/subrank/overload、ABI/mangling/varargs、`_Complex __bf16`、标准库重载。
- MSVC STL 14.52 `<complex>` 对 `std::complex<_Float16>` 报 `STL4037 ... for any type other than float, double, or long double is unspecified`（仅 deprecated warning，退出码0）；不能算 P1467 complex 库支持。另实测 MSVC STL `<limits>` 对 `_Float16/__bf16` 的 `is_specialized=false、is_iec559=false、digits=0`（generic 默认），未提供扩展浮点精度/IEC559 库报告；`<atomic>` 仅语法探针。`<format>` 对 `std::format("{}", _Float16)` 报 `formatter<_Float16,char>` 构造被 delete/无 `parse`，无扩展浮点格式化器。`<cmath>` 的 `std::sqrt(_Float16/__bf16)` 报重载歧义（只有 double/float/long double 候选），无扩展浮点数学重载。`<charconv>` 的 `std::to_chars(..._Float16)` 报重载歧义，无扩展浮点转换重载。`<ostream>` 的 `operator<<(ostream&,_Float16)` 报重载歧义；`to_string` 未越过前置错误，未验证通过。
- `_Complex __bf16` 拒绝点：`clang/lib/Sema/DeclSpec.cpp` 约1371–1375行 complex 合法类型列表无 `TST_BFloat16`；试验单行加入后增量 `clang` 目标遭遇 `C1853`（clangAST 的 `cmake_pch.cxx.pch` 来自其他编译器版本/不兼容），未删改 PCH，源码已恢复，clang 哈希仍 `05568f34…`。后续需隔离干净构建验证；不能宣称 complex bf16 已支持。Clang 前端 `_Complex _Float16` 语法/lowering 冒烟可用，二者分属前端扩展与外部库特化缺口。

## 2. 上游参考与约束

- ISO P1467R9：扩展类型可由实现条件支持，标准名 `std::floatN_t` 不得简化为标准 float/double 的别名；转换排名是偏序，无序类型操作 ill-formed。
- GCC 编译器 part：增加 `_Float{16,32,64,128}` 关键字/内建类型、后缀与 extended conversion rules；`__float128`/`_Float128` ABI 区分，GCC 暂不实现 `_Float32x` 等。
- LLVM 上游 PR #78503（open，未合入锁定基线）核心只处理现有 Float16/BFloat16；_Float32/_Float64/_Float128 留作 future work。
- 因此不能通过 typedef 到 float/double 或仅识别后缀冒充实现。

## 3. 真实类型的必要接入面（实验确认）

已在本地做过编译实验（源码最终已恢复基线，不随本版交付）：

1. `clang/include/clang/AST/BuiltinTypes.def`：新增 `FLOATING_TYPE(Float32, Float32Ty)`、`FLOATING_TYPE(Float64, Float64Ty)`（实验名）；
2. `clang/include/clang/AST/ASTContext.h`：增加 `CanQualType Float32Ty/Float64Ty`；`ASTContext.cpp`：`InitBuiltinType`、`getFloatTypeSemantics`（Float32→Target float format，Float64→Target double format）、`getTypeInfo` 宽/对齐、`getFloatingRank`（顺序应为 Float16/BFloat16 无序 < Float32 < float < Float64 < double < long double；标准 rank 语义仍需完整表）；
3. `TokenKinds.def`、`Specifiers.h`/`DeclSpec.h`、`ParseDecl/ParseExpr/ParseExprCXX/ParseTentative`、`Sema/SemaType.cpp`：关键字与 `TST_float32/float64`；
4. `Lex/LiteralSupport.{h,cpp}`：`isFloat32/isFloat64`，`f32/F32/f64/F64` 后缀（仅在 C++23 打开）；
5. `Sema/SemaExpr.cpp`：字面量选 `Context.Float32Ty/Float64Ty`；转换谓词按排名判断（不能用简单的 standard->ext 均 narrowing，因为 float→_Float64 应 widening）；
6. `AST/StmtPrinter.cpp`：字面量后缀打印 `F32/F64`；`CodeGen/CodeGenTypes.cpp`：映射到 LLVM float/double 类型；`AST/ItaniumMangle.cpp`：`DF32_/DF64_`（Itanium ABI）；`MicrosoftMangle.cpp` 人工 tag；ABI/调用约定仍需完整验证；
7. PCH：`Serialization/ASTBitCodes.h` 新增 `PREDEF_TYPE_FLOAT32_ID=75/FLOAT64_ID=76`，`NUM_PREDEF_TYPE_IDS` 需从529增至至少531；`ASTCommon.cpp`/`ASTReader.cpp` 双向映射；
8. init preprocessor 增加 `__STDCPP_FLOAT32_T__/__STDCPP_FLOAT64_T__`；`<stdfloat>` 已有条件分支可定义 `std::float32_t`/`float64_t`（但 MSVC STL trait/math 重载仍缺）。

## 4. 实验中断原因与后续建议

- 曾完成上述改动的大部分并成功通过编译阶段（仅余 `NUM_PREDEF_TYPE_IDS` static_assert 等少量错误），但运行初始 `_Float32 x=1.0f;` 时因未补全 rank/type-info 等 switch 发生崩溃；之后恢复基线。
- 后续又被 clangd 延迟修复打断；低峰全量重建触发约697–1413个目标，单次构建需约20分钟，构建树 PCH/对象状态复杂（曾因删除 LLVM PCH 引发重建及 LNK2011，通过仅清理中断实验遗留的17个对象解决）。
- 可选择方案：
  - A. 在独立干净 worktree/构建目录实现 P1467 true types（避免污染主构建树），先打通 syntax/AST，再逐个补齐 codegen/mangle/serialization；保留完整回归（357 前端+官方 STL 等）；
  - B. 与上游合作/跟踪 PR #78503 的后续 Float32/64/128 支持，待可合入提交后同步；
  - C. 继续只维护已有 Float16/BF16 子集，不宣称完整 P1467。
- 需要验证的用例：`_Float32/_Float64` distinct from float/double（overload、type traits、mangling）、f32/F64 后缀正反例、宏成对定义、float→_Float64 widening、double→_Float32 narrowing、PCH 回读、complex/varargs、ABI 对齐与调用。

## 5. 当前状态

正式交付 **0.10.75** 不含任何实验性 _Float32/_Float64/_Float128 类型；仅保留以上设计记录与已通过测试的 Float16/BF16 子集。外部库缺口可用 `node tests/clangd/p1467LibraryGaps.js` 复现（8项PASS，库行为变化会提示重审矩阵）。

实验补丁仅保存在 `build/dev/native/p3/handoff-crash-audit/float32-*.patch`，不在 third_party 补丁/lock 中。