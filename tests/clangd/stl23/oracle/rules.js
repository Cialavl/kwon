'use strict';
const {specialization, member} = require('./families');
const {equivalent, builtin} = require('./equivalence');
const storage = require('./storage');
const {location} = require('./families');
const cpo = new Map(Object.entries({
    iter_move:1080, iter_swap:1403, begin:2808, end:2884, cbegin:3136, cend:3166,
    rbegin:3234, rend:3304, crbegin:3334, crend:3364, size:3448, empty:3509, data:3563,
    advance:3719, distance:3796, ssize:3810, next:3839, prev:3863,
}));

// Hand-written rules for repeated uses in the pinned source. A lookup set
// alone is not evidence of overload selection.
const exact = (evidence, dest) => ({mode:'exact', evidence, required:[dest]});
const none = evidence => ({mode:'none', evidence});
const direct = new Set([
    'TYPE_REF/TEMPLATE_TYPE_PARAMETER', 'TYPE_REF/TYPE_ALIAS_DECL', 'TYPE_REF/TYPEDEF_DECL',
    'TYPE_REF/CLASS_DECL', 'TYPE_REF/STRUCT_DECL', 'TYPE_REF/ENUM_DECL', 'TYPE_REF/UNION_DECL',
    'TYPE_REF/CLASS_TEMPLATE_PARTIAL_SPECIALIZATION', 'TEMPLATE_REF/CLASS_TEMPLATE',
    'TEMPLATE_REF/TYPE_ALIAS_TEMPLATE_DECL', 'TEMPLATE_REF/CONCEPT_DECL',
    'TEMPLATE_REF/TEMPLATE_TEMPLATE_PARAMETER', 'DECL_REF_EXPR/TEMPLATE_NON_TYPE_PARAMETER',
    'DECL_REF_EXPR/PARM_DECL', 'DECL_REF_EXPR/VAR_DECL', 'DECL_REF_EXPR/ENUM_CONSTANT_DECL',
    'DECL_REF_EXPR/FIELD_DECL', 'DECL_REF_EXPR/FUNCTION_DECL', 'DECL_REF_EXPR/CXX_METHOD',
    'MEMBER_REF_EXPR/FIELD_DECL', 'MEMBER_REF_EXPR/CXX_METHOD', 'MEMBER_REF/FIELD_DECL',
    'VARIABLE_REF/VAR_DECL', 'VARIABLE_REF/PARM_DECL',
    'SIZE_OF_PACK_EXPR/PARM_DECL', 'SIZE_OF_PACK_EXPR/TEMPLATE_NON_TYPE_PARAMETER',
]);
const builtins = new Set([
    '__clang__', '_M_X64', '__cplusplus', '_WIN64', '__cpp_char8_t', '__cpp_aligned_new',
    '__STDCPP_DEFAULT_NEW_ALIGNMENT__', '_MSVC_EXECUTION_CHARACTER_SET', '_CPPRTTI',
    '_NATIVE_WCHAR_T_DEFINED', '__cpp_noexcept_function_type', '_MSC_VER', '_MSVC_LANG',
    '_MSC_FULL_VER', '_MSC_EXTENSIONS', '__cpp_impl_coroutine', '_MSVC_CONSTEXPR_ATTRIBUTE',
]);
const attributes = new Set(['noalias', 'noreturn', 'noinline', 'allocator', 'novtable',
    'empty_bases', 'selectany', 'align', 'override']);
const helpers = new Set([
    'xutility:967:27', 'xutility:1585:37', 'xutility:1684:16', 'xutility:1559:16',
    'xutility:2921:41', 'xutility:2934:41', 'xutility:664:19', 'xutility:1650:37',
    'xutility:1753:27', 'xutility:1612:37', 'xutility:2947:41', 'xutility:1863:45',
    'type_traits:136:29', 'type_traits:2599:26', 'ppltasks.h:85:15', 'xlocale:439:25',
    'utility:814:18', 'xmemory:1131:33', 'xmemory:1516:30', 'xmemory:320:19',
    'execution:259:6', 'execution:253:6', 'execution:277:18',
    'xutility:273:9', 'xutility:646:16', 'xutility:5954:43', 'xutility:7002:34',
    'xutility:1141:27', 'xmemory:2659:26', 'type_traits:1663:16', 'xmemory:2000:35',
    'xutility:5137:21', 'tuple:1201:26', 'xmemory:2317:82', 'variant:652:58',
    'xutility:1885:31', 'algorithm:2083:38', 'xmemory:1086:19', 'format:2967:17',
    'xutility:3095:48', 'xutility:6404:27', 'xutility:1880:17',
]);
const types = new Map([
    ['mbstate_t', 'corecrt.h:631:19'], ['FILE', 'corecrt_wstdio.h:31:7'],
    ['int8_t', 'stdint.h:18:28'], ['int32_t', 'stdint.h:20:28'], ['int64_t', 'stdint.h:21:28'],
    ['uint8_t', 'stdint.h:22:28'], ['uint16_t', 'stdint.h:23:28'], ['uint32_t', 'stdint.h:24:28'],
    ['uint64_t', 'stdint.h:25:28'], ['uint_least32_t', 'stdint.h:33:28'],
    ['intmax_t', 'stdint.h:45:28'], ['uintmax_t', 'stdint.h:46:28'], ['uintptr_t', 'vadefs.h:65:35'],
]);
function standard(h, n, word, text) {
    if (word === 'forward') {
        // All named arguments in this SDK are lvalues. The other expressions
        // are fields or calls returning references, including tuple::_Get_rest.
        return exact('forward-lvalue', 'type_traits:1623:44');
    }
    if (word === 'move') {
        const range = (h === 'xutility' && n === '5485') ||
            (h === 'deque' && (n === '1453' || n === '1553'));
        return range ? exact('range-move', 'xutility:5468:21') : exact('move-cast', 'type_traits:1634:64');
    }
    if (word === 'invoke') {
        if ((h === 'expected' && +n !== 169 && text.includes(', ')) ||
            (h === 'optional' && +n >= 543) || (h === 'algorithm' && +n === 9243) ||
            (h === 'functional' && [701,702].includes(+n)) ||
            (h === 'ranges' && [7081,7083,7096,7097,7757,7764,8448,8501].includes(+n)))
            return exact('invoke-arguments', 'type_traits:1796:16');
        if (/^invoke\(\w+\)/.test(text)) return exact('invoke-nullary', 'type_traits:1790:16');
        if (/^invoke\([^,()]+,/.test(text) && !text.includes('...'))
            return exact('invoke-arguments', 'type_traits:1796:16');
    }
}

module.exports = function decide({at, word, kind, decls, line}) {
    const [h, n, c] = at.split(':');
    const row = line(h, n), prefix = row.slice(0, +c - 1), text = row.slice(+c - 1);
    const [role, loc, body] = decls[0] || [];
    const dest = body || loc, pair = kind + '/' + role;
    if (kind === 'INVALID_FILE' &&
        /^\s*(?:_STL_INTERNAL_STATIC_ASSERT|_ASSERTE|_ASAN_STRING_MODIFY|_DEBUG_ORDER_SET_UNWRAPPED)\(/.test(row))
        return {mode:'open', evidence:'erased-argument'};
    if (['COMPOUND_STMT','INVALID_FILE'].includes(kind) && /^\s*_STL_(?:INTERNAL_CHECK|ASSERT)\(/.test(row))
        return {mode:'open', evidence:'erased-argument'};
    if (prefix.endsWith('_RANGES ') && cpo.has(word))
        return exact('ranges-cpo', location(line, 'xutility', cpo.get(word), word));
    const same = equivalent(line, word, kind, dest) || builtin(line, word);
    if (same) return same;
    if (pair === 'TEMPLATE_REF/CLASS_TEMPLATE' && dest) {
        const specific = specialization(line, word, dest, text);
        if (specific) return specific;
    }
    if (kind === 'MEMBER_REF_EXPR' && !role) {
        const field = member(line, h, word, prefix);
        if (field) return field;
    }
    if (kind === 'CXX_THIS_EXPR' && !role) {
        const field = storage(line, h, +n, word);
        if (field) return field;
    }
    if (pair === 'DECL_REF_EXPR/PARM_DECL' && loc === at &&
        /\.h$|^__msvc_stdlib.hpp$/.test(h)) return none('crt-parameter-spelling');
    if (kind === 'MACRO_INSTANTIATION' && role === 'MACRO_DEFINITION') {
        if (loc && loc !== at) return exact('active-macro', loc);
        if (!loc && builtins.has(word)) return none('compiler-predefine');
    }
    if (kind.endsWith('_ATTR') && attributes.has(word) && !role) return none('syntax-attribute');
    if (/(?:\bstd::|\b_STD )$/.test(prefix)) {
        const answer = standard(h, n, word, text);
        if (answer) return answer;
    }
    if (role === 'FUNCTION_DECL' && dest && /^_(?:Interlocked|_iso_volatile|_shift|mm_|_assume)/.test(word))
        return {mode:'open', evidence:'ms-intrinsic'};
    if (dest && dest !== at && decls.length === 1 && direct.has(pair)) {
        return exact(pair, dest);
    }
    if (!role && (kind === 'TYPE_REF' || kind === 'CXX_STATIC_CAST_EXPR') && types.has(word)) {
        return exact('crt-typedef', types.get(word));
    }
    if (kind === 'LOOKUP' && decls.length === 1 && dest && dest !== at) {
        if (helpers.has(dest) && /(?:\b_(?:STD|RANGES|CSTD) |::)$/.test(prefix))
            return exact('qualified-helper', dest);
        if (role === 'UNEXPOSED_DECL' && /_v$/.test(word)) {
            const [owner, num] = dest.split(':');
            const declaration = line(owner, num).trim();
            if (/^(?:_NO_SPECIALIZATIONS_OF_(?:TYPE_TRAITS|VARIABLE_TEMPLATES) )?constexpr bool /.test(declaration)
                && declaration.includes(word + ' =') && text.startsWith(word + '<'))
                return exact('bool-variable-template', dest);
        }
        if (['TYPEDEF_DECL', 'TYPE_ALIAS_DECL', 'CONCEPT_DECL'].includes(role))
            return exact('single-type-name', dest);
    }
    return {mode:'open', evidence:kind + (role ? '/' + role : '')};
};
