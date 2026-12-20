'use strict';

// One-based MSVC 14.52.37025 source lines. Resolve columns only against the
// pinned declarations. A family covers every occurrence on the listed lines.
module.exports = function decisions(rule) {
    const ptr = rule('memory');
    ptr('reset', [3397, 3441, 3448], [3508], 'unique_ptr<T> 赋值，单对象版本');
    ptr('reset', [3566, 3602], [3601, 3651], '数组的 pointer 由删除器决定，nullptr_t 时非模板优先，普通指针走模板');
    ptr('reset', [3588], [3651], '3576 要求转换的双方都使用原生指针');
    ptr('reset', [3597], [3601], '数组空赋值，调用带默认参数的 nullptr_t 版本');
    ptr('reset', [4378], [3508, 3651], '指针概念检查，int* 加空参数包，单对象和数组', 'lower');
    ptr('reset', [4391, 4392], [3508, 3601, 1759, 3259],
        '无参清空。单对象、数组、shared_ptr、继承 weak_ptr::reset 的适配器', 'lower');
    ptr('reset', [4410], [3508, 3651, 1775, 1783],
        'out_ptr_t 写回。unique_ptr 单对象和数组，shared_ptr 必传删除器，可附加分配器', 'lower');
    ptr('reset', [4494], [3508, 3651],
        'inout_ptr_t 先 release 再回写指针。4455 排除 shared_ptr', 'lower');
    ptr('get', [4466], [3496, 3638], 'inout_ptr_t 仅以 unique_ptr<int> 和 unique_ptr<int[]> 为模型', 'model');

    rule('optional')('reset', [246,358,387,401,410,418,444], [118,178],
        '按元素析构是否平凡选择 _Optional_destruct_base，两个基类分别定义 reset');

    // _WhenAllImpl<vector<T>> explicitly allocates the vector partial specialization.
    const task = rule('ppltasks.h');
    for (const [name, sites, target] of [
        ['_M_completed', [6241, 6274], 6085], ['_M_numTasks', [6246], 6088],
        ['_M_vector', [6248, 6289], 6086], ['_Resize', [6258, 6268], 6075],
    ]) task(name, sites, [target], '6235 的 _PParam 指向 6069 的向量偏特化');
    task('_GetImpl', [3934, 3935, 3939], [3432, 4322],
        '3931 的 _ContinuationTask，返回值非 void 和 void 两条路径', 'exact', /_ContinuationTask\.$/);
    task('_AsyncKind', [3938], [350, 365], '非 WinRT，普通返回值与 void 特化');

    const v = rule('variant');
    v('_Storage', [684, 708, 715, 719, 724, 788, 794, 1007, 1081, 1084, 1111, 1116, 1136, 1138, 1144, 1171, 1256],
        [741], '可变左值，含具名右值引用 _That、_Self、*this 和非 const 指针解引用');
    v('_Storage', [822, 836, 1191, 1262, 1313, 1323, 1336, 1349, 1362, 1375, 1394, 1679],
        [744], 'const 左值，包括比较的左右两侧及哈希');
    v('_Storage', [830, 842, 1181], [747], 'move 后为可变右值');
    v('_Storage', [1201], [750], 'move 保留 const，选 const&&');
    v('_Storage', [1415, 1430, 1435], [741, 744, 747, 750], '访问分派保留 variant 实参的四种 cv/ref 组合');
    v('_Get', [489, 491, 493, 495, 497, 499, 501, 503], [364, 367, 370, 373, 413, 416, 419, 422],
        '原始存储与尾部均可取两种析构策略，分别覆盖四种 cv/ref，当前未启用 CLR');
    v('_Tail', [491, 493, 495, 497, 499, 501, 503, 506, 509, 512, 513, 516, 517, 518, 519],
        [349, 384], '341 按当前剩余元素能否平凡析构选择存储，每一层都有两种可能');
    v('swap', [1092], ['utility:140', 'xstring:3303', 'tuple:1020', 'vector:2406'],
        '非数组备选项。普通值和 string、tuple、vector 的 ADL，排除数组引用重载', 'lower', null, ['utility:115']);

    const str = rule('xstring');
    str('append', [1400, 1408], [1568], 'initializer_list.begin() 是 const Elem*，第二参数是长度');
    str('append', [1513, 3377], [1532], '实参为同类型 basic_string');
    str('append', [1519], [1532, 1545], '664 接受视图及显式指定的 basic_string，不接受字符指针',
        'lower', null, [1574]);
    str('append', [1555], [1545], 'substr 返回已转换视图');
    str('append', [1524, 3408], [1574], '单个以空字符结尾的字符指针');
    str('append', [2321], [1578], 'resize 扩容传个数和字符');
    str('replace', [1429, 2022], [1943], 'offset、长度、字符指针、指针长度');
    str('replace', [1997], [1913], 'offset、长度和字符串引用');
    str('replace', [2010], [1913, 1928], '664 接受视图和显式指定的 basic_string，排除指针版本',
        'lower', null, [1949]);
    str('replace', [1939], [1928], 'offset、长度和 substr 返回的视图');
    str('replace', [2033], [1949], 'offset、长度和以空字符结尾的指针');
    str('replace', [2044], [1954], 'offset、长度、个数和字符');
    const buf = rule('xlocbuf');
    buf('append', [83, 154, 378, 391, 446, 459], ['xstring:1578'], '缓冲区以指定个数的零值字符扩容');
    buf('append', [389, 457], ['xstring:1568'], '输出区的起始指针和已转换字符数');
    const out = rule('__msvc_ostream.hpp');
    for (const [sites, dest, type] of [
        [[210], 1237, 'bool'], [[236, 289, 326], 1242, 'long'],
        [[262, 307, 344], 1247, 'unsigned long'], [[362], 1252, 'long long'],
        [[380], 1257, 'unsigned long long'], [[398, 416], 1262, 'double'],
        [[434], 1267, 'long double'], [[452], 1272, 'const void*'],
    ]) out('put', sites, ['xlocnum:' + dest], 'num_put 最后实参经提升或显式转换为 ' + type);

    const exe = rule('execution');
    exe('_Get_result', [1808, 1826], [400], '1798 和 1816 显式选择最小值原子存储');
    exe('_Get_result', [1845], [450], '1836 显式选择最小值分块存储');
    exe('_Get_result', [1923, 1968], [1807, 1825, 1844], 'mismatch 传两个起始位置，两个原子分支及分块分支');
    exe('_Get_result', [1590], [422, 450], '反向 find_end，1518 按随机访问与原子可用性选择');
    exe('_Get_result', [1604], [484], '正向 find_end 的迭代器不满足双向，不能满足 390 的随机访问约束');
    exe('_Get_result', [1364, 1702, 2211, 2310, 3114, 3340], [400, 450],
        '1311 的 _Parallel_find_results 只选最小值，按迭代器选择原子存储或分块存储');
    exe('_Complete', [1326, 1654, 1869, 2119, 2240, 3066, 3293], [404, 454],
        '首个匹配和 mismatch 两种存储策略均不选最大值');
    // Each pair is a _Process_chunk and the _Team field on the same work type.
    // adjacent_difference enters _Run_available_chunked_work directly at 5177.
    const chunks = [
        [1096,1085], [1210,1203], [1325,1316], [1453,1440], [1529,1516], [1653,1644],
        [1868,1855], [1998,1988], [2118,2103], [2239,2225], [2337,2325], [2414,2400],
        [2548,2535], [2917,2904], [3065,3053], [3175,3162], [3292,3282], [3508,3495],
        [3815,3795], [4460,4445], [4602,4589], [4805,4788], [4949,4934],
    ];
    exe('_Process_chunk', [254], [...chunks.map(([fn]) => fn), 5110],
        '静态分区工作入口，含正反向 find_end 和单独进入的 adjacent_difference', 'lower');
    exe('_Team', [263], chunks.map(([, team]) => team),
        '经 _Run_chunked_parallel_work 提交到线程池的相应工作对象', 'lower');

    const fmt = rule('format');
    fmt('_On_text', [96], [2830, 2859], '格式化协议的两个标准处理器', 'lower');
    fmt('_On_replacement_field', [97], [2831, 2863], '格式化协议的两个标准处理器', 'lower');
    fmt('_On_format_specs', [98], [2835, 2873], '格式化协议的两个标准处理器', 'lower');
    fmt('_On_replacement_field', [1154, 1167], [2831, 2863], '解析替换字段，编译期检查器和运行期处理器');
    fmt('_On_text', [1157, 1198, 1208], [2830, 2859], '文本及转义花括号的两种处理器');
    fmt('_On_format_specs', [1169], [2835, 2873], '解析格式说明的两种处理器');
    fmt('_Fmt_write', [2794], [2132, 2138, 2163, 2185, 2427, 2463, 2727],
        '四实参，按整数、布尔、字符、浮点、指针、字符串和视图分派', 'lower');
    const lock = rule('mutex');
    lock('lock', [269], [51, 635, 695, 'shared_mutex:35', 'shared_mutex:79'], '六种标准互斥量，递归锁继承 lock', 'lower');
    lock('try_lock', [277], [65, 111, 644, 718, 'shared_mutex:39', 'shared_mutex:91'], '递归锁重写 try_lock', 'lower');
    lock('unlock', [287], [70, 654, 740, 'shared_mutex:43', 'shared_mutex:131'], '六种标准互斥量，递归锁继承 unlock', 'lower');
};
