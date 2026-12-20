'use strict';

// Scope: F12 on an identifier, with a physical source target. Going to an
// overridden method or explaining an attribute is a different command.
module.exports = function syntax(rule) {
    const attribute = (word, groups) => {
        for (const [file, sites] of Object.entries(groups))
            rule(file)(word, sites, [], '__declspec 的属性标记，没有独立声明，不能跳到被修饰的实体',
                'none', /__declspec\($/);
    };
    attribute('noalias', {
        algorithm:[53,55,57,59,79,80,81,82,83,84,85,86,87,88,105,107,109,111,113,115,117,119,
            132,134,139,141,143,145,206,391,420],
        xutility:[140,141,142,143,147,152,156,158,160,162,238,239,240,241,242,243,244,245,246,247,
            249,250,251,252,253,254,255,256,257,258,262,263,264,265,283,300],
        '__msvc_string_view.hpp':[32,34,36,38,43,45,57,59,61,63,68,70,75,77], bitset:[37,39,44,46],
    });
    attribute('align', {'zmmintrin.h':[47,51,55], 'immintrin.h':[39,43,47], 'xmmintrin.h':[65],
        'emmintrin.h':[40,51], 'mmintrin.h':[34]});
    attribute('noinline', {
        'ppltasks.h':[196,779,2475,2489,2709,2722,3015,3063,3190,3233,3279,4029,4160,4206,4547,4594],
        stacktrace:[139,152,165], 'corecrt_stdio_config.h':[89,99],
    });
    attribute('allocator', {execution:[293,303], xmemory:[135,140,182,225,678,692],
        'xpolymorphic_allocator.h':[134,232,245,256,268], '__msvc_tzdb.hpp':[143]});
    attribute('novtable', {memory:[1126], functional:[847], future:[173,191], system_error:[78],
        'xpolymorphic_allocator.h':[130], 'pplinterface.h':[48]});
    attribute('empty_bases', {xlocale:[2399], generator:[554]});
    attribute('selectany', {'wchar.h':[209], 'fenv.h':[70]});
    for (const [file, sites] of Object.entries({
        xutility:[1292], chrono:[1755,1776], regex:[2193,5218], xstring:[481],
        vector:[2191,2195,3627,3631], functional:[1490,1496], '__msvc_string_view.hpp':[1939],
        expected:[1198,1201,1204,1921,1924], deque:[1595,1599], future:[1371], array:[567,687,691,756],
        bitset:[607,611,615], exception:[356,380],
    })) rule(file)('noreturn', sites, [], '标准属性 [[noreturn]] 没有独立声明', 'none', /\[\[$/);
    for (const [file, sites] of Object.entries({
        xlocnum:[141,225,267,1219], xloctime:[102,227,670,883,1023,1245], '__msvc_ostream.hpp':[61],
        xlocmon:[105,263,293,341,653], istream:[78,784], fstream:[124,271,424],
        locale:[112,204], ios:[36], xlocmes:[79,119],
    })) rule(file)('override', sites, [], '虚析构函数的说明符，本身未声明实体', 'none', /~\w+\(\) noexcept $/);
    for (const [file, sites] of Object.entries({
        memory:[2204,2217], functional:[1586,1610,1623,1876], xmemory:[126,238,271,1599,1619],
        valarray:[44,581], memory_resource:[56,74,83], generator:[40,41],
    })) rule(file)('__STDCPP_DEFAULT_NEW_ALIGNMENT__', sites, [],
        '编译器预定义对齐量，没有项目或 SDK 源码位置', 'none');
};
