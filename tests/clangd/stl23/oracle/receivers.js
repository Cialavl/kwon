'use strict';

module.exports = function receivers(rule) {
    const view = rule('ranges');
    const chunk = '5489 的输入范围使用共享游标。5740 的前向范围偏特化另有迭代器';
    view('_Range', [5509,5543,5559,5607,5612,5644,5662,5671], [5491], chunk, 'exact', /_Parent->$/, [5742]);
    view('_Count', [5616,5663,5672], [5492], chunk, 'exact', /_Parent->$/, [5743]);
    function invoke(site, uses, why) {
        rule(site)('invoke', uses, ['type_traits:1796'], why, 'exact', /_STD $/, ['type_traits:1790']);
    }
    invoke('ranges', [7756,7757,7762,7764], 'zip_transform_view 在 7159 要求至少一个视图，内部解包迭代器');
    invoke('ranges', [8428,8448,8501], 'adjacent_transform_view 在 7977 要求 _Nx 大于零');
    invoke('functional', [701,702], 'mem_fn 调用成员指针必须提供对象');
    const ptr = rule('memory');
    ptr('release', [3420,3448], [3504], '同型单对象 unique_ptr 的移动构造与赋值', 'exact', /_Right\.$/, [3646]);
    ptr('_Mypair', [3449,3455,3456], [3522], '单对象 unique_ptr 的同型右操作数', 'exact', /_Right\.$/, [3665]);
    ptr('get', [1912,1949], [1331], 'shared_ptr 继承 _Ptr_base 的 get，1787 只是引入成员');
    ptr('_Set_ptr_rep_and_enable_shared', [2946], [1886], 'addressof 返回对象指针，不是 nullptr_t', 'exact', null, [1896]);
    const vec = rule('vector');
    vec('size', [2275], [1920,3206], '比较的两侧都是 const vector，2279 之前 bool 与其他元素均能到达');
    vec('_Unchecked_begin', [2283], [1903], '2279 已单独处理 bool，else 仅剩普通 const 向量', 'exact', null, [3154]);
    vec('_Unchecked_end', [2283], [1911], '2279 已单独处理 bool，else 仅剩普通 const 向量', 'exact', null, [3162]);
    vec('vector', [2434,3637,3638,3641], [2912], '显式 bool 实参，459 的主模板不能代替偏特化定义');
    rule('complex')('_Fmp_t', [103,124,134,135,141,142,244,245,246,284], [85],
        '精度固定为 2，82 的主模板仅有前向声明');
    rule('utility')('tuple', [700], ['tuple:223'], '空元组特化，164 仅声明主模板');
    rule('utility')('tuple', [705,708,712], ['tuple:307:7'], '至少含 _This，164 仅声明主模板');
    rule('ppltasks.h')('_RunAllParam', [6235], [6069], '显式 vector 实参，选用 vector 偏特化');

    const exp = rule('expected');
    exp('_Has_value', [248,266,419,423,429,446,450,456,559,597,598,1151,1153,1163,1173], [1212],
        '主模板内的同型对象，或 1148、1161、1171 的左操作数，排除 void 偏特化',
        'exact', /_(?:Other|Left)\.$/, [1931]);
    exp('swap', [599,612], [551], '同型 expected 主模板的成员交换', 'exact', null, [1428]);
    const future = rule('future');
    future('swap', [1065], [1077], '1052 的 promise 值类型版本', 'exact', null, [1139,1193]);
    future('_MyPromise', [1078], [1113], '1052 的 promise 值类型版本', 'exact', /_Other\.$/, [1167,1221]);
    future('swap', [1127], [1139], '1117 的 promise 左值引用偏特化', 'exact', null, [1077,1193]);
    future('_MyPromise', [1140], [1167], '1117 的 promise 左值引用偏特化', 'exact', /_Other\.$/, [1113,1221]);
    rule('array')('_Elems', [428], [564], '427 在非空 array 主模板内部，_Other 为同型对象', 'exact', /_Other\.$/);
    rule('coroutine')('_Ptr', [108,123], [156], '107 和 122 的 _Result 是注入类名所指的当前特化',
        'exact', null, [96,231]);
    rule('__msvc_chrono.hpp')('rep', [488], [114], '481 要求目标类型为 duration');
    const atomic = rule('pplinterface.h');
    const sizes = 'atomic<T> 按普通存储和 1、2、4、8 字节分派，1102 的 16 字节版本只接受引用';
    atomic('compare_exchange_strong', [252], [565,719,825,930,1046].map(n => 'atomic:'+n), sizes, 'lower');
    atomic('exchange', [259], [556,711,817,922,1028].map(n => 'atomic:'+n), sizes, 'lower');
    const strings = rule('__msvc_string_view.hpp');
    strings('compare', [1991], [1705], '1990 的 _Rhs 是 basic_string_view，非字符指针', 'exact', null, [1720]);
    for (const [file, use] of [['xstring',3349],['xlocinfo',141]])
        rule(file)('length', [use], [293,401,541].map(n => '__msvc_string_view.hpp:'+n),
            '已列普通、宽、窄字符的三类 length 实现，具体可达性依赖字符和 traits', 'model');
    rule('format')('_Position', [2605], [2504,2556],
        '2562 按字符及 _MSVC_EXECUTION_CHARACTER_SET 选择迭代器。65001 分支见 698', 'context');
    rule('format')('_Out', [2999], ['__msvc_ranges_tuple_formatter.hpp:862','__msvc_ranges_tuple_formatter.hpp:880'],
        '2996 按输出迭代器实例化缓冲区，同型字符指针选 873 偏特化');
    for (const [file, sites] of Object.entries({
        memory:[1198,1228,1262], functional:[852,856,930,1012,1157,1161,1339],
        any:[249,251,262,290,291], typeindex:[27,76],
    })) rule(file)('type_info', sites, ['vcruntime_typeinfo.h:74'], '全局类定义，137 的 using 只把类名引入 std');
    for (const [file, use] of [['xlocinfo',300],['xlocmon',111],['xlocnum',152]])
        rule(file)('lconv', [use], ['locale.h:34'], '区域设置结构体，clocale 21 将其引入 std');

    const disabled = '常规配置不生成断言表达式，仅记录启用内部检查时的词法目标';
    rule('charconv')('size', [35,262], ['xutility:2306'], disabled + '。33 和 249 是原生数组', 'optional');
    for (const [file, cv, vol] of [['atomic',[1594,1816],[1595,1817]],['__msvc_ranges_to.hpp',[1162],[1163]]]) {
        rule(file)('is_const_v', cv, ['type_traits:577'], disabled + '。断言要求不带 const', 'optional');
        rule(file)('is_volatile_v', vol, ['type_traits:587'], disabled + '。断言要求不带 volatile', 'optional');
    }
    rule('generator')('is_reference_v', [260], ['type_traits:279','type_traits:283','type_traits:286'],
        disabled + '。250 的 _Yield_t 允许两种引用', 'optional');
};
