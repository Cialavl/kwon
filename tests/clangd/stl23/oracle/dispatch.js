'use strict';

module.exports = function dispatch(rule) {
    const mem = rule('xmemory');
    mem('destroy', [1107], [624,737], '1105 保留自定义销毁和非平凡元素，756 的两种分配器均可达');
    mem('_Allocate', [189,233,256], [135,'execution:293'], '普通分配器与并行算法分配器，未限制扩展策略', 'lower');
    mem('allocate', [2335], [992,'scoped_allocator:214','xpolymorphic_allocator.h:232'],
        '2307 至 2313 对默认分配器禁用 allocate_at_least。另有适配器与多态分配器', 'lower');
    const atom = rule('atomic');
    const direct = '756、861、966、1083 仅由 1、2、4、8 字节特化调用。16 字节的 1237 自行循环';
    atom('_Storage', [414], [770,875,980,1097], direct);
    atom('load', [416], [698,804,909,1014], direct);
    const view = rule('__msvc_string_view.hpp');
    view('compare', [705,712], [379,531], '标准字符比较实现，允许用户传入其他 traits', 'lower');
    view('eq', [881], [330,448,598], '标准字符相等比较，未穷举自定义 traits', 'lower');
    rule('xutility')('to_address', [732,744], ['xstring:358','vector:357'],
        '仅考察满足 730 的 pointer_traits，字符串和向量迭代器是两种实现，用户还可特化', 'lower');
    const facet = rule('xlocale');
    const why = 'use_facet 的字符转换、分类、货币、数字及时间区域设置。允许新增 facet';
    facet('id', [443], [760,1919,2730,2906,'xlocmon:275','xlocmon:602','xlocmon:891',
        'xlocnum:235','xlocnum:1166','xlocnum:1695','xloctime:652','xloctime:931','xloctime:1077'], why, 'lower');
    facet('_Getcat', [449], [681,1931,2753,2918,'xlocmon:251','xlocmon:331','xlocmon:643',
        'xlocnum:132','xlocnum:255','xlocnum:1207','xloctime:217','xloctime:873','xloctime:1013'], why, 'lower');
    for (const [name, use, normal, standard] of [
        ['propagate_on_container_copy_assignment',1080,570,667],
        ['propagate_on_container_move_assignment',1087,571,668],
        ['propagate_on_container_swap',1094,572,669],
        ['is_always_equal',2296,573,670],
    ]) mem(name, [use], [normal,standard], 'allocator_traits 在 756 按默认与自定义分配器选取两个基类');

    const tr = rule('type_traits');
    const invoker = '1767 至 1787 对普通函数对象、成员函数指针及成员数据指针分派，成员各有对象、引用包装和指针三种形式';
    tr('_Call', [1799,1917,1923], [1696,1707,1718,1729,1740,1749,1758], invoker);
    tr('_Strategy', [1801], [1693,1704,1715,1726,1737,1746,1755], invoker);
    rule('format')('_Parse_context', [1154,1159], [2824,2852], '编译期检查器及运行期处理器各有独立的解析上下文');

    const chars = rule('charconv');
    for (const [name, uses, single, dbl] of [
        ['_Mantissa_bits',[1188,1275,1383,1533],2546,2569],
        ['_Maximum_binary_exponent',[1191,1248],2548,2571],
        ['_Minimum_binary_exponent',[1201,1207],2549,2572],
        ['_Exponent_bias',[1160,2052,2056,2271,2274],2550,2573],
        ['_Sign_shift',[1014,1026,1158],2551,2574],
        ['_Exponent_shift',[1161,2030,2264],2552,2575],
        ['_Normal_mantissa_mask',[1248,1538],2557,2580],
        ['_Denormal_mantissa_mask',[2029,2263,2548],2558,2581],
        ['_Special_nan_mantissa_mask',[1926,2553,2558],2559,2582],
        ['_Shifted_sign_mask',[1922,2530,2539],2560,2583],
        ['_Shifted_exponent_mask',[1028,1919,2543],2561,2584],
    ]) chars(name, uses, ['type_traits:'+single,'type_traits:'+dbl],
        '模板按 float、double 选择 _Floating_type_traits，2591 的 long double 继承 double');
    for (const [name, use, single, dbl] of [
        ['_Max_special_P',2411,85,96], ['_Special_X_table',2412,87,98],
        ['_Ordinary_X_table',2415,91,102], ['_Max_P',2416,89,100],
    ]) chars(name, [use], ['xcharconv_tables.h:'+single,'xcharconv_tables.h:'+dbl],
        '2406 的 _General_precision_tables_2 仅有 float 和 double 两张表');
    const floatBits = 'type_traits 2545 与 2568 的两组位字段。2591 继承 double';
    tr('_Shifted_sign_mask', [2608], [2560,2583], floatBits);
    tr('_Shifted_exponent_mask', [2619,2625], [2561,2584], floatBits);
    const cx = rule('complex');
    cx('_Shifted_exponent_mask', [68,74], ['type_traits:2561','type_traits:2584'], floatBits);
    cx('_Special_nan_mantissa_mask', [68], ['type_traits:2559','type_traits:2582'], floatBits);
    cx('max', [266], ['limits:871','limits:921','limits:971'], '259 限定浮点，numeric_limits 有三个独立特化');
    cx('epsilon', [274], ['limits:879','limits:929','limits:979'], '259 限定浮点，long double 自行定义 epsilon');

    const chrono = rule('chrono');
    chrono('_Err', [1792,1794], ['__msvc_tzdb.hpp:42','__msvc_tzdb.hpp:55','__msvc_tzdb.hpp:60'],
        '1876、2112、2159 传入的三个函数分别返回系统、当前和全部时区信息');
    chrono('name', [2121,2122], [1814,2087], '2131 至 2144 分别传递 time_zone 和 time_zone_link 的向量');
    chrono('begin', [2121], ['vector:1852'], '2118 的 const 向量，元素须提供 name()，排除 bool');
    chrono('end', [2121,2122], ['vector:1862'], '2118 的 const 向量，元素须提供 name()，排除 bool');

    const fmt = rule('format');
    const codec = '770 和 866 的 _Fmt_codec 分别处理 char 和 wchar_t';
    fmt('_Units_in_next_character', [914], [804,873], codec);
    fmt('_Find_encoded', [1190,1193], [781,868], codec);
    fmt('_Decode', [2659], [831,882], codec);
    fmt('_On_auto_id', [650], [968,984,1001], '参数、宽度和精度的自动编号回调', 'lower');
    fmt('_On_manual_id', [673], [971,987,1005], '参数、宽度和精度的显式编号回调', 'lower');
    fmt('_On_fill', [944], [1234,3183,3461,'chrono:4798'], '普通、范围、元组和时间格式处理器', 'lower');
    fmt('_On_align', [949], [1230,3179,3457,'chrono:4793'], '普通、范围、元组和时间格式处理器', 'lower');
    fmt('_On_width', [1019], [1256,3193,3475,'chrono:4808'], '普通、范围、元组和时间格式处理器', 'lower');
    fmt('_On_precision', [1046], [1488,'chrono:4812'], '校验器及时间处理器，1490 再转发给基类', 'lower');
    for (const [name, sites, a, b, time] of [
        ['_Alignment',[1835],114,404,4776], ['_Width',[1841,1844,1847,1850,1851],111,402,4772],
        ['_Fill',[1859],121,407,4780], ['_Fill_length',[1859],119,405,4777],
    ]) fmt(name, sites, ['__msvc_formatter.hpp:'+a,'__msvc_formatter.hpp:'+b,'chrono:'+time],
        '显式 _Specs 成员，至少有两类格式说明和时间说明', 'lower', /_Specs\.$/);

    const category = '按连续性和 volatile 分流，连续分支还区分普通元素与指针元素。哨兵不满足时走 5134 的否定分支';
    for (const [name, uses] of [
        ['xutility',[5111,5143,5284,5348,5416,5450,5493]],
        ['algorithm',[1937,2084,2138]], ['vector',[1451]],
    ]) rule(name)('_Bitcopy_assignable', uses, ['xutility:4932','xutility:4941','xutility:4948'], category);
    for (const [name, uses] of [
        ['memory',[96,146,195,297,357]],
        ['xmemory',[1686,1813,1904,1946,1971,2010]],
    ]) rule(name)('_Bitcopy_constructible', uses, ['xutility:4929','xutility:4938','xutility:4947'], category);
    // Raw pointer comparisons involve an additional question about which
    // cv-qualified element types may reach their enclosing predicate.
};
