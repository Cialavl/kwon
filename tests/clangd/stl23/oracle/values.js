'use strict';

// Keep overloads and same-spelled members separate by the type of the receiver.
module.exports = function values(rule) {
    const val = rule('valarray');
    val('size', [113,117], ['initializer_list:50'], '形参类型是 initializer_list<T>');
    val('begin', [113,117], ['initializer_list:42'], 'initializer_list<T> 的成员，返回 const T*');
    val('size', [
        623,633,643,653,663,673,683,693,703,713,723,733,743,753,763,773,783,793,803,813,823,833,843,853,
        866,879,892,905,918,931,944,957,970,983,996,1009,1019,1029,1042,1052,1062,1075,1085,1095,1108,
        1118,1128,1141,1151,1161,1174,1184,1194,1207,1218,1228,1238,1248,1258,1268,1278,1288,1298,1308,
        1318,1328,1338,1348,1358,1368,1378,1388,1398,1408,
    ], [400], '逐处核对运算符及数学函数形参，调用侧为 const valarray<T>&', 'exact', /_(Left|Right)\.$/);
    val('swap', [618], [121], '自由函数转发给 valarray 成员');
    val('_Grow', [69,158,2042,2064,2090], [550], '单实参。指针重载只为第三参提供默认值');
    val('_Grow', [73,77,81,113,163,603,2025], [563], '长度和指针，可省略步长');
    val('_Target', [558,572], ['xmemory:95'], '553 及 567 的 _Guard 为 _Tidy_deallocate_guard<valarray>');
    val('size', [2025], [1427], '1448 的 slice_array 继承 slice');
    val('start', [2025], [1423], '1448 的 slice_array 继承 slice');
    val('stride', [2025], [1431], '1448 的 slice_array 继承 slice');
    val('_Data', [2025], [1536], '形参是 slice_array');
    val('_Data', [2046], [1725], '形参是 gslice_array');
    val('_Data', [2070], [1840], '形参是 mask_array');
    val('_Data', [2093], [1989], '形参是 indirect_array');
    val('_Totlen', [2042], [1604], '1625 的 gslice_array 继承 gslice');
    val('_Totlen', [2064], [1865], '形参是 mask_array');
    val('_Totlen', [2090], [1997], '形参是 indirect_array');

    // Nontrivial operands of std::addressof. Only successful calls are in scope.
    function address(owner, sites, reason) {
        rule(owner)('addressof', sites, ['type_traits:1646'], reason, 'exact', /_STD $/, ['type_traits:1651']);
    }
    // These arguments are named objects and member access chains. Keep the
    // line list explicit so that a later SDK can't silently gain this verdict.
    for (const [owner, sites] of Object.entries({
        ranges:[447,1355,1397,1629,2747,2757,3206,3215,3737,3742,4072,6517,7635,8405,8962],
        xutility:[668,672,678,724], chrono:[4709,4716,4735,4742], execution:[150,155,161,168,216],
        regex:[895,902,2380,2962,3011,3144,3145,3152,3159,3160,3210,3224,3258,3444,3445,3446,3613,4046,
            4050,4051,4237,6114],
        filesystem:[1459], memory:[2391,2437,2522,2537,2745,2806,2946,3017,3042,3151,3565,4079],
        xstring:[1276,1333,1335,1445,1478,2091,2095,2101,2107,2477,2479,2511,3341,3365],
        vector:[802,1527,1786,1811,1833,1849,1854,1859,1864,2243,2249,2995,3078,3517],
        format:[2891,2928], functional:[941,1023,1298,2254],
        atomic:[414,568,569,589,599,600,635,639,646,760,765,855,865,870,960,970,975,1077,1087,1092,1176,1178,
            1225,1233,1234,1263,1268],
        type_traits:[2129], xmemory:[1496,1631],
        expected:[250,252,268,270,287,289,301,303,395,401,408,409,530,547,569,571,572,579,586,587,593,621,628,
            1251,1265,1280,1291,1344,1371,1395,1409,1436,1443],
        xtree:[371,392,801,841,857,966,1117,1515,1870,1994,1998], xhash:[433,471,484,670,689,1281,1366],
        list:[317,595,600,642,651,671,681,934,954,1081,1086,1105,1109,1113,1117,1137,1141,1524,1532,1560,
            1583,1586,1612,1635,1665,1666,1667,1755,1816],
        flat_map:[76,552,554,744], valarray:[73,104,122,141,163], deque:[780,800,1582],
        forward_list:[253,442,450,468,477,667,736,773,794,798,806,810,814,818,842,1117,1131,1184,1200,1213,1214,1306],
        iterator:[38,88,140,256,267,334,938,947], '__msvc_ranges_to.hpp':[214,259,351,364,704],
        future:[335,724,1148,1152], '__msvc_ranges_tuple_formatter.hpp':[261,524], flat_set:[280,282,447],
        optional:[454,461], '__msvc_ostream.hpp':[52,97],
        sstream:[90,155,623,626,629,633,636,640,644,650,654,659,667,679,742,745,748,752,755,759,763,769,773,778,
            786,798,867,870,873,877,880,884,888,894,898,903,911,923],
        istream:[775], '__msvc_filebuf.hpp':[173,180,707], generator:[274,347,430], mutex:[143,149,152,155,159,163,314],
        strstream:[81,88,456,463,512,519,581,588],
        fstream:[29,33,46,65,67,77,84,127,177,181,193,212,214,224,231,274,329,333,345,364,366,376,383,427],
        xiosbase:[310,345], streambuf:[36,45], spanstream:[65,213,218,244,288,293,312,348,353,372], thread:[372],
        exception:[345,401], syncstream:[111,148,333,344,369], shared_mutex:[216,221,224,227,231,237],
        ios:[117,125], coroutine:[105], 'xnode_handle.h':[84,128,134],
    })) address(owner, sites, '取具名对象或其左值成员地址，不能绑定到 const T&& 删除重载');
    address('ranges', [630,633,1296,1302,2273,2283], '包装对象的解引用运算符返回引用，见 336、405、479、529 等');
    address('xutility', [2461], '2455 明确要求 is_lvalue_reference_v');
    address('memory', [595,602,680,689], '迭代器约束见 xmemory 1706，取被销毁对象的地址');
    address('memory', [955,2240], '可用指针或迭代器须解引用得到可取地址的对象');
    address('memory', [1231,1265], '_Get_first 返回左值引用，见 xmemory 1558、1583');
    address('memory', [4420,4428,4504,4512], '_Get_ptr 在 4432 和 4516 返回 _Pointer&');
    address('xmemory', [64,75], '仅限合法指针转换，解引用须得到可取地址的对象');
    address('xmemory', [2283,2290], '_Get_value 在 2258 或 2270 返回 value_type&');
    address('variant', [1256,1262], '从 const 或非 const 指针取得左值存储，486 保留引用');
    address('valarray', [2025], 'slice_array::_Data 在 1536 返回 _Ty&');
    address('deque', [814,903,907,911,915,919,923,927,931,935], '1722 和 1726 的 _Get_data 都返回左值引用');
    address('__msvc_ranges_to.hpp', [465], '显式转换至 _Rng&');
    address('future', [536,553], '535 和 552 的分支限定返回左值引用');
    for (const [file, sites] of [['regex',[481,482]],['xlocale',[236]],['xlocmon',[405,407,721,723]]])
        address(file, sites, 'use_facet 在 xlocale 439 返回 const _Facet&');
};
