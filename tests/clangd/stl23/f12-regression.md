# MSVC STL 的 F12 问题回归

在仓库根目录运行 `node tests/clangd/stlRegression.js`。脚本读取 `build/mkvoc_type_probe/stdlib-f12/native/manifest.json` 提供的工具链目录和头文件路径，复用 [dev 隔离配置](../dev.js)。使用固定的 MSVC 14.52.37025 和 Windows SDK 10.0.26100.0 头文件。文件哈希或源词不匹配时停止，避免旧坐标在另一套头文件上产生误报。

## 顺序与判定

脚本只启动一个 dev clangd。沿用全量聚合头文件、编译选项和 F12 适配器。先按文件回放 [清单](f12-regression.json) 的 issue 和 watch，再回放 guard。第一批完成后即使仍有已知错误，也会继续检查已修复位置，最后统一报告。

| 分组 | 首次登记 | 如何判断 |
|---|---:|---|
| issue | 106 | 由 Clang 绑定、限定名或宏条件确认的错误候选和实例遗漏。检查 required 和 forbidden。 |
| watch | 2842 | 2544 处证据不足，237 处依赖上下文，60 处接收对象待查，1 处代码未激活。已核实项由独立证据确定必需和禁止的候选。其余位置在结果未变时保持 pending，结果变化时进入 review，全部非自身落点丢失时直接失败。 |
| guard | 186 | 已修复的历史问题。另有 7 处在扩展实例中发现新缺口，其已通过的断言也合并到 issue，避免同一位置重复计数。 |

`at` 和候选使用从 1 开始的文件、行和列。按文件的实际路径比较，排除包含查询位置本身的返回区间。每个 id 只计一次。保留原始 `history`，`current` 仅记录观察值。两者都不能替代独立的正确性证据。对 issue 和 guard，新出现且未经确认的额外候选也进入 review。

每次在 `build/dev/native/p3/dev-stl-regression-*` 下写入独立日志、进度和 results.json。看 complete、counts 和逐项的 missing、forbiddenHits、added、removed。退出码 1 表示存在断言失败或丢失跳转，2 表示仅有变化待复核，3 表示环境、输入或请求出错。退出码 0 仍可能有 pending，不代表全部候选都已确认。已知问题未修复时应显示失败，不要跳过或反向断言。

## 独立核对

带有 `verifiedBy` 的记录使用更严格的判定。`required` 中的目标必须全部出现，`forbidden` 中的目标不能出现。`anyOf` 用于内容已核对的等价宏定义，至少命中一个。即使物理位置没有变化，缺少必需目标仍算失败。出现未经证实的额外目标时保留 review。原始的 current、history 和分组均保留。

部分实例已有独立证据时，在 watch 中用 partial 标注，并记录已证实的必需目标。若其中任何位置消失，直接报错。全部命中后仍按原规则标为 pending 或 review，直到其他候选也得到核实。

| 依据 | 实际检查 |
|---|---|
| instance、object | 原调用的实例绑定或对象限定符与声明签名 |
| compressed_pair、optional、flat、associative | 空与有状态的对象、存储特化、底层容器限制、继承的插入重载 |
| atomic_volatile、atomic_storage、atomic_field | volatile 限定、原子对象位宽与内存序参数、已解析字段 |
| policy | 公共模板的默认错误策略和自由函数实际传入的策略 |
| namespace、macro、macro_equivalent | 命名空间的规范标识、当前预处理绑定、等价替换记号 |
| traits、facet、complex、execution、allocator、pointer | 同一操作在不同字符、区域设置、数值、执行策略或分配器上的代表性声明 |

[最小使用示例](f12-usage.cpp)按 C++23、/MT、/EHsc、/permissive- 和 UTF-8 解析。只用于检查模板实际绑定，无需链接执行。检查时把使用点的实参、接收对象、特化和当前宏与声明匹配。代表性模型只能证明所覆盖的用法，不能推断所有用户自定义类型。参见 [dev 226 的核查记录](../../../build/dev/native/p3/stl-full/dev-work218/README.md)。

判定逻辑的定向检查可运行 `node --test tests/clangd/stlRegression.test.js`。检查必须命中的目标、禁止候选、等价定义和部分实例，不启动新的语言服务。

## 更新用例

- 修改解析或跳转时，同时检查触发问题的原始调用和相关用法。把修复前能复现的最小实例与头文件内实际 F12 坐标配对。已知问题的定位示例见[第一批核查记录](../../../build/dev/native/p3/stl-full/dev-round44-216/README.md)。
- 核对对象的 const、volatile、左值和右值。覆盖空与有状态的分配器或删除器、不同容器、原子存储宽度及断言宏开关。检查已选声明是否属于正确的命名空间和基类。一个实例绑定到某个重载，并不足以排除其他实例合法的重载。
- 确认必需和禁止的目标后更新断言。保留首次登记的分组和执行顺序。对 watch 逐项取得证据后用 verifiedBy 记录依据，增加断言。禁止把一次运行的输出整体覆盖成正确答案。
- 全量扫描仍单独计分。定向回放的打开文件顺序与全量不同，宏和重复声明可能返回不同物理位置。保留这类变化供核查。
