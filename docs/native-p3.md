# P3 · Clang 和 clangd 工程索引

2026-12-18　[0.10.88 正式版](../build/mkvoc_type_probe/vscode/kwon-cpp-ifc-0.10.88.vsix) · [STL 导航迭代报告](stl-navigation-iteration-20261217.md) · [编辑响应与内存优化提案](clangd-editor-performance.md) · [实施方案和完整验收目标](clang-plan.md) · [P2 历史回放](native-p2.md) · [上游恢复](../third_party/README.md)

## 2026-12-19 `annotation_ui::layout()` 内联定义跳动修复（0.10.88）

**现象**：`app/gui/windows/annotation_window.cpp:37 auto layout() { return annotation_ui::layout(); }` 第二个 `layout` 本应到 `annotation_layout.ixx:222 auto layout() {`；插件 fallback 将接口内联定义误替换为 `annotation_window.cpp:37` 自身。根因：clangd 正确返回 annotation_layout.ixx:222，但 `onlyInterfaces` 触发 `findModuleDefinitions`，`definitionsIn` 在同 target 84 个 cpp 中按名字 `\blayout\s*\(` 扫到 `AnnotationWindow::layout` 自身并覆盖。修复：新增 `interfaceHitHasBody(hits)`，检查命中接口从符号位置到首个 `{`/`;`，若已有函数体（内联定义）则不做 .cpp 实现 fallback；`findModuleDefinitions` 同时受 `typeInterfaceHit || interfaceHitHasBody` 保护。真实图探针 annotation_layout.ixx:222 命中 fallback=[]；moduleImplementation.js 新增 inline_fn 及真实 layout 保护断言PASS；importNavigation.js/editor.js PASS。正式0.10.88：VSIX SHA-256 `88420d606782a226e464e33f64dc9088919332ca0dd6ec0c1da57fbf3663c576`；nativeNavigation.js `c49ad1f782b1b7467c9da35681f5ea516a6405d60957d868051d73808c004604`；clangd未变。

## 2026-12-19 `import voc.audio.wav;` 模块名跳转修复（0.10.87）

**现象**：`wav_io.cpp:3 import voc.audio.wav;` 点击模块名段跳错。探针显示 clangd 对 import 指令里的标识符返回**非空但错误**的普通符号定义：`voc`→`codec_api.ixx:8` 的 namespace `voc`，`audio`→`wav.ixx:4` 的 namespace `audio`，`wav`→`wav_io.cpp:10` 的局部变量 `wav`。旧插件仅在 clangd 结果为空时才走 `moduleDefinition`，因此错误结果从未被覆盖。修复：提取 `moduleDefinition(project,doc,pos)`，从项目 import 图解析完整模块名；provider 在 definition/declaration/implementation 对 import/module 指令**优先**用模块图结果，不调用/不理会 clangd 的标识符启发式。真实工程探针：col8/12/16/18 全部返回 `wav.ixx` 第1行 cols14–27（`export module voc.audio.wav;`）。新增独立测试脚本 `tests/clangd/importNavigation.js`：覆盖两个模块 `voc.audio.wav`/`voc.audio.codec` 每个点分段的跳转、关键字/空白/未知模块/普通代码不误触、重复目标不猜测、`module` 声明行无图边时不误触；IMPORT_EXIT=0；import回归已从 `moduleImplementation.js` 拆出，MI_EXIT=0；editor.js EXIT=0。正式0.10.87：VSIX SHA-256 `3b9e06340bc73cba4dc98019db14d4aaf084bff195b7e670465ba2fa20ab5978`；nativeNavigation.js `81da340afb8f70e7d1df71ba9ea223ad5cb34a493dca89edd8fbea35e54fccd6`；clangd `d0322496…`未变。

## 2026-12-19 Workbench 类定义被析构函数劫持修复；语义验证补强（0.10.86）

**现象/根因**：`app/gui/windows/main_window.cpp:24 void Workbench::attach(...)` 点击 `Workbench` 本应到 `app/gui/windows/main_window.ixx:16 class Workbench`；clangd `textDocument/definition` 实测正确返回该位置（两处 Workbench 及逐列探测均正确；hover 第二处显示 clangd 缩写 `class Workbench {}` 且注明 provided by main_window.ixx）。错误在插件 `nativeNavigation.js` 的模块实现文本 fallback：definition 命中 `.ixx` 即尝试替换，`definitionsIn` 用 `\bWorkbench\s*\(` 扫实现文件，把 `Workbench::~Workbench() {` 的析构函数当类定义，覆盖为 main_window.cpp:20。修复：`typeInterfaceHit` 检测命中的接口行是 class/struct/union/enum/concept/using/typedef/namespace 时不做实现替换；`definitionsIn` 排除前缀 `~` 的析构函数；`findModuleDefinitions/findImplementation` 传入 clangd hits。`moduleImplementation.js` 新增 Workbench 析构/类定义保留及函数 fallback 仍工作断言，EXIT0；editor.js EXIT0；`clangd.js` 新增 publishDiagnostics 通知存储。**96 TU 强语义复测**（`parallelConsumers.js`：documentSymbol+hover+definition+诊断）：96/96 outline响应、95且非空；hover 95/95成功、definition 95/95命中；`semanticOk=91/96`（零error诊断），5个失败为真实 module ownership 诊断：`longcat_service_checks.cpp`1、`gpu_adapter.cpp`2、`realtime_capture.cpp`7、`longcat_tvlib_backend.cpp`2、`funasr/transcription.cpp`3，均为 .cpp 实体被当作 global module 而接口声明在命名模块中（如 `Declaration of 'adapter_name' in the global module follows declaration in module voc.foundation.gpu_adapter`），需后续判断 MSVC/Clang module 实现单元语义或工程编译模式，不冒充全部语义通过。正式0.10.86：VSIX SHA-256 `2620c23962269faefb7fdc07c55ca6b7820c7f5d24f1e9cae344e4c6889d0b0b`；nativeNavigation.js `03977d2a…`、clangd.js `212cf6a6…`；clangd/clang二进制及patch `20558724…`未变。

## 2026-12-19 C++23 AST/静态解析审计与编译器 ABI 模块缓存失效（0.10.85）

AST专项：新增 `p1467AstDump.js`19项结构断言PASS（FunctionDecl/ParmVarDecl/FloatingLiteral/BinaryOperator/ImplicitCastExpr/CStyleCastExpr for Float32/64/128、mixed float、complex bf16）；复跑 cpp23-frontend357 + PCH68 EXIT0。项目静态解析初版 `staticParseAudit.js`：不带PCM时前8个TU均因模块缺失失败（module-environment，不是前端错误）；复用旧0.10.78 `.kwon/modules` PCM后出现 `malformed or corrupted precompiled file: FILE type is NULL` /访问冲突，定位为旧PCM用旧BuiltinType/预定义ID，与新clang0.10.79+ ABI不兼容。关键修复：`clangd.js stableResourceDir` 的工程稳定路径从 `.kwon/toolchain/clang/23` 改为 `.kwon/toolchain/clang/23-p1467`，改变compile-command hash，使旧不兼容PCM不被复用；editor.js断言更新并PASS。0.10.85仅JS/缓存标签变更，clang/clangd二进制未变，安装后verification confirmed。真实项目 `mkvoc.js` 在默认参数下因 `Mk::mkui 未匹配到唯一且接口一致的原工程目标` 前置环境配置失败，非AST回归；下一步需带工程 sourceRoots/settings 或通过新clangd重建 `.kwon/modules` 新tag缓存后，再执行 staticParseAudit 全量TU分类。**并行实时解析验收（0.10.85，禁用磁盘结果缓存）**：新增 `tests/clangd/parallelConsumers.js`，从工程源码均匀抽样、单 clangd 会话4并发实时查询Outline（`client.diskCache=null`）。48 TU：48/48通过，wall151.5s，p50 1.842s/P90 25.484s/max62.427s。扩大到96 TU：`documentSymbol LSP响应成功=96/96`（脚本字段parseOk仅表示query返回了Array；未采集publishDiagnostics，故只证明实时Outline/AST服务返回，不等同于无诊断或完整语义正确性），`nonEmpty=95`，唯一空Outline是纯 `export import` 聚合接口 `backend/models/torch/rvc/training/model_api.ixx`（无自身声明；clangd日志 ASTWorker完成documentSymbol 5008ms、无error，empty属合法）；failed=0；wall196.2s（jobs4），成功非空样本p50 1.142s/P90 20.769s/max75.735s；最慢 tests/backend/longcat_service_checks.cpp 75.7s、training_checks.cpp 72.2s，多为大型测试TU首次加载/模块前置；全部AOT/训练/工作流/应用模块接口与消费者抽样通过。结果 `parallel-consumers.json`。**后续实测（live parse，禁用 outline disk cache）**：新增 `tests/clangd/internalConsumers.js` 单 clangd 会话顺序打开真实工程内部模块消费者并查询 Outline（`client.diskCache=null` 强制实时 AST，不拿旧结果缓存冒充解析）。10个TU全部 PASS：foundation 6个 `gpu_adapter.cpp`1804ms/`fsutil.cpp`1243ms/`file_identity.cpp`1540ms/`text.cpp`1217ms/`similarity.cpp`334ms/`text_blocks.cpp`341ms（各1符号）；应用4个 `components_api.ixx`2256ms(2符号)/`main_window.cpp`27022ms(1符号)/`navigation.cpp`7232ms(1符号)/`main.cpp`1551ms(2符号）。证明新缓存标签下 clangd 可实时完成内部模块消费者语义解析/AST；`main_window` 27s为首轮冷重载耗时尖峰。**后续实测**：新增 `warmFoundation.js` 用 dev clangd + loadProject 打开内部模块；在 resource-dir `23-p1467` 下成功重建新 `std.pcm`（`std.ixx-.../B8F3D5793887ADA5/std-20261219-024444-820022.pcm`）及多个 `voc.*` PCM，`gpu_adapter.ixx` outline 3.95s返回；`gpu_adapter.cpp`（`import std; import voc.foundation.gpu_adapter;`）通过 clangd query outline 返回1个符号、耗时1.12s。独立 `staticParseAudit.js` 复用新PCM映射后前8TU：4 ok、2待建模块、2条gpu_adapter.cpp/file_identity.cpp在裸clang CLI加载全部161个 `-fmodule-file` rsp 时出现0xC0000005（解析namespace voc处），但同文件由 clangd 项目模块加载器正确解析；定位为裸CLI审计环境/flags与定制clangd模块builder差异，不是前端AST回归。收敛方案调整：项目级静态解析验收以 clangd 项目模块加载/索引会话为主要oracle，裸clang CLI只用于自包含/已正确配置单模块flags的TU，不把全量rsp裸clang崩当失败。正式0.10.85：VSIX SHA-256 `233f58b13fe24436c1cfc21bafc41b149fa3e21659d0288ecd12a0e77e35b1da`；包内clangd.js `188d85decfcb267da740f9ecc87a1ccbb8cfb8006b321219633f9b9e22c32c92`；clangd `d0322496…`未变。

## 2026-12-19 用户决定不交付 MSVC STL 兼容层：0.10.84 保留核心 Clang 实现、撤回 overlay

确认 P1467R9 扩展浮点属于 C++23 可选特性：MSVC 可以选择不提供且仍合规；本机 MSVC cl.exe 实测也不认 `_Float32`。用户明确决定“不要了，代码留着”：撤回所有 MSVC STL 兼容 overlay 交付，保留 Clang `_Float16/__bf16/_Float32/_Float64/_Float128`、complex 等核心源码/二进制。已移除活动路径中的 `clang/lib/Headers/xtr1common`、`limits` 及 build/安装副本（实验副本归档在 build/dev/native/p3/handoff-crash-audit/archive-msvc-stl-compat，不进入包）；未采用 `type_traits` overlay。`p1467LibraryGaps.js` 恢复8项（traits-false、limits-default 回到外部缺口），`p1467Semantics.js` 移除依赖overlay的traits/limits正例并恢复通过。正式0.10.84：VSIX SHA-256 `198408e1a3f91d046a7729da4ad05818ffa38f17db2e22865d4d267eced75589`；包内 clangd `d0322496…`、clang `3723c725…`、clangd.js `e22aaa9c…` 均未变；patch/lock `20558724aa869da473d919a3fcb857b9e277864ede8562180c9edb22378d6f07`。安装后验证 native/lib/clang/23/include 下 xtr1common/limits/type_traits 均不存在，源码资源头无 overlay。**当前交付 = 0.10.84 核心实现（无STL兼容层）；P1467 可选库层缺口保留矩阵；后续不推进 MSVC STL 分叉。**

## 2026-12-19 受控 MSVC STL `xtr1common` 分叉：扩展浮点 traits 兼容（0.10.83）

在资源头加入受控 `xtr1common` 分叉（源 `clang/lib/Headers/xtr1common`，SHA-256 `f8c791e9bcb65399be1f6e798c8a2d50c6b43801be73d54bb19b9cc1981e10c7`）：保留 MSVC 原 `_Is_any_of_v<remove_cv_t<_Ty>, float, double, long double>` 逻辑，仅按 `__STDCPP_FLOAT16_T__/BFLOAT16_T__/FLOAT32_T__/FLOAT64_T__/FLOAT128_T__` 条件追加 `_Float16/__bf16/_Float32/_Float64/_Float128`；`is_arithmetic_v` 自动联动。副本首行加 `#line 1 "...MSVC/14.52.37025/include/xtr1common"`，插入段结束后加 `#line 206 "原路径"`，让后续符号源码位置映射回原版 MSVC 文件（编译器读受控副本，导航/诊断按原路径）。未 fork `type_traits`（此前宏改名导致20项STL失败已回退）。真实回归：官方STL [Wg8a3x](../build/dev/native/p3/dev-stl-regression-Wg8a3x/results.json) `complete=true,error=null,failed=0,total=3134`（counts watch/passed1327 pending1324 review191、issue105/1、guard184/2）；editor/357前端/68PCH EXIT=0；账本 [final-audit66](iteration-20261217/final-audit66/report.json)108/25；P1467Semantics新增 `msvc-stl-floating-traits-compat` 通过；库缺口探针降为7项（traits缺口已补，limits/cmath等仍缺）。正式0.10.83：VSIX SHA-256 `6e22fee99305cf25e6af178d6d092c7ffb6cb5ee0d30182dd84c28c12805bb07`；包内 clangd `d0322496…`未变、clangd.js `e22aaa9c…`；patch/lock `94f85ea8fd4942116224f7a4e36ff9a75c15739a82b63b5882668c2f29b1acea`；安装后 `native/lib/clang/23/include/xtr1common` 存在，`type_traits` 不存在。**导航影响**：xtr1common定义经#line指向原版MSVC路径；其他MSVC头仍原版。**未完成**：limits/cmath/complex/format/charconv/ostream 等库层、bf16/fp128生产helper、complex运行ABI/varargs、0.10.83窗口复测。

## 2026-12-19 `_Complex _Float32/_Float64/_Float128` 前端/Codegen 加入（0.10.82）

DeclSpec complex合法元素类型加入 TST_float32/TST_float64/TST_float128ext（含 complex bf16一行），使 `_Complex _Float32/_Float64/_Float128` 声明与算术通过；p1467Codegen加入 complex f32/f64/f128 add并PASS。最终dev clang `3723c725b01cadd66ecd55b77a5660336f6504891fb9e31b24266cf030597a37`、clangd `d03224967e8dd05917a32e1175f0371d9964038b4ab960b0208ea98328902101`。重跑editor/357前端/68PCH EXIT0、STL0failed/3134、账本[final-audit65](iteration-20261217/final-audit65/report.json)108/25；patch/lock `5dc6cdaedeff746964087c396e45f3e09b1ff04e0dc8bee253516c5bec2033f3`；VSIX [0.10.82](../build/mkvoc_type_probe/vscode/kwon-cpp-ifc-0.10.82.vsix) SHA-256 `5b09d479f3ba2daea0fde3aa4102f6245f6420e63a0cc2ce7f5e2116fab2a1e9`。边界：complex运行时ABI/varargs/外部helper/库层仍未全面验证；_Float32/64/128常规ABI与外部STL兼容层仍待完成。

## 2026-12-19 `_Float32/_Float64/_Float128` 正式交付（0.10.81）

0.10.81修正：`ParseCXXSimpleTypeSpecifier` 为 `_Float32/_Float64/_Float128` 分别映射正确 TST（此前后两者共用 TST_float16，导致 `_Float32{}` 值初始化/functional cast 变 `_Float16`）；`getFloatingRank` 顺序修正为 Float16/BFloat16/Half < Float32 < float < Float64 < double < long double < Float128；P1467 隐式转换统一按目标 rank 高于源 rank 才 widening，无序 f16/bf16 拒绝，修复 `_Float32+float→float`、`_Float64+float→_Float64`、`_Float64{}+_Float64{}`/conditional/compound；新增 mixed/narrow 探针。增量clang3步、clangd relink；最终 dev clang `992cd8d1e64589ebb5a3b8d7388cf1f10fc11f9d6f037183dcb240eb17993c18`、clangd `d5bc9510afc969ade0e4963561dab43cf87b0326bdca51d4d2a3a17caca1cb9f`。最终重跑全部通过：editor/357前端/68PCH EXIT0；官方STL [uc0FU5](../build/dev/native/p3/dev-stl-regression-uc0FU5/results.json) complete=true,error=null,failed=0,total=3134；账本 [final-audit64](../build/dev/native/p3/iteration-20261217/final-audit64/report.json) 108/25；P1467语义/Codegen/Stdfloat全部PASS。patch/lock `c52a09e8984c7d1da00ed7ff28672574eddfa4f7f386371397c16d1109e7b6c1`；VSIX [0.10.81](../build/mkvoc_type_probe/vscode/kwon-cpp-ifc-0.10.81.vsix) SHA-256 `495d926d6614444b46b998886c9895b2f2cb5ca8c21863daf78ac88321c652f6`。边界：外部运行库/ABI/varargs/complex32/64/128/库层仍未全面验证。

在干净树上实现：BuiltinTypes新增 Float32/Float64 独立 BuiltinType（Float128复用已有）；ASTContext初始化/语义宽度/对齐/rank；新增 `isExtendedFloat32Type/isExtendedFloat64Type` 与P1467 ext-ext narrowing方向（`getFloatingTypeOrder(F,T)>0`拒绝）；P1467 predicate包含 Float32/64/128；TokenKinds/Specifiers/DeclSpec/ParseDecl/ParseExpr/ParseExprCXX/ParseTentative/Lexer关键字与type-id；SemaType映射；LiteralSupport f32/f64/f128后缀与SemaExpr字面量类型；StmtPrinter F32/F64；ASTBitCodes PREDEF_TYPE_FLOAT32_ID=75/FLOAT64_ID=76、NUM_PREDEF_TYPE_IDS 529→531、ASTCommon/ASTReader；CodeGenTypes映射IEEE float/double/fp128；Itanium `DF32_/DF64_`，Microsoft artificial tags `__clang::_Float32/_Float64/_Float128`；InitPreprocessor宏3个；stdfloat已有条件别名启用。候选dev clang实测：声明、`1.0f32/f64/f128`、widening `_Float32→_Float64/_Float128`、static_cast、`sizeof` 4/8/16、`!same(float/double)`、宏、std::float32_t/64_t/128_t均通过；负例 `_Float32 x=2.0`、`_Float64 x=1.0f128`正确拒绝；`-c`目标文件生成1541字节，IR签名分别 `float`、`double`、`fp128` 且符号通过 `__clang::_Float32/64/128`区分；PCH头创建与`-include-pch`回读EXIT=0；p1467Semantics（含新增core/narrowing负例）全部PASS、p1467Codegen新增Float32/64/128算术/widening/字面量PASS、p1467Stdfloat三相PASS。正式化：重编clangd（首次误用无/${'utf-8'}的_CL_导致CodeComplete.h UTF-8字符C2001，清clangDaemon生成对象后以 `_CL_='/Y- /utf-8`` 重建110目标成功），同步dev后 clang `65e80cf34822cebe3504f5ff88212f71924350c00ada5e7ba94c3f17f58730c1`、clangd `fd91b97c48b724bfaca527e6a01e4695cdd56618b3fe6e87c6935f3f615bea13`。候选重跑全量357前端+PCH68 EXIT=0；官方STL [E366zl](../build/dev/native/p3/dev-stl-regression-E366zl/results.json) `complete=true,error=null,failed=0,total=3134`（脚本因review计数退出2，非失败）；账本 [final-audit63](../build/dev/native/p3/iteration-20261217/final-audit63/report.json) 108/25；editor.js、P1467语义36 PASS行、Codegen、Stdfloat3、P1949、CPP23 extra12、库缺口8均PASS。patch/lock `e4d859b49f2cf58cc8739e87acdb0d702d4e720a922d32441e70ea6e2e0a843c`；正式VSIX [0.10.80](../build/mkvoc_type_probe/vscode/kwon-cpp-ifc-0.10.80.vsix) SHA-256 `7d4d1891655137bd6376bbe6f12e84a50ce79d3f14f4d07798b26647635e0758`，包内 clangd `fd91b97c…`、clangd.js `e22aaa9c…`。**边界：尚未覆盖 `_Float128` 外部运行库/ABI、varargs、complex32/64/128、全部重载/模板/库层；外部MSVC STL缺口仍在；_Float32/_Float64/_Float128 已真实内建类型而非别名。**

## 2026-12-18 干净重建 clang 与 `_Complex __bf16` 正式交付（0.10.79）

用户授权删除旧不兼容构建目录后，删除 `build/native/llvm-23.1.7-x64` 与 `build/native/kwon-x64`（保留 build/dev、正式VSIX、日志账本），重新 CMake 配置（clang;clang-tools-extra、X86、Release、Ninja、parallel12/link1，中文 includes 前缀），从零构建 `clang` 3108 目标成功，无 error C/FAILED；新干净 `clang.exe` SHA-256 `0886237b1bd4c7b71a4d856a581020fb0ad7088bb0522b79aa437efb43d64a3a`。同步 dev 后全量 C++23 前端357项/PCH68项 PASS（日志 `clean-frontend-suite.log`），P1467/P1949/C++23 extra/外部库缺口探针亦通过。随后在干净树单行放行 [DeclSpec.cpp](../third_party/llvm-project/clang/lib/Sema/DeclSpec.cpp) complex 合法类型加入 `TST_BFloat16`，增量重建 clang 仅3步成功（无 C1853）：候选 dev clang `12daa46329315cd9be8c4056521233b2e6de61df0e2908157d62d69cafb8bdc9`。候选实测 `_Complex __bf16 z=1.0bf16; a+b; a*b` syntax/codegen EXIT=0，obj 1473字节；LLVM IR 为 `{ bfloat, bfloat }`、bf16→float 运算再 fptrunc bf16，双向参数 i32 打包，`sizeof(_Complex __bf16)==4`；更新 p1467Semantics `complex-bf16-arithmetic` 与 p1467Codegen 覆盖，候选上两项 PASS。正式化：在干净树继续构建 kwon-clangd-dev（764目标，无错误）得到候选 clangd `f9ecd760c614e034de349997d9ebfb72a3b15b63ef449115a88e3ac665d81a80`；在候选上重跑 `cpp23-frontend.js` 357项与 `p2582Serialization.js` 68项均EXIT=0、官方STL回归 [QFm18R](../build/dev/native/p3/dev-stl-regression-QFm18R/results.json) `complete=true,error=null,failed=0,total=3134`、账本 [final-audit62](../build/dev/native/p3/iteration-20261217/final-audit62/report.json) `passed108/failed25`、editor.js PASS；更新 patch/lock `d07a4f58f6c6ba5e67d300035ee16d83e89e8349639b608e58e1e9c4302f69`，打包并安装 [0.10.79 VSIX](../build/mkvoc_type_probe/vscode/kwon-cpp-ifc-0.10.79.vsix) SHA-256 `208ed4ae82b3bf3830930e944b73e560fadcfca551340a33c70d7d5c72b713cf`；包内 clang `12daa463…`、clangd `f9ecd760…`、clangd.js `e22aaa9c…`。边界：尚未专项验证 complex bf16 ABI/varargs/库层标准重载（外部MSVC STL仍缺），仅前端语法、算术与 IR/codegen 冒烟；_Float32/64/128仍待实现。补充链接探针：包含 bf16→double/float 截断的可执行文件链接失败于 UCRT/MSVC 运行时缺少 `__truncdfbf2`、`__truncsfbf2`（LNK2019/1120）；随后在探针源内提供软件 RNE 截断 helper（本地 `__truncsfbf2`/`__truncdfbf2`，不改编译器/系统库）并成功链接运行：`sum=3.00 complex=(4.00,6.00)`、RUN_EXIT=0，证明 complex bf16 加法与 varargs 传参在候选 clang 上 ABI 行为正确，缺的是可链接的 helper 库，不是生成结果错误；外部运行库补齐前正式构建仍需显式提供该 helper 库。已固化为可重复脚本 [tests/clangd/p1467Bf16Runtime.js](../tests/clangd/p1467Bf16Runtime.js)：内嵌测试用 `__truncsfbf2/__truncdfbf2` 软件 helper，编译链接运行并断言输出 `sum=3.00 complex=(4.00,6.00)`；PASS。

## 0.10.78 前台 AST worker 并发 -j=2 → -j=6

0.10.76实时窗口证实快速切文件时旧冷解析即使取消仍占住 `-j=2` worker；在0.10.77的500ms取消合并基础上，[clangd.js](../mkvoc_type_probe/vscode/clangd.js) 将 spawn 参数 `-j=2` 提升到 `-j=6`，给前台冷 AST/前置模块并行留出余量，减轻一个/两个长解析拖住全部标签。机器空闲内存约20GB、进程此前 private约3.2GB，采用6而非常驻无限；需真实会话观察内存峰值与尾延迟。补充源码核对：自定义 clangd `projectIndexWorkers()` 在可用内存约20GB时另取 `min(4, cores/2)` 个后台项目索引 worker（ClangdLSPServer.cpp约67–79），所以 j6 时理论重负载线程可同时达到前台6+后台最多4=10，可能提高CPU/内存峰值；0.10.78 因此只作为待用户实测候选，若恶化应回调j并考虑降低后台worker（需隔离重建clangd）。editor.js 新增强制断言 clangd 参数含 `-j=6`（连同稳定 resource-dir、background priority）并全部 PASS。**22:45–22:50 真实重载 0.10.78 实测**（日志 `20261218T224539/.../output_logging_20261218T224541`，1434行，argv确认 `-j=6`、稳定resource-dir、background priority、idle AST limit6；真实`builtUnique=0/reusedUnique=158`，私有内存约1.83GB、工作集1.86GB、系统空闲15.2GB）：documentSymbol 15次10成功/5取消，成功中位158ms/P90 4169ms/最大4544ms（4次<100ms、6次<500ms、7次<1s）；semanticTokens 7/7成功、中位585ms/P90 3903ms/最大4494ms（2次<100ms、3次<500ms、4次<1s）；hover 19/19成功且全部<100ms（中位2ms/P90 3ms/最大61ms）；definition 15/15成功全部<100ms（中位0/P90 1/最大1ms）；慢取消 documentSymbol main_layout.ixx 5551ms。**完整会话23:36结束（2452行）复算**：Outline 30次19成功/11取消，成功中位158ms/P90 4544ms/最大5618ms（8次<100ms、12次<500ms、14次<1s）；Token 19次16成功/3取消，中位356ms/P90 4494ms/最大5614ms（6次<100ms、8次<500ms、10次<1s）；hover 53次43成功/10取消，中位1ms/P90 3ms/最大3377ms（42次<100ms）；definition 58次50成功/8取消，中位0ms/P90 4ms/最大3231ms（46次<100ms）；模块builtUnique0/reused160。较0.10.76真实数据 Outline中位1734→158ms、Token 5402→585ms、取消显著下降；但冷加载P90仍约4s、最大4.5s，不能宣称完全解决。另按用户授权已删除不兼容重建树 `build/native/llvm-23.1.7-x64`（4139文件3.87GB）与 `build/native/kwon-x64`（26文件0.03GB），保留build/dev、正式VSIX与测试日志；后续原生实验需干净configure/build。正式0.10.78：VSIX SHA-256 `c82c0c7738129007726549693bc8d46eedd9e81bfe1fdaf6091d0cd3ed29284e`；包内 clangd.js `e22aaa9cd860663d538e2da744129ca5b0cb85780ffa3313e3da4c2620feb4a7`；clangd/补丁未变。

## 0.10.77 冷 Outline/Token 可取消 500ms 延迟合并

针对0.10.76实时窗口快速切标签造成20个冷AST/前置模块任务、旧任务取消仍占满 `-j=2` 的问题，[clangd.js](../mkvoc_type_probe/vscode/clangd.js) 新增 `coldWait(ms,token)`，只有 Outline/Token **缓存未命中**才在发送 LSP 前等待500ms（`nativeNavigation.js` 对 outline/tokens 传 coldDelay=500；hover/definition 等不延迟，内存/磁盘缓存命中立即返回）。等待期间 token 取消则 reject(`cancelled`) 且**从不发送 LSP**，避免为只停留瞬间的标签启动数秒冷 AST；停留在文件上的请求500ms后正常发送。新增 [tests/clangd/debounce.js](../tests/clangd/debounce.js)（transient取消在LSP之前、stayed延迟后发送、缓存命中绕过延迟）PASS；[editor.js](../tests/clangd/editor.js) 全部 PASS。正式0.10.77：VSIX SHA-256 `dd12dca27a9e09915c441988a618d62d07c0c03d5792d30c21fa234a88e0d322`；`clangd.js` `e2c317126ec24d0270a3780f13f15f5edb1ec2f01067519a629c61dc63fad850`；`nativeNavigation.js` `3fc7549010b29d8206ede674bfbef06d5a8f978b7b7b11a2b9257bde7e61465b`；clangd/补丁未变。

## 0.10.76 重开干净快照的 hover/definition 位置结果复用

**指标口径更正（22:13 发现并修正）**：`latencyAudit.js` 初版误把 `reply:textDocument/<method>(<id>) <duration> ms` 的请求 ID 当作耗时（取 m[2] 而非 m[3]），所以此前写的“0.10.70/0.10.76 成功请求全部<100ms、中位51ms”等是请求 ID 分布，不是真实延迟。已修正脚本并用正确 duration 复算：**0.10.70 真实**（同1346行日志）documentSymbol 24次18成功/6取消，成功中位796ms/P90 2506ms/最大3134ms（<100ms 2次、<500ms 7次、<1s 9次）；semanticTokens 26次21成功/5取消，中位418ms/P90 2428ms/最大59370ms（<100ms 5次、<500ms 11次、<1s 14次）；hover 19次11成功/8取消，中位1ms/P90 5ms/最大383ms（服务器取消等待最大47839ms）；definition 5/5中位1ms/最大46481ms。**0.10.76 实时窗口**（日志20261218T221243/.../output_logging_20261218T221245，2126行，PID51660，模块builtUnique0/reused160）：documentSymbol 25次8成功/17取消，成功中位1734ms/P90 10615ms/最大13935ms（0次<500ms）；semanticTokens 21次14成功/7取消，中位5402ms/P90 14602ms/最大21150ms（0次<100ms、1次<500ms）；hover 106次81成功/25取消，中位1ms/P90 2ms/最大3913ms（76次<100ms）；definition 35次16成功/19取消，中位0ms/P90 2331ms/最大4054ms（11次<100ms）。最长服务器取消回包 documentSymbol(92)56598ms、semanticTokens(93)56485ms，期间日志定位 `engine.cppm` 构建前置模块耗时56.29s；客户端慢取消记录 semanticTokens engine.cppm 7506ms。进一步核对启动段：约30秒内收到21次 `textDocument/didOpen`、只有4次 didClose，却触发20个 `ASTWorker building file`、20次 `Built prerequisite modules`（0.19–56.29s）；用户快速切换标签后旧 AST 请求虽已取消并回包 `Task was cancelled`，但服务器端构建已占用 `-j=2` 的 AST worker 直到解析完成，新文件排队，解释了大量取消/长尾。`Built module=2` 只是 GC 文本 `built module files` 被字符串匹配的假计数，cacheAudit 的真实 `Built module ... to C:` 为0。下一步优先减少快速切换时无用冷 AST 启动/排队（短延迟合并与取消前避免发 LSP）并评估前台 worker 与后台索引并发。结论：**Outline/语义着色冷加载仍达1.7–21s，不能宣称交互延迟已整体解决**；hover/definition 多数毫秒级。0.10.76 的结果缓存仅在已有成功结果/重启磁盘缓存建立后生效，未解决首开与外部SDK源冷解析。

0.10.71 尝试全文档位置缓存破坏 shared cancellation 生命周期，已回退；0.10.76 改为独立 `lookupCache`（最多128项，仅内存、仅 `item.reopened` 的干净重开快照可查）：成功 hover/definition/declaration/implementation/type/references/usages 对干净文档按 op+文件+版本+位置缓存最终结果（含路径映射），普通活动文档不查，重开后命中同 revision 结果不发 LSP；编辑 revision/版本变化自动失效，取消请求不写不读缓存。editor.js 新增断言：重开 Outline 缓存命中后，重开 hover(pos line0 char9) 返回原结果且 `pending.size` 不变；全部 PASS。正式 0.10.76：VSIX SHA-256 `6d10a959333dcec48e0d5baf079a629672b252f5f2d6755b51e27f7d46bf2ae2`；包内 clangd.js `598342aa0d5a3fb1971ca6ae7669674a08a4a8bbb59a10c35700163c1c5f80e4`；clangd/补丁未变。

## 0.10.75 语义 Token 也支持跨重启磁盘缓存

0.10.73 只持久化 Outline；0.10.75 将 Outline/Tokens 统一按 op+路径+版本+project.fingerprint+文本哈希写入工程 `.kwon/client-outline` / `.kwon/client-tokens`（原子写；tokens 存为数字数组并在读取时恢复 Uint32Array）。冷启动后已缓存文件的 Outline 与语义着色都可直接命中磁盘缓存、无 LSP 请求；任意编辑/版本/配置变化自动失效。editor.js 跨重启测试扩展：新 client 查询 Outline 与 tokens 时 `restarted.pending.size=0`、返回 `Box/width` 及合法 Uint32Array tokens；全部 PASS。另补库层实测：`#include <complex>` + `std::complex<_Float16> z{1.0f16,2.0f16};` 虽 EXIT=0，但触发 MSVC STL `warning STL4037: The effect of instantiating the template std::complex for any type other than float, double, or long double is unspecified`，说明当前 MSVC STL 未为扩展浮点提供规范的 `std::complex` 特化/重载；`_Complex _Float16` 是 Clang 前端扩展语法可用，不等于标准库 P1467 complex 支持，两颗缺口分开保留。前端 `_Complex __bf16` 的拒绝点已定位在 [DeclSpec.cpp](../third_party/llvm-project/clang/lib/Sema/DeclSpec.cpp) complex 合法性检查（仅 float/double/float128/float16/ibm128，无 TST_BFloat16）；尝试单行放行后增量 `clang` 重建遇到 `fatal error C1853`：clangAST 的 `cmake_pch.cxx.pch` 与当前编译器版本不兼容，多个 clangInstallAPI 目标失败；按第三方构建规则未删改 PCH，已恢复源码基线，dev/构建树 clang 哈希仍 `05568f34…`。后续需在干净隔离构建目录验证 complex bf16 前端+codegen，不把单行放行当已支持。另实测 `<limits>`：`std::numeric_limits<_Float16>` 与 `std::numeric_limits<__bf16>` 均为 `is_specialized == false`、`is_iec559 == false`、`digits == 0`（generic 未特化默认值），不符合扩展浮点应报告基础 IEEE 格式/精度及 `is_iec559` 的库层要求，保留为外部 MSVC STL 缺口；`<atomic>` 仅做语法探针，未据此宣称规范特化。`<format>` 实测 `std::format("{}", _Float16(…))` 失败：MSVC STL `formatter<_Float16,char>` 默认构造被 delete、无 `parse`，无扩展浮点格式化器，属库层缺口。`<cmath>` 实测 `std::sqrt(_Float16)` / `std::sqrt(__bf16)` 均报 `call to 'sqrt' is ambiguous`：候选只有 UCRT double 与 MSVC STL float/long double，无扩展浮点重载，属库层缺口；不能以 C 内建函数或隐式转换替代 P1467 标准重载。`<charconv>` 实测 `std::to_chars(b,e,_Float16(...))` 报 `call to 'to_chars' is ambiguous`（只有标准整数/float/double/long double 等重载，无 `_Float16/__bf16`），属库层缺口，不能用隐式转换冒充。`<ostream>` 实测 `std::ostream << _Float16` 报 `use of overloaded operator '<<' is ambiguous`（候选有 bool/整数/float/double 等，无扩展浮点），I/O 重载缺口保留；`std::to_string` 同探针未能越过前置错误，未单独定为通过。上述库层缺口已固化为只读探针脚本 [tests/clangd/p1467LibraryGaps.js](../tests/clangd/p1467LibraryGaps.js)（8 项全部 PASS，默认 dev clang，临时源码在 build/dev 下并在结束时清理）：traits-false、limits-default、complex-unspecified、format-unavailable、cmath-ambiguous、charconv-ambiguous、ostream-ambiguous、p0533-floor-not-constexpr。脚本对每项断言当前 MSVC STL/UCRT 的失败/警告特征；若未来库升级行为改变，脚本会提示重新审计矩阵，避免把外部缺口误报为前端完成或长期沿用过期结论。正式 0.10.75：VSIX SHA-256 `57506964e5de523cf6f4a0e8706e4a13a4ae76e04c14d9ff174f8c67b4c5b881`；包内 clangd.js `54c982bd50ae10e7fb0dc223fd16a04ff4f619bd35ac36d407117302c7789381`；clangd `fefba41e…` 与补丁 `5751866e…` 未变。

## 0.10.74 clangd 保留 AST 从 1 提升到 6

低峰完成 [ClangdLSPServer.cpp](../third_party/llvm-project/clang-tools-extra/clangd/ClangdLSPServer.cpp) `MaxRetainedASTs` 1→6（日志 `Project preamble worker limit: 1, idle AST limit: 6` 实测确认）。editor.js 全部 PASS（含跨重启 Outline 磁盘缓存、缓存命中/失效、sticky snapshot）；官方 STL [QaC815](../build/dev/native/p3/dev-stl-regression-QaC815/results.json) `complete=true`、`error=null`、0 failed，账本 [final-audit61](../build/dev/native/p3/iteration-20261217/final-audit61/report.json) `108 passed / 25 failed`。正式 0.10.74：VSIX SHA-256 `f229c2e1a41ce89cd2fe214774a35808c313d773b636b2a22f74a0a1c7afaf99`；包内/dev clangd `fefba41ef9d4b5b334af52279e093538cd6b1c412e5adc65169af7b9f97ebec4`；clang `05568f34…` 未变；LLVM 补丁/lock `5751866e7b68026f4cbbb43fdf9f41fdc743d0df370152f454e755600054f48a`。

## 0.10.73 跨重启持久 Outline 缓存：冷启动首开可直接显示

0.10.72 缓存只在单进程内存；VSCode/扩展重启后首个 Outline 仍等 AST。0.10.73 在 [clangd.js](../mkvoc_type_probe/vscode/clangd.js) 增加 outline 磁盘缓存：key=SHA-256(规范化文件路径+版本+project.fingerprint+清理BOM后的文本)，值写工程 `.kwon/client-outline/<hash>.json`（原子 tmp+rename）；首次冷打开干净文件若命中，直接返回缓存 Outline 并生成即时语义着色请求（着色不缓存到磁盘；任意编辑/项目 fingerprint 改变 key 变化自动失效）。editor.js 已写入并核对缓存文件存在，并新增跨重启断言：首个 client 退出后，新 client 启动并对同一文件请求 Outline，直接命中 `.kwon/client-outline` 磁盘缓存（`restarted.pending.size=0`，无 LSP 请求），返回 `Box/width`；全部 PASS。正式 0.10.73：VSIX SHA-256 `337cd25ca708f413c101a3e49a5c621e3bd51d15446a029c56c3a02770d7b791`；包内 clangd.js `4b2ad0d4ac802eca6bbc016eb826c6f9442aea20619194fab9b64301520d7dcf`；clangd/补丁未变。

## 0.10.72 Outline/着色结果缓存覆盖所有未变干净文档

0.10.71 结果缓存只对关闭后重开（`item.reopened`）生效；同进程在多个已打开标签间切换时，若 AST 被 evict 仍会重新请求 clangd。0.10.72 将 [clangd.js](../mkvoc_type_probe/vscode/clangd.js) 的 outline/tokens 缓存扩展到所有 `!item.dirty` 文档：只要文件版本/revision 未变，直接命中处理后的符号或语义 tokens，不发 LSP 请求/不等 AST；任意编辑（dirty 更新）递增 revision 自动绕过并失效。`editor.js` 更新：clean outline 二次查询直接缓存复用；dirty 编辑绕过；shared cancellation/timeout 测试先清缓存确保仍验证真实 LSP 路径；全部 PASS。正式 0.10.72：VSIX SHA-256 `38e1331bbbfdc4741b6a1689aae156e82dc07943dfb2260f7f08e8d537121f20`；包内 clangd.js `9f6699b6a7a3972d86efc2112da8930d8957215fee52daedf14d6492be3f1857`；clangd/补丁均未变。

## 0.10.71 重开 Outline/着色结果缓存：不再等 AST

0.10.70 当时审计曾误报稳定请求已<100ms（见下方口径更正；真实为 Outline 中位796ms、Token中位418ms），首次冷开大 TU/外部源仍 5–59s，关闭重开若 AST 被逐出仍重建。0.10.71 在 [clangd.js](../mkvoc_type_probe/vscode/clangd.js) 增加 clean snapshot 的 outline/tokens 结果缓存（最多64项，按 revision+文件版本校验）：`query` 成功后将处理后的 Outline 符号/语义 tokens 存入 `cache`；干净 `release` 关闭后同版本同内容重开，`item.reopened` 命中同 revision 缓存直接返回，不再发 LSP 请求、不等待 AST；任意编辑会递增 revision 使旧缓存失效，dirty 文档不写/不读缓存。`editor.js` 新增强制断言：sticky release/reopen 不发 didClose/didOpen；缓存命中 Outline 不产生 pending LSP 请求；全部 PASS。正式 0.10.71：VSIX SHA-256 `3d957b3f2a668e361dbf3c12c398a57d92c8ccb97a38405b14b8f2ad5c005b7d`；clangd.js `dce821b154a227e4eca544f5eb9ceb1fdf7e8243f1869765a5d9f838ee5565fc`；包内 clangd 仍 `83eba9e9…`，补丁/lock 仍 `7f14442e…`。

## 0.10.70 的 Outline/重开延迟修复（JS-only 第一阶段）：保留关闭文档快照

0.10.69 重载后实测延迟仍不可用：新日志 `output_logging_20261218T201809` 中 built=0、reuse=1055、lockWaits=0，但 documentSymbol 24 次仅5成功/19取消，成功中位6725ms、P90 7728ms、最大21361ms；semanticTokens/full 10次6成功/4取消，成功中位1514ms、P90 17753ms、最大18610ms。根因转向大 TU 的 AST 解析/保留：`MaxRetainedASTs=1` 且关闭标签发送 didClose 直接销毁 worker/AST，重开需重新反序列化所有模块。0.10.70 在 [clangd.js](../mkvoc_type_probe/vscode/clangd.js) 增加 `release` 保留干净关闭文档快照（有界 LRU 6 个），`nativeNavigation.js` 的 close 调用 release；重开同一版本/内容直接走原 clangd 文档与已保留 AST，内容/版本不同则回退 didClose+didOpen；dirty 文档仍立即关闭。`editor.js` 回归（含 mock 兼容 `retained ??= new Map()`）全部 PASS。注意：当前 clangd 仍为 `MaxRetainedASTs=1`（C++ 改6触发约1413目标重建，本轮为避免抢占用户资源已中止并恢复基线），所以第一阶段只保证最近1个 AST 保留在内存、其余最近快照仍在，但 AST 被逐出时会重建；后续需在低峰重建 clangd 并把 retained AST 提升到6以覆盖多标签切换。**20:37 实际重载 0.10.70 后实测**（日志 `20261218T203708/.../output_logging_20261218T203709/1-Kwon C++.log`，339行统计）：此时 `lockWaits=0`、模块缓存直接复用；`definition` 4/4成功、全部 ≤1ms；`hover` 8次7成功（6次<100ms、中位1ms、P90 2ms、最大383ms）；`semanticTokens/full` 5次4成功（3次<100ms、中位1ms、P90 3ms、最大964ms）；`documentSymbol` 2次1成功1101ms、1次取消9827ms（navigation.cpp 首次解析需7.3s，用户中途切到 components_api 后其 Outline 1.1s 完成）；`functionBody` 0ms、`declaration` 0ms。说明常规定义/悬停/着色已恢复到毫秒级，首个大型模块 TU 的完整 Outline 仍约1–7s；后续 retained AST=6 将覆盖多标签切换。随后日志扩展到549行（20:37:56）：整体 documentSymbol 5次仅1成功/4取消，hover 13次7成功/6取消，semanticTokens 7次6成功/1取消，definition 5次全成功但出现46,481ms异常；定位异常集中在外部 SDK 源 `%USERPROFILE%\Desktop\imgui_mk\imgui_mk\modules\widget.cppm`：其编译命令从 `C:\Cpp_Libs\mt\lib\Release\mkui\share\mkui\modules\widget.cppm` 推断，首次 AST 构建阻塞约47–59s，导致#13/#21/#26 documentSymbol取消及后续hover/definition排队；内部 `components_api.ixx`/`navigation.cpp` 等仍是1.1s/7.3s首开和ms级后续。下一步需单独处理外部映射 SDK 源的编译命令/隔离解析，不能算全量延迟已解决。

## 0.10.69 的前台响应优化：后台索引降为 background 优先级

补充矩阵探针 `cpp23Extra.js` 扩至 11 项（新增 P2266R3 simpler implicit move、P2448R2 relaxed constexpr），全部通过；最新缓存审计覆盖率 266/291，剩余25个仍由同一活动进程首次构建。


针对 0.10.68 审计暴露的首次预热期前台与后台争用，[clangd.js](../mkvoc_type_probe/vscode/clangd.js) 启动参数加入 `--background-index-priority=background`（原默认 `low`；balance→minimum priority/idle CPU，减少后台模块索引抢占前台 AST worker 的 CPU）；不改 resource-dir 稳定路径，因此从 0.10.68 升级到 0.10.69 不引入新缓存键，已有 `.kwon/modules` 可继续用。`editor.js` 新增 hard assertion 锁定该参数并全部 PASS；包仅 JS/版本变化，clangd 仍为 `83eba9e9…`，补丁/lock 仍为 `7f14442e…`。正式 0.10.69：VSIX SHA-256 `99df78f3ec3491ee5b1b53defc2ef6c6200ce96ef1e7d997785c8bfd2d377fbc`，源码/包内 `clangd.js` `ec71eb11a1046c05412e6bc392eb2bc7aa157e5cb414ded13dbfba768deaded6`。注意这只能降低后台 CPU 抢占，无法完全消除同一模块首次构建期间的模块锁等待；完整消除仍需后台跳过/让出未缓存模块构建。

## 0.10.68 的跨版本模块缓存复用：稳定工程 resource-dir

复核用户“缓存没有复用/重开加载半天”日志：确有真问题。模块缓存子目录哈希包含完整编译命令，而 clangd 自动附加的 `-resource-dir=%USERPROFILE%\.vscode\extensions\kwon-local.kwon-cpp-ifc-0.10.67\native\lib\clang\23` 带扩展版本号；升级后键变化，旧 `.kwon/modules` 中约 6GB/748 个 `.pcm` 里 473 个旧文件未被命中，当前运行 `reused_without_build=0`，只能先新构 207 个模块再在本次内复用 7,202 次；同一进程的后台索引还在争模块锁（owner `alen 24852`）。0.10.68 在 [clangd.js](../mkvoc_type_probe/vscode/clangd.js) 增加 `stableResourceDir`：首次/内容变化时把随包 `native/lib/clang/23`（303 文件、8.27MB）复制到工程 `.kwon/toolchain/clang/23` 并写内容 SHA-256 标记，启动 clangd 显式传 `--resource-dir=<工程稳定路径>`；编译命令哈希以后不再带安装版本目录，后续扩展升级可复用模块 PCM。`editor.js` 已核对 clangd argv 中确实为临时工程 `.kwon/toolchain/clang/23` 且资源复制完整、原 Outline/取消/6 首读回归通过，并加入 hard assertion；实际 VS Code 0.10.68 日志（20261218T192259）argv 第 7 项已为 `--resource-dir=%USERPROFILE%\Desktop\mkvoc\code\.kwon\toolchain\clang\23`，截至 19:27 `Still waiting=0`、built 92/reused 739，剩余为稳定新键的首次冷构建。该会话 19:25–19:26 因 project closed 重启过 clangd；按重启点切分日志核对：重启前已构建 53 个唯一模块，重启后这 53 个全部直接复用（`after_reused_prebuilt=53`），只再新构 82 个，证明稳定路径缓存可跨进程/重启复用；后续完整预热后重启应不再新构。19:38 审计：工程共有 291 个 `.ixx/.cppm`，稳定路径下已缓存 177 个源模块（177 个父目录均只有一个稳定命令哈希目录，重复哈希=0；386 个带时间戳 `.pcm` 副本属于正常 copy-on-read）；最后进程 built_unique109、reused_without_build57；仍剩 114 个模块在后台首次构建（19:38:37 仍 `Built module htdemucs`）。因此当前并非只 Outline 复用：所有已缓存模块被任何功能共享复用，但首次冷预热尚未覆盖全部 291 个模块，请求落到未缓存模块或与其争锁时仍会等数十至数百秒。新增只读审计脚本 [tests/clangd/cacheAudit.js](../tests/clangd/cacheAudit.js)：按 clangd 进程拆分 `builtUnique/reusedFromPriorProcesses/reusedWithoutBuild`，并统计 documentSymbol/semanticTokens/hover/definition 的取消、慢请求、最大耗时与工程模块覆盖率；修订审计口径（此前按工程源/全部缓存目录估算不准确）：以 `compile_commands.json` 中 312 个唯一模块单元为分母，并只统计稳定 resource-dir 启用后（marker 19:23:10 之后）生成的 PCM；最新实测稳定缓存覆盖 **310/312**；按 compile_commands 模块文件名对照，唯一没有任何缓存的单元是 MSVC 系统 `std.compat.ixx`（工程未使用），其余工程/外部模块均已生成稳定 PCM（另有同 basename 多单元计数差异）。20:01:22 最后构建 `voc.models.detail.audio_batch`，20:01:38 日志出现 `Background index idle`，内存降到约800MB，首次冷预热与后台索引完成。**20:18 实际重载 0.10.69 成功验证**：日志 `output_logging_20261218T201809/1-Kwon C++.log` argv 含... (line truncated to 2000 chars)

## 0.10.67 的 VS Code 前端加载/Outline 修复：Windows 模块锁残留

用户报告前台加载慢、Outline 空白、跳转等待久。日志 `output_logging.../1-Kwon C++.log` 持续 `Still waiting for module lock ...BC6AEE55FAB73761 after 150s`，`documentSymbol` 49,428ms cancelled、`semanticTokens/full` 49,313ms cancelled；锁文件内容 `localhost 45972`，PID 45972 已不存在。根因是 LLVM `LockFileManager::processStillExecuting` 在 Windows 恒返回 true，崩溃/终止 clangd 留下的模块锁永不回收。后移植上游 [PR #236327 / commit `516a9d40…`](https://github.com/llvm/llvm-project/commit/516a9d40b3717d7ef8fcf9bf0ef076f6748691d0)：Windows 用 `OpenProcess`/`GetExitCodeProcess` 判定 owner 已退出，`getHostID` 改用计算机名；并兼容旧锁 `localhost` 写作本机。重编 dev clangd/clang 后实际 mkvoc 工程 `nativeNavigation.js` **PASS，4.793s**（锁 `BC6...lock` 被回收），`editor.js` 原 Outline/cancellation 检查 PASS；官方 STL [6eezcB](../build/dev/native/p3/dev-stl-regression-6eezcB/results.json) `complete=true`、0 failed，账本 [final-audit60](../build/dev/native/p3/iteration-20261217/final-audit60/report.json) `108 passed / 25 failed`。正式 0.10.67：VSIX SHA-256 `70d7a723d30400247f440e7b699c18963757e3d7cfc1689bb3ae0cc6bc744ddf`，包内/dev clangd `83eba9e920d3adf043dc7a4881d0a5874c1374548d547767a75587b61bd4ce54`，dev/构建树 clang `05568f34f0de272d741546c41cd013b8e13426b81f02fbb10b1965cda94c9640`，LLVM 补丁/lock `7f14442e0c0952f708423b407c0c94cde5eb5319faf001f56a2bf4a9b25e9f8e`。

## 0.10.66 的 P1467 部分 `<stdfloat>`

新增 Clang 资源头 `lib/Headers/stdfloat`：C++23 门控，hosted 先 `include_next`，再按 `__STDCPP_FLOAT16_T__/__STDCPP_BFLOAT16_T__` 定义 `std::float16_t=_Float16`、`std::bfloat16_t=__bf16`；MSVC STL 14.52 的 `<stdfloat>` 仅空命名空间，因此由资源头补充；`float32_t/64_t/128_t` 不定义，不别名标准 float/double。`p1467Stdfloat.js` 3 项通过；`cpp23Extra.js` 补 P2071R2/P1169R4/P2647R1/P2266R3/P2448R2/P0330R8 后 12 项通过；`p1467Semantics.js` 扩至 31 项通过；新增 `p1467Codegen.js` 后端 lowering 冒烟通过（新增条件运算、列表窄化、用户转换选择、constexpr 算术、复合赋值）；`p1949.js` NFC/XID 标识符探针 5 项通过。二进制沿用 `79bdac41…`，官方 STL [quMDm3](../build/dev/native/p3/dev-stl-regression-quMDm3/results.json) `0 failed`，133 账本 [final-audit59](../build/dev/native/p3/iteration-20261217/final-audit59/report.json) `108 passed / 25 failed`。正式 0.10.66：VSIX SHA-256 `e3cb79c1d2b5c8c409f93fbd081046ff841298c192615c92739c8980902e0590`，stdfloat SHA-256 `9a1601d61f42d6671efd8a3a2a76523e1af88ce39ed423bad84cd035ca394ea4`，LLVM 补丁/lock `af0345d38873be0e72010e5bcd2dc3ecbb8777901a966a4eb9d92ffde4d2f2c0`。

## 0.10.65 的 P1467 转换规则 C++23 门控

0.10.63 的 P1467 隐式转换/无序算术限制仅应在 C++23 生效；修复三个 ASTContext 谓词先检查 `LangOpts.CPlusPlus23`，保留 C++17/20 原有宽松转换（`_Float16 x=1.0f`、`f16+bf16`），C++23 行为不变。`p1467Semantics.js` 增至 20 项通过；官方 STL [quMDm3](../build/dev/native/p3/dev-stl-regression-quMDm3/results.json) `complete=true`、0 failed；133 账本 [final-audit59](../build/dev/native/p3/iteration-20261217/final-audit59/report.json) `108 passed / 25 failed`。正式 0.10.65：VSIX SHA-256 `f95cc7d5a2be1461782fe56c6044de238f791f0e5044093ba4c968bb21bde921`，包内/dev clangd `79bdac41d26a9fad2e24be78aec7176725ac99c7581ba270815e9bd577685a97`，dev/构建树 clang `cecd525755336d5aed0e0e7e253d8afaf2ecd10cf3c9042830ed2dcd07dd4075`，LLVM 补丁/lock `fd81d6f9efea52e44be7d39b0e3da56ef43291f197235a7bf22272b2eefae4d8`。

## 0.10.64 的 P1467R9 条件预定义宏与 bf16 字面量打印

C++23 模式下按目标能力预定义 `__STDCPP_FLOAT16_T__/__STDCPP_BFLOAT16_T__`，未实现的 32/64/128 类型不定义对应宏；补齐 `StmtPrinter` 的 BFloat16 后缀 `BF16`，避免打印 bf16 字面量触发 unreachable。`p1467Semantics.js` 扩展为 19 项通过，`p1467.js` 4 项、前端 357 项复测通过；官方 STL `sclALM` `complete=true`、0 failed；133 账本 [final-audit58](../build/dev/native/p3/iteration-20261217/final-audit58/report.json) `108 passed / 25 failed`。正式 0.10.64：VSIX SHA-256 `cb7520298dc62cfd59ecf7ba9d56caff7e2ec52cb84fe855c7d854e400d22fdb`，包内/dev clangd `98f1ec1beb70080fb1e16394e2240f96e1078a2d848d22dc49e7f1506c196fdf`，dev/构建树 clang `bedafa132be8270166d376b6b3523ff3591674439dbbc0aacb0eff91528df23c`，LLVM 补丁/lock `99e02aea805a8f46987158060f99e8f485bb4431b5b8302d711fd88c49626c1b`。

## 0.10.63 的 P1467R9 已有扩展浮点转换规则与 FP16 头修复

对已有 `_Float16`/`__bf16` 落地 P1467 转换语义：标准→扩展隐式 narrowing 拒绝、`_Float16`↔`__bf16` 无序隐式转换与算术/比较拒绝、扩展→标准 widening 允许、常规算术结果类型符合规范；`static_cast` 允许所有扩展浮点与标准浮点之间显式转换（含 f16↔bf16），`clang -c` 后端 lowering 通过。同步修正 Clang 自带 `lib/Headers/avx512fp16intrin.h` 三处向量零初始化 `0.0`→`0.0f16`，避免 clangd 在 `/std:c++23preview /permissive-` 解析 STL 时于该头失败。新增 `tests/clangd/p1467Semantics.js` 17 项 PASS；p1467.js 4、cpp23-frontend 357、cpp23Extra 4、PCH/导入 68 项通过；官方 STL [QxMvAg](../build/dev/native/p3/dev-stl-regression-QxMvAg/results.json) `complete=true`、0 failed；133 账本 [final-audit57](../build/dev/native/p3/iteration-20261217/final-audit57/report.json) `108 passed / 25 failed`。正式 0.10.63：VSIX SHA-256 `9054a08815ad093985986cfe29a3326120495819dcc885a8f36d53c7be36ab2f`，包内/dev clangd `a804b5266238aa7b386aee346dd304a969f0bc85f9f4a80ef313622305dbcd30`，dev/构建树 clang `97e4ab637ed7fc0d114cf42598d0514cf1eb2b6ebcbbbfc91ce2e5b04bf2a886`，LLVM 补丁/lock `e12431e4b2e51be2a0a249d0b3725f743f948c74ccd27d3f9e0886073b632ae0`。`_Float32/_Float64/_Float128`、f32/f64/f128、完整 rank/subrank/overload、标准名称/ABI/库仍保留缺口。

## 0.10.62 的 P1467R9 bf16 字面量后缀

按 P1467R9 与 GCC 编译器 part 参考，在 `LiteralSupport` 增加 `isBFloat16`，目标支持 `__bf16` 时接受 `bf16`/`BF16` 浮点常量后缀并在 `SemaExpr` 产出 `BFloat16Ty`；整数 `1bf16` 仍按无效数字/后缀拒绝，值保持转换 `double x = 1.0bf16;` 可用。新增 `tests/clangd/p1467.js` 4 项通过；前端 357、扩展 C++23 探针 4、PCH/导入 68 项复测通过；官方 STL [TtYp85](../build/dev/native/p3/dev-stl-regression-TtYp85/results.json) `complete=true`、0 failed；133 账本 [final-audit56](../build/dev/native/p3/iteration-20261217/final-audit56/report.json) `108 passed / 25 failed`。正式 0.10.62：VSIX SHA-256 `f9ecea69ca1cf19000bb6fae48a60a59aa6eff657bd6cd3c6fe9dcc6b6116628`，包内/dev clangd `f3fa271e5fde01348b8fa16b52d5f126898a233890c37166e6c53a91aeecac8f`，dev/构建树 clang `c8a30141640ebd9cfbe4db4ec35a13c4f9b751406674950fdd4e4e02895ce239`，LLVM 补丁/lock `dc4888c1008c0e7d54099a99f8c5e7fea005c34c8632fc264c2d2ef563692533`。`_Float32/_Float64/_Float128`、f32/f64/f128、转换排名/重载、标准名称、ABI/代码生成仍保留为跨层缺口。

## 0.10.61 的 P2582 第四批接手复核、正式打包与 STL 崩溃修复

GPT 接手的第四批 dev 前端已重写继承构造函数 CTAD 的模板替换、偏特化/依赖返回类型处理、重载排序与 `NoteImplicitDeductionGuide`，并在 `SemaInit`/`ASTImporter` 补齐 typedef 结果和模板参数种类区分；[357 项前端探针](../tests/clangd/cpp23-frontend.js)与 [68 项 PCH/AST 合并/命名模块导入](../tests/clangd/p2582Serialization.js)通过。接手后用最终 dev clangd 首次运行官方 STL 定向回归时，解析 `std::tuple` 前向声明主模板的显式 guide 后刷新指引崩溃（`0xC0000005`，失败原始结果 [dev-stl-regression-CMZrfm](../build/dev/native/p3/dev-stl-regression-CMZrfm/results.json)）。根因是 Refresh 条件对无 `DefinitionData` 的主模板调用 `getNumBases()`；修复为先取 `getDefinition()`，无定义或没有直接基类则直接返回。

修复后重建 `clang`/`clangd` 并同步 dev 副本：官方 STL [Me0DXH](../build/dev/native/p3/dev-stl-regression-Me0DXH/results.json) `complete=true`、0 failed；357 前端与 68 跨文件检查通过；133 账本 [final-audit55](../build/dev/native/p3/iteration-20261217/final-audit55/report.json) 为 `108 passed / 25 failed`；`moduleImplementation.js`、`editor.js` 与实际工程 `nativeNavigation.js` 通过。正式 0.10.61 已打包安装：VSIX SHA-256 `f63cdbea6436ed68dee05986b2610f1e9ebcef73c060976254631ccd146c830b`，包内/ dev clangd `42294b1312e1b38bee3547335f51477997b5ad20495ab4c779b672ebb669989b`，dev/构建树 clang `6403629078ffd6a2645b82fe69695786ae4c762d0930a4b447516b86180d6610`，LLVM 补丁与 lock `85fecdd17b11cd451e1ada786d41d086b17abdcd4f8625705a78fce02ce3f8bb`。

## 0.10.60 的非类型参数包偏特化基类

偏特化基类模式统一允许非类型模板参数包并新增 `PackExpansionExpr` 递归统一；`template<int... Ns> struct A; template<int N, int... Ns> struct A<N, Ns...> { A(IC<N>, IC<Ns>...); };` 派生 `B<N, Ns...>` 生成 `auto (IC<N>, IC<Ns>...) -> B<N, Ns...>`，实例化 `auto (IC<3>, IC<4>, IC<5>) -> B<3, 4, 5>`。`B b{IC<3>{}, IC<4>{}, IC<5>{}}` → `B<3,4,5>`，空尾包 `B b{IC<3>{}}` → `B<3>`。`tests/clangd/cpp23-frontend.js` 102 项探针通过（含约束+模板模板参数包/非类型参数包偏特化正反例、模板头 requires、派生 constrained-parameter、重排显式 guide 约束映射、算术偏移模式 + 约束及限定符/嵌套不匹配安全负例）。

## 0.10.60 的继承显式 guides 模板头约束

修正继承显式 guides 丢失基 guide 模板头关联约束的问题：读取 `GTPL->getAssociatedConstraints()`，按 `GuideMap` 映射到派生模板参数后并入 NewRC。`template<Big T> A(T*) -> A<T>;` 派生 `B<T> : A<T>` 生成 `B(T*) -> B<T> requires Big<T>`；正例 `int* p; B b{p}`→`B<int>`，负例 `char* q; B b{q}` 被 `constraints not satisfied [with T=char]` 拒绝（此前会错误成功）。`tests/clangd/cpp23-frontend.js` 86 项探针通过。PCH 序列化回读验证 `tests/clangd/p2582Serialization.js`：同一 PCH 内继承隐式构造 guide、受约束显式 guide、受约束参数包偏特化 guide 在另一 TU 加载后正例通过、`char*` 负例仍被 `constraints not satisfied` 拒绝。

## 0.10.60 的继承显式 guides 派生模板约束

继承显式 guides 现在同时并入派生类模板自身的 `DerivedParams->getAssociatedConstraints()`（requires-clause / constrained-parameter），与基类约束、guide 自身约束逻辑与合并。`template<class T=char> requires Small<T> struct B : A<T>` 正例 `B b(1.0)`→`B<char>`；默认 `T=long` 负例在 guide 推导阶段报告 `candidate template ignored: constraints not satisfied [with T = long]`。`tests/clangd/cpp23-frontend.js` 84 项探针通过。

## 0.10.60 的继承显式 guides 基类约束与约束+包组合

主模板基类的关联约束原先只并入继承构造的隐式 guides，现也经 `ExtractTypeForDeductionGuide` 映射并并入继承显式 guides 的 trailing requires；正例 `template<class T=int> A(double)->A<T>` 派生 `B<T> : A<T>` 在 `Big<int>` 下 `B b(1.0)`→`B<int>`，`T=char` 负例 `constraints not satisfied`。另验证 constrained-parameter/requires 偏特化与类型包组合 `struct A<T*, Ts...>`：`int* p`→`B<int>`，`char* q`→`constraints not satisfied [T=char, Ts=<>]`。`tests/clangd/cpp23-frontend.js` 82 项探针通过。

## 0.10.60 的主模板基类约束传播与非类型参数包返回

主模板基类的关联约束（requires-clause / constrained-parameter）现与偏特化一样，经参数映射后并入继承构造 guide，避免生成无约束 guide；负例诊断直接显示 `constraints not satisfied` 作用于 guide 候选。另新增 AST 断言验证显式返回非类型参数包 `A<double> -> A<Ns...>` 生成 `auto (double) -> B<Ns...>` 并实例化 `B<>`。`tests/clangd/cpp23-frontend.js` 76 项探针通过。

## 0.10.60 的模板模板参数包偏特化基类

偏特化基类模式统一支持模板模板参数与参数包（`Template`/`TemplateExpansion`）：`A<TT, TTs...>` 模式中参数映射到派生 `B<TT, TTs...>` 参数；`template<template<class> class... TTs> struct A { A(); }; template<template<class> class TT, template<class> class... TTs> struct A<TT, TTs...> { A(TT<int>, TTs<int>...); };` 派生 `B` 生成 `auto (TT<int>, TTs<int>...) -> B<TT, TTs...>`，实例化 `auto (X<int>, Y<int>) -> B<X, Y>`；`B b{42}` 与 `B b{X<int>{}, Y<int>{}}` 分别推导 `B<X>`、`B<X,Y>`。`tests/clangd/cpp23-frontend.js` 68 项探针通过。

## 0.10.60 的模板参数包偏特化基类

偏特化基类模式统一现支持类型模板参数包：偏特化模式中的 `Ts...` 展开与 using 限定符中的派生参数包统一映射，并按包实参数量转换继承构造函数。`template<class... Ts> struct A { A(Ts...); }; template<class T, class... Ts> struct A<T*, Ts...> { A(T*, Ts...); };` 派生 `B<T, Ts...> : A<T*, Ts...>` 生成 `auto (T *, Ts...) -> B<T, Ts...>`，实例化 `auto (int *) -> B<int>`；`B b{p}` → `B<int>`，`B b{p,2,3.0}` → `B<int,int,double>`。`tests/clangd/cpp23-frontend.js` 66 项探针通过。

## 0.10.60 的非类型偏特化模式与约束

偏特化基类模式统一新增非类型模板参数：接受非参数包/无默认值的 `NonTypeTemplateParmDecl`，并对表达式实参递归匹配整数常量、参数引用、一元/二元运算。`template<int N> requires (N > 0) struct A<N> { A(int); };` 派生 `B<N=1> : A<N>` 生成 `auto (int) -> B<N> requires (N > 0)`，实例化 `B<>`（`B<1>`）；`N=-1` 负例因约束不满足安全拒绝。`tests/clangd/cpp23-frontend.js` 64 项探针通过。

## 0.10.60 的返回模板模板参数包变换

显式 guides 返回 specialization 的 `TemplateExpansion` 实参现已按 guide→derived 参数映射重写为派生模板模板参数包，保留展开数量与 defaulted 标记。`template<template<class> class... TTs> A(double) -> A<TTs...>;` 派生 `B<TTs...> : A<TTs...>` 生成 `auto (double) -> B<TTs...>` 并实例化 `auto (double) -> B<>`。另验证 constrained-parameter 偏特化 `template<Big T> struct A<T*>`：`Big<int>` 推导 `B<int>`，`Big<char>` 拒绝。`tests/clangd/cpp23-frontend.js` 62 项探针通过（新增 AST 断言）。

## 0.10.60 的偏特化基类约束重映射

偏特化基类 `A<T*>` 的关联约束（`requires Big<T>` 与 constrained parameters）在继承构造时经 `ExtractTypeForDeductionGuide` 映射到派生 guide 模板参数并合并到 trailing requires。正例 `Big<int>` 下 `int* p; B b{p}` → `B<int>`；反例 `Big<char>` 不满足时诊断为 `constraints not satisfied`，不再错误生成无约束 guide。`tests/clangd/cpp23-frontend.js` 59 项探针通过。

## 0.10.60 的偏特化模式扩展

偏特化基类模式统一新增嵌套模板特化与 cv 限定符匹配：`A<Wrap<T>>` 派生 `B<T> : A<Wrap<T>>` 时 `B b{42}` 推导为 `B<int>`；`A<const T*>` 派生 `B<T> : A<const T*>` 时 `const int* p; B b{p}` 推导为 `B<int>`。`tests/clangd/cpp23-frontend.js` 57 项探针通过；完整 C++23 前端仍未完成。

## 0.10.60 的偏特化基类继承构造

P2582R1 安全子集支持偏特化基类继承构造：解析 `A<T*>` 偏特化并用指针/引用/具体类型模式统一（unify）匹配 using 限定符中的模板实参，建立偏特化参数到派生参数的映射后转换其构造函数。`template<class T> struct A { A(T); }; template<class T> struct A<T*> { A(T*); }; template<class T> struct B : A<T*> { using A<T*>::A; }; int* p; B b{p};` 生成 `auto (T *) -> B<T>` 并推导为 `B<int>`；`tests/clangd/cpp23-frontend.js` 55 项探针通过。复杂偏特化模式/约束/参数包仍安全跳过；完整 C++23 前端仍未完成。

## 0.10.60 的调用处引用补全

实测 clangd 在调用处直接查询 References/Usages 仅返回当前调用点自身（如 `main.cpp:48`）。0.10.60 在结果不超过 1 条时解析定义位置并重查同一操作，再合并去重；调用处 References 可得到接口声明（`entry.ixx:5`）与调用处（`main.cpp:48`），Usages 仍只列出调用点。`tests/clangd/editor.js` 引用/provider 回归通过。

## 0.10.47 的模块实现跳转修复

实测实际 `mkvoc/code` 工程：本地函数 F12 到 `main.cpp:13/17` 正常；模块导出函数调用处 `voc_cli_main` / `run_realtime_check` / `run_desktop` 的 clangd definition/declaration 仅到各自 `.ixx` 声明，implementation 为空；entry.cpp 实现处 references 与 main.cpp:48 usages 正常列出调用处。

优化：`nativeNavigation.js` 新增模块接口→实现回退，仅在 definition 结果为模块接口声明或 implementation 为空/接口时，按光标符号名在拥有该接口的 CMake target 源文件中查找真实 `.cpp` 定义（文件文本按 mtime 缓存）。调用处/接口声明现在 F12/Ctrl+Click/转到定义/转到实现均到 `.cpp` 定义；转到声明保持 `.ixx`；无 `.cpp` 定义的内联函数保持原结果。验证：`tests/clangd/moduleImplementation.js`（合成接口/实现/调用处/try 函数/内联/目标边界）、`tests/clangd/editor.js` 通过，实际工程探针 `voc_cli_main → entry.cpp:100`、`run_realtime_check → startup_hooks.cpp:14`、`run_desktop → application.cpp:24`。

## 0.10.46 的 C++23 前端进展

P2582R1 安全子集实现继承显式 guides 的返回 specialization 类型变换：对返回模板实参调用 `ExtractTypeForDeductionGuide` 按 guide→derived 参数映射重写，再构造 `B<...>` 返回类型。`template<class T> A(int*); template<class T> A(T*) -> A<T*>;` 派生 `B<T> : A<T>` 生成 `auto (T *) -> B<T *>`，`B b{p}` 推导为 `B<int *>`；另验证非类型表达式返回 `A<N+1>` → `auto(double)->B<N+1>`（`B b(1.0)` → `B<1>`）及返回模板参数包 `A<Ts...>` → `auto(double)->B<Ts...>`（`B b(1.0)` → `B<>`）。原有重排/默认值/组合探针保持通过。`tests/clangd/cpp23-frontend.js` 53 项探针通过；完整 C++23 前端仍未完成。

## 0.10.46：不沿用旧缓存，仅用工程自己的 `.kwon`

按要求移除旧缓存迁移/并入逻辑：插件只使用每个工程根目录自己的 `.kwon`，不读取或迁移 `<构建目录>/.cache/clangd`。`%USERPROFILE%/Desktop/mkvoc/code` 的新旧缓存已清理（旧 `<build>/.cache/clangd` 36,671 文件约 20.07 GB；新 `.kwon` 5,540 文件约 2.59 GB；旧插件 clangd 进程为释放缓存锁已停止），后续在 `.kwon` 中重新生成。

交付：正式扩展 **0.10.46** [kwon-cpp-ifc-0.10.46.vsix](../build/mkvoc_type_probe/vscode/kwon-cpp-ifc-0.10.46.vsix) SHA-256 `01308a37506bb5fd4a70a4c13643fd17e8f400be6f07838788834913309fca09`；包内 `clangd.js` 已移除 `adoptLegacyCache` 且与开发目录一致；clangd 二进制/补丁仍为已验证的 `12d57b3d…` / `5fa587a2…`。

## 0.10.42 的插件缓存修复

插件与 clangd 的持久缓存和临时 PCH 统一迁到对应工程根目录的 `.kwon`：索引 `<工程>/.kwon/index`、模块 PCM `<工程>/.kwon/modules`、PCH 临时目录 `<工程>/.kwon/pch`；文件监视与源码发现跳过 `.kwon`，多根工作区各工程独立，不再写到构建目录 `.cache/clangd` 或用户全局缓存。

验证：`tests/clangd/index.js`（多项目 `.kwon/index` 分片、`.kwon/pch`、无旧 `.cache/clangd`）、`tests/clangd/editor.js`（扩展注册、缓存目录）、`tests/clangd/modules.js`（PCM 输出到 `.kwon/modules`）通过；官方 STL 回归 [results.json](../build/dev/native/p3/dev-stl-regression-T4IH9p/results.json) `complete=true`、0 failed，409 个 `.idx` 位于回归工程 `.kwon/index`；账本 [final-audit54/report.json](../build/dev/native/p3/iteration-20261217/final-audit54/report.json) 为 `108 passed / 25 failed`。

交付：补丁 [clangd-p3.patch](../third_party/patches/clangd-p3.patch) 579,954 字节 SHA-256 `1177a02d84724fc400df72f1933b151122b2b411b854c350cf5bc59e0c42373c`；正式扩展 **0.10.42** [kwon-cpp-ifc-0.10.42.vsix](../build/mkvoc_type_probe/vscode/kwon-cpp-ifc-0.10.42.vsix) SHA-256 `0a63f439d7b814eb513942f220c3089b499c0cc4f47d74b98c36c6b89f3a4d44`；包内 clangd SHA-256 `7c4a0301c9fa455e89e46dd38fb9e59d7397131167188a24aeeb1b625b155bc9`，与 dev clangd 一致。

## 0.10.41 的 C++23 前端进展

P2582R1 安全子集实现继承显式 guides 的返回 specialization 重排映射：`template<class T,class U> A(T,U) -> A<U,T>;` 派生 `B<T,U> : A<T,U>` 生成 `auto (T,U)->B<U,T>`，`B b{1,2.0}` 推导为 `B<double,int>`；返回类型不可由派生参数表达时仍安全跳过。`tests/clangd/cpp23-frontend.js` 49 项探针通过；完整 C++23 前端仍未完成。

## 0.10.40 的 C++23 前端进展

P2582R1 安全子集加固：为继承的基类显式 guides 增加返回类型安全校验，返回类型须命名基类模板且满足 identity/基类名序映射；`A(T,U)->A<U,T>` 这类重排返回 specialization 当前安全跳过，不再生成错误的 `auto(T,U)->B<T,U>`，而是保持未支持诊断。`tests/clangd/cpp23-frontend.js` 49 项探针通过；完整 C++23 前端仍未完成。

## 0.10.39 的 C++23 前端进展

P2582R1 安全子集修复显式基类 guides 继承时依赖默认模板参数未传入类型重写的问题：显式 guide 参数 `TT<T>`（`TT=X` 默认模板模板参数）与非类型依赖默认 `integral_constant<int,N>`（`N=sizeof(T)`）均正确生成派生 guide 并参与推导。`tests/clangd/cpp23-frontend.js` 47 项探针通过；完整 C++23 前端仍未完成。

## 0.10.38 的 C++23 前端进展

P2582R1 安全子集支持模板模板参数的依赖型默认值代入与重排重写：`template<class T,template<class> class TT=X> A{A(T,TT<T>);}` 派生 `B<T>` 时 `B b{1,X<int>{}}` 推导为 `B<int>`；重排派生 `B<M=0,T=void>` 推导为 `B<0,int>`。`tests/clangd/cpp23-frontend.js` 43 项探针通过；完整 C++23 前端仍未完成。

## 0.10.37 的 C++23 前端进展

P2582R1 安全子集支持非类型模板参数的依赖型默认值代入与重排递归重写：`template<class T,int N=sizeof(T)> A{A(T,std::integral_constant<int,N>);}` 派生 `B<T>` 时 `B b{1,std::integral_constant<int,4>{}}` 推导为 `B<int>`；重排派生 `B<M=0,T=void>` 推导为 `B<0,int>`。`tests/clangd/cpp23-frontend.js` 41 项探针通过；完整 C++23 前端仍未完成。

## 0.10.36 的 C++23 前端进展

P2582R1 安全子集支持非类型模板参数包：识别 `PackExpansionExpr` 形式的非类型参数包实参并映射到派生参数包，`template<int... Ns> A{A(std::integral_constant<int,Ns>...);}` 的派生 `B b{integral_constant<int,1>{}, integral_constant<int,2>{}}` 推导为 `B<1,2>`。`tests/clangd/cpp23-frontend.js` 38 项探针通过；完整 C++23 前端仍未完成。

## 0.10.35 的 C++23 前端进展

P2582R1 安全子集修复重排映射下基类构造函数约束的参数重写：`A<T,N>{ A(T) requires (N > 0); }` 派生 `B<N=1,T=void> : A<T,N>` 时 `B b{42}` 推导为 `B<1,int>`，`N=0` 反例正确拒绝；并验证基类构造模板 + 外层参数重排。`tests/clangd/cpp23-frontend.js` 37 项探针通过；完整 C++23 前端仍未完成。

## 0.10.34 的 C++23 前端进展

P2582R1 安全子集支持重排映射下的依赖型基类默认模板参数递归重写：`A<T,U=T*>` 派生 `B<N=0,T=void> : A<T>` 时生成 `auto (T,T*)->B<N,T>`，`B b{1,p}` 推导为 `B<0,int>`。`tests/clangd/cpp23-frontend.js` 31 项探针通过；完整 C++23 前端仍未完成。

## 0.10.33 的 C++23 前端进展

P2582R1 安全子集支持 identity 映射下基类依赖型默认模板参数：`template<class T,class U=T*> A{A(T,U);}` + `B<T> : A<T>` 生成 `auto (T,T*)->B<T>`，`B b{1,p}` 推导为 `B<int>`。`tests/clangd/cpp23-frontend.js` 30 项探针通过；完整 C++23 前端仍未完成。

## 0.10.32 的 C++23 前端进展

P2582R1 安全子集支持基类显式 guides 包含模板模板参数：`B b{42}` 推导为 `B<X,void>`。`tests/clangd/cpp23-frontend.js` 25 项探针通过；完整 C++23 前端仍未完成。

## 0.10.31 的 C++23 前端进展

P2582R1 安全子集支持模板模板参数映射：`B<TT=X,T=void> : A<TT,T>` 时 `B b{42}` 推导为 `B<X,int>`。`tests/clangd/cpp23-frontend.js` 24 项探针通过；完整 C++23 前端仍未完成。

## 0.10.30 的 C++23 前端进展

P2582R1 安全子集支持参数包基类模板继承构造：解包 `PackExpansionType` 实参并映射模板参数包，`template<class... Ts> struct A { A(Ts...); };` + `B : A<Ts...>` 时 `B b{1,2}` 推导为 `B<int,int>`。`tests/clangd/cpp23-frontend.js` 23 项探针通过；完整 C++23 前端仍未完成。

## 0.10.29 的 C++23 前端进展

P2582R1 安全子集支持非类型模板参数重排映射：`template<class T,int N> A{A(T);}` 派生 `B<N=0,T=void> : A<T,N>` 时，`B b{42}` 推导为 `B<0,int>`。`tests/clangd/cpp23-frontend.js` 22 项探针通过；完整 C++23 前端仍未完成。

## 0.10.28 的 C++23 前端进展

P2582R1 安全子集支持基类显式 guides 模板参数列表包含 identity 非类型参数：`B b{42}` 推导为 `B<int,0>`。`tests/clangd/cpp23-frontend.js` 21 项探针通过；完整 C++23 前端仍未完成。

## 0.10.27 的 C++23 前端进展

P2582R1 安全子集支持 identity 位置的非类型模板参数映射：`template<class T,int N> A{A(T);}` + `B<T,N=0> : A<T,N>` 时 `B b{42}` 推导为 `B<int,0>`。`tests/clangd/cpp23-frontend.js` 20 项探针通过；完整 C++23 前端仍未完成。

## 0.10.26 的 C++23 前端进展

P2582R1 安全子集支持嵌套依赖基类模板的继承构造：`Outer<T>::template Base<T>` 通过限定符解析成员类模板并按基类模板深度重映射参数，`B b{42}` 推导为 `B<int>`。`tests/clangd/cpp23-frontend.js` 18 项探针通过；完整 C++23 前端仍未完成。

## 0.10.25 的 C++23 前端进展

P2582R1 安全子集修复显式 guide 与等价基类构造函数重复导致派生类 CTAD 歧义的问题；重排显式 guide 正例通过。`tests/clangd/cpp23-frontend.js` 16 项探针通过；完整 C++23 前端仍未完成。

## 0.10.24 的 C++23 前端进展

P2582R1 安全子集支持带 trailing requires-clause 的基类显式 deduction guides：约束随模板参数映射重写（`HasX<T>` → `HasX<U>`），`B b{X{}}` 正确推导为 `B<X,void>`。`tests/clangd/cpp23-frontend.js` 15 项探针通过；完整 C++23 前端仍未完成。

## 0.10.23 的 C++23 前端进展

P2582R1 安全子集支持继承基类显式 deduction guides：`A(int)` + `template<class T> A(T)->A<T>` 的 `using A<T>::A` 派生 `B` 生成 `auto (T)->B<T>`，`B b{42}` 推导为 `B<int>`。`tests/clangd/cpp23-frontend.js` 14 项探针通过；完整 C++23 前端仍未完成。

## 0.10.22 的 C++23 前端进展

P2582R1 安全子集支持基类额外非依赖默认模板参数代入继承构造参数类型：`PD<T> : PB<T>`（`PB<T,U=double>`）生成 `auto (T,double)->PD<T>`，`PD p{1,2.0}` 推导为 `PD<int>`；并验证依赖基类别名继承。`tests/clangd/cpp23-frontend.js` 12 项探针通过；完整 C++23 前端仍未完成。

## 0.10.21 的 C++23 前端进展

P2582R1 安全子集支持基类模板实参与派生模板参数的重排映射：`SD<T,U> : PB<U,T>` 继承 `PB<U,T>::PB` 时生成 `auto (U,T) -> SD<T,U>`，`SD s{1,2.0}` 正确推导为 `SD<double,int>`。`tests/clangd/cpp23-frontend.js` 11 项探针通过；完整 C++23 前端仍未完成。

## 0.10.20 的 C++23 前端进展

P2582R1 安全子集继续扩展：支持派生类额外默认模板参数（`D<T,U=double> : A<T>`，`D d{1}` → `D<int,double>`），并验证多直接基类继承构造与基类构造默认实参；`tests/clangd/cpp23-frontend.js` 11 项探针通过。完整 C++23 前端仍未完成。

## 0.10.19 的 C++23 前端进展

P2582R1 安全子集继续修正：派生类同时拥有自有构造函数和 `using Base<...>::Base` 继承构造时，也生成 inherited deduction guides；例如 `B(int)` 与继承的 `A(T)` 并存时 `B b{42}` 正确推导为 `B<int>`。完整 C++23 前端仍未完成。

## 0.10.18 的 C++23 前端安全加固

在 P2582R1 继承构造函数 CTAD 子集上增加基类默认模板参数保护，避免为 `using PB<T>::PB`（基类另有默认模板参数 U）生成引用未映射 U 的畸形 guide；该情形安全失败并纳入 `tests/clangd/cpp23-frontend.js` 回归。完整 C++23 前端仍未完成。

## 0.10.17 的 C++23 前端进展

包内 Clang 23.1.7 实现 P2582R1 继承构造函数 CTAD 的安全子集：直接基类且模板实参同序的 `using Base<...>::Base` 会从基类构造函数生成派生类隐式 deduction guide；正例、显式构造反例、交换参数限制与 AST 探针通过，官方 STL 回归与 133 账本保持稳定。完整 C++23 前端仍未完成（P1467R9、P2582 任意参数映射、P0533R9 等仍在矩阵中），详见 [前端矩阵](cpp23-frontend-matrix.md) 与 [进展报告](cpp23-frontend-report.md)。

## 0.10.16 的 STL 导航归因审计

包内 clangd 更新为审计后的 108 / 133 账本结果：回退 ADL `swap` 全局并集（12 条重新列为未决），修复限定符别名/模板前向声明泄漏（chrono、compare、numeric、variant）、接收者 const 不可行重载（array back）及派生名称隐藏（atomic fetch_add）等误报；官方定向回归 0 failed，review 由 260 降至 187，其中高置信 123、中置信模型扩展 56、低置信待核实 8。详见 [归因审计报告](stl-navigation-audit-20261217.md) 与 [迭代报告](stl-navigation-iteration-20261217.md)。

## 0.10.15 的 STL 导航

包内 clangd 更新到 120 / 133 账本结果：在受 `_Is_extents<_Extents>` 约束的模板参数上调用 `rank()` 时，读取模板原始声明文本识别该约束（`_STL_INTERNAL_STATIC_ASSERT` 默认被预处理为空），只保留 `std::extents::rank`，排除 `mdspan::rank` 等同名候选。约束过滤仅对 `rank` 生效，避免影响 `extents_type`、`layout_type`、`element_type` 等成员。官方定向回归无失败断言；详细证据见 [STL 导航迭代报告](stl-navigation-iteration-20261217.md)。

## 0.10.14 的模块导入导航

clangd 的符号定义查询不会把 `import mkui;` 中的模块名解析为接口声明，因此在模块名上按 F12 原本没有结果。0.10.14 在定义查询为空时，由扩展读取工程模块图 `targets.imports`：仅当当前文件到该模块名有唯一接口映射时，打开对应 `.cppm`/`.ixx` 并定位到 `module <name>` 声明；安装 SDK 接口优先映射到内容一致的本机源码，多目标歧义时不猜测。

## 0.10.13 的转到定义

F12 的 `kwon.cpp.goToDefinition` 去掉对 `editorHasDefinitionProvider` 上下文键的依赖；如果 `vscode.executeDefinitionProvider` 暂时返回空，命令直接调用同一工程 clangd 的 `definition` 查询并打开结果。输出面板 Kwon C++ 的 `[导航]` 行记录提供器返回数量、直接查询结果或失败原因。clangd 本体与 STL 账本结果不变（118/133）。

## 0.10.12 的 STL 导航

0.10.12 在 0.10.11 的 clangd 23.1.7 基础上继续完善纯源码 MSVC C++23 STL 头文件内的导航。新增处理依赖基类偏特化成员、分配器协议与默认分配器 trait、容器基类别名、numeric_limits 约束、锁类型、optional/variant、并行算法中间存储、flat 容器守卫、依赖 ADL swap、限定命名空间与限定静态继承成员。详细改动和证据见 [STL 导航迭代报告](stl-navigation-iteration-20261217.md)。

验证结果：133 处独立确认问题由 0 处修复至 118 处，剩余 15 类位置未通过；官方 3,134 点定向回归 `complete=true`、无失败断言和崩溃，258 处候选变化进入 review，尚未逐项裁定。未重跑 297,223 点全量 STL 扫描，未做 GUI 实测，也不表示整个 C++23/MSVC STL 已完全支持。

## 0.10.11 的原生导航

0.10.11 包含开发版 155 的导航改动。F12 发送 `textDocument/definition`，单独注册“转到声明”并发送 `textDocument/declaration`。“转到实现”继续使用 `textDocument/functionBody`。原生 `textDocument/implementation` 保留继承和覆盖关系查询。整窗背景还调整了资源管理器的固定目录、输出面板筛选框和下拉框。

插件保留 clangd 返回的声明和定义。类型和内联成员使用 Clang AST 中的 `getCanonicalDecl()` 和 `getDefinition()`，不在查询层互相覆盖。clangd 的索引可能将完整类型提升为首选声明。需要还原前向声明时，服务会按需解析 AST。对没有独立目标的头文件，索引只使用实际包含关系中声明一致的定义分片。显式 `using` 和被引入类型可以同时作为导航候选。

## 0.10.11 的原生模块

插件保留工程给出的模块接口和编译参数，包括 CMake 生成的标准库接口编译命令。需要从源码生成 PCM 的工程启动 [clangd 实验性模块支持](https://clangd.llvm.org/features#experimental-c20-modules-support)。已有 Clang 模块映射的工程继续使用原编译参数。

- 工程编译数据库接入 [ProjectModules](../third_party/llvm-project/clang-tools-extra/clangd/ProjectModules.cpp)。Clang 预处理并扫描 P1689 依赖。已知的 CMake 提供方按当前翻译单元的映射选取，再核对模块名。工程内共享扫描结果，收到文件变动通知后重新扫描。磁盘索引与旧源码视图分开存放。
- 前台解析与后台建库共用 [ModulesBuilder](../third_party/llvm-project/clang-tools-extra/clangd/ModulesBuilder.cpp)。保留原始导入、导出和私有片段，直接从模块接口构建 Clang PCM，复用工程根 `.kwon/modules`。不读取 MSVC IFC 的语义数据。缺少接口或构建失败时保留诊断，不再用头文件替代导入。
- 后台从 Clang 的 ASTReader 记录实际导入的接口及其摘要。每个接口保留自己的索引分片，反向依赖用于保存和重启后的增量更新。[模块用例](../tests/clangd/modules.js)检查原生 PCM、续行、可见性、宏隔离、大纲及跳转。[索引用例](../tests/clangd/index.js)检查隐式导入、保存和重启。

MSVC 命令仍有兼容处理。只在 MS 兼容模式且编译命令带有工程标记时启用特定语法恢复、嵌套初始化顺序和常量复制处理。特定零实参歧义仍有额外的候选过滤，过滤后重新调用 Clang 的 `BestViableFunction` 排序。其余编译命令沿用原生判断，源码中的同名宏不能开启该模式。模板 `auto*` 的辅助推断仍是启发式查询。

## 在编辑器中使用（0.10.10）

这个 VSIX 面向本机 Windows x64 的原版 VS Code。受信任的本地工程在扩展激活后按工作区文件夹启动后台索引。首次打开不用先点进源文件。F12 在调用处查声明，在已知声明和函数体之间可互跳。转到实现查具体函数体。右下角输出面板选择 **Kwon C++** 可以查看选择的清单、编译单元数、恢复的分片数、重解析数、失败记录和服务状态。

| 设置 | 行为 |
| --- | --- |
| `kwon.cpp.buildDirectory`、`configuration`、`target` | 选择编译数据库目录、配置和 CMake 目标。多份数据库时建议明确选择。支持绝对目录、相对工程根的路径和工作区文件夹变量 |

0.10.10 使用 `kwon.cpp.*` 配置。F12、转到实现、转到类型定义、引用、悬停、补全、大纲和语义着色共用工程 clangd。已移除导航后端与仅源码开关。只有手动查看文法树、构建分支或请求 MSVC 检查时才启动本机 Python。

## 大型模块文件打开和切换（0.10.10）

`pages_gsv.cpp` 首次打开时，旧版插件按 15 秒取消大纲、着色和跳转等请求。现场日志显示，单次生成前导就用了 19 到 28 秒，队列中有多次重复解析。一条大纲请求等到 57.55 秒时，clangd 才处理到先前已经取消的任务。

[插件客户端](../mkvoc_type_probe/vscode/clangd.js)现在让 VS Code 的取消令牌控制交互请求的生命周期。编辑器取消时向 clangd 发送 `$/cancelRequest`，服务退出时拒绝未完成的请求。初始化和未传令牌的脚本继续沿用原超时。打开或关闭未改动的其他文件仅同步打开状态。真实编辑、撤销草稿、文件系统变更仍会使相关结果过期。关闭后重新打开的文件即使版本号相同，也会拒收上一次的答复。

[脚本回归](../tests/clangd/editor.js)用模拟时钟检查等待 60 秒的请求、取消、标签页切换和草稿更新。[实际源码用例](../tests/clangd/pages.js)同时检查大纲、语义着色和 `apply_button_style` 的声明。补丁修复了提前取消和重复解析，首次解析大文件仍可能需要等待。

## 实现

- [工程选择](../mkvoc_type_probe/vscode/project.js)优先读取指定的 `compile_commands.json`，未指定时依次检查根目录、`build`、`out/build` 和后两者的直接子目录。同名配置优先使用当前工程的有效 File API 回执。按配置和输出中的 CMake 目标区分冲突命令。没有数据库时扫描源码和模块候选，跳过常见构建目录、缓存和其他工作区根，记录待确认头文件。扫描使用估计的 C17 或 C++23 参数。不会运行工程提供的构建脚本。