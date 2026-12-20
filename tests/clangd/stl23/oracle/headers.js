'use strict';

// Group only declarations that denote the same entity under these Win64 headers.
// Context-dependent macro replacements stay unresolved even on an observed hit.
module.exports = function headers(rule) {
    const algorithm = rule('algorithm');
    for (const [word, use, decl, def] of [
        ['_All_of_vbool_traits',1684,1670,4065],
        ['_Any_of_vbool_traits',1749,1671,4087],
        ['_None_of_vbool_traits',1813,1672,4091],
    ]) algorithm(word, [use], [decl,'vector:'+def], '相同命名空间的结构体声明和定义', 'oneOf');
    rule('system_error')('__std_win_error', [729,733], [718,'xfilesystem_abi.h:25'],
        '同一个具有 unsigned long 底层类型的枚举，允许不透明声明和定义', 'oneOf');

    for (const [word, uses, a, b] of [
        ['_CRT_FLOAT',[388,393],352,423], ['_CRT_DOUBLE',[389,396],348,418], ['_LDOUBLE',[390,400],329,398],
    ]) rule('__msvc_stdlib.hpp')(word, uses, [a,'stdlib.h:'+b],
        '互斥 CRT 头文件各自定义匿名结构。按实际包含链区分', 'context');
    rule('inttypes.h')('_Lldiv_t', [35], [33,'__msvc_inttypes.hpp:36'],
        '匿名结构的两个物理来源，均为 intmax_t 的商和余数，需确认包含链', 'context');
    rule('corecrt_startup.h')('_onexit_t', [150], [131,'stdlib.h:77'],
        '受 _CRT_ONEXIT_T_DEFINED 保护的同一函数指针类型', 'oneOf');
    rule('dos.h')('_diskfree_t', [48], [34,'direct.h:27'], '按 _DISKFREE_T_DEFINED 选择相同布局的声明', 'context');
    rule('new.h')('new_handler', [39], [26,'new:49'], '非 CLR，typedef 和 using 指向同一函数指针类型', 'oneOf');
    for (const [owner, use] of [['iosfwd',132],['__msvc_string_view.hpp',195],['cwchar',29],['cstdio',33]])
        rule(owner)('_Mbstatet', [use], ['corecrt.h:625','corecrt.h:629','cwchar:22'],
            'corecrt.h 的结构体名与 typedef 同名，631 的 mbstate_t 在 cwchar 22 重新取名', 'oneOf');

    const resource = '@clang/lib/clang/23/include/';
    for (const [name, use, local, clang] of [
        ['DBL_DIG',101,72,103], ['DBL_EPSILON',102,73,127], ['DBL_HAS_SUBNORM',103,74,145],
        ['DBL_MANT_DIG',104,75,92], ['DBL_MAX',105,76,123], ['DBL_MAX_10_EXP',106,77,119],
        ['DBL_MAX_EXP',107,78,115], ['DBL_MIN',108,79,131], ['DBL_MIN_10_EXP',109,80,111],
        ['DBL_MIN_EXP',110,81,107], ['DBL_TRUE_MIN',112,83,139], ['DBL_DECIMAL_DIG',114,71,142],
        ['FLT_ROUNDS',302,301,88],
    ]) rule('float.h')(name, [use], [local,resource+'__float_float.h:'+clang],
        '宏替换列表。MSVC 原定义和资源头重定义取决于展开时点', 'context');
    for (const [name, use, local, clang] of [['SCHAR_MIN',24,19,53],['SCHAR_MAX',25,20,48]])
        rule('limits.h')(name, [use], [local,resource+'limits.h:'+clang],
            'CHAR_MIN 和 CHAR_MAX 的展开取决于 limits.h 包含次序', 'context');
    for (const [name, use, vc, clang] of [
        ['__crt_va_start',20,197,39], ['__crt_va_arg',21,156,47], ['__crt_va_end',22,160,43],
    ]) rule('stdarg.h')(name, [use], ['vadefs.h:'+vc,resource+'vadefs.h:'+clang],
        '资源头取消原定义再绑定到内建函数。独立 MSVC 上下文仍保留自己的展开', 'context');
    for (const [name, use, fn, macro] of [
        ['_iscntrl_l',1203,60,274], ['_isxdigit_l',1205,43,267],
        ['_isalnum_l',2148,54,271], ['_isalpha_l',2150,32,263], ['_isdigit_l',2152,41,266],
        ['_isgraph_l',2154,58,273], ['_islower_l',2156,36,265], ['_isprint_l',2158,56,272],
        ['_ispunct_l',2160,50,269], ['_isblank_l',2162,52,270], ['_isspace_l',2164,48,268],
        ['_isupper_l',2166,34,264],
    ]) rule('tchar.h')(name, [use], ['ctype.h:'+fn,'ctype.h:'+macro],
        '宏替换列表中的函数名，是否触发同名函数式宏取决于随后是否出现左括号', 'context');
};
