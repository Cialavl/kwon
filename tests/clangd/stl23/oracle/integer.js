'use strict';

// MSVC x64, default signed char and native wchar_t. No bool or floating operands.
// GetCastMethod (303-326), ComparisonMethod (468), MultiplicationMethod (748),
// DivisionMethod (1520), AdditionMethod (1704), SubtractionMethod[2] (2112/2149).
module.exports = function integer(rule) {
    const safe = rule('safeint.h');
    const group = (name, sites, lines, why) => safe(name, sites,
        lines.map(l => 'safeint_internal.h:' + l), '12 种整数模型，' + why, 'model');
    group('Cast', [338, 451, 478], [336, 386, 402, 418, 435], '不同位宽及符号，五种整数转换策略');
    group('Cast', [498, 505, 519, 533, 549], [336, 402, 435], '目标为有符号窄类型或 32 位');
    group('Cast', [512, 526, 540, 556, 578], [336, 386, 402, 418], '目标为无符号窄类型或 32 位');
    group('Cast', [563], [336, 402], '有符号 64 位只需判断无符号上界');
    group('Cast', [570], [336, 386], '无符号 64 位只需判断有符号负值');
    group('Modulus', [717], [590], '同型，ComparisonMethod_Ok');
    group('Multiply', [748, 755], [786, 805, 824, 843, 1354, 1441], '同型，提升及两种同号 64 位实现');
    group('Divide', [785, 792], [1536, 1657], '同型，纯无符号或纯有符号');
    group('Addition', [814, 829], [1739, 1758, 1796, 1836, 1857, 1966], '同型，按符号和小于、等于或大于 32 位选择');
    group('Subtract', [859, 866], [2184, 2219, 2272, 2460], '同型无符号及三种同型有符号');
    group('Subtract', [408, 852, 873, 880, 1460],
        [2184, 2219, 2252, 2272, 2298, 2318, 2395, 2460, 2534, 2619, 2658, 2709],
        '普通减法按左右类型选择，结果写回左类型');
    group('Subtract', [1439], [2201, 2239, 2285, 2350, 2430, 2490, 2598, 2640, 2692, 2729],
        '左侧为基本整数，显式走 SubtractionMethod2');
};
