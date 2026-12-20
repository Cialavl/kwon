'use strict';
const {location} = require('./families');
const {namespaces, resources} = require('./source.json');
const groups = new Map();
for (const [at, usr] of Object.entries(namespaces)) {
    if (!groups.has(usr)) groups.set(usr, []);
    groups.get(usr).push(at);
}
const resource = '@clang/lib/clang/23/include/';
const abi = {
    size_t:['vcruntime.h:188:30', resource + '__stddef_size_t.h:18:23'],
    ptrdiff_t:['vcruntime.h:189:30', resource + '__stddef_ptrdiff_t.h:18:26'],
    va_list:['vadefs.h:76:23', resource + '__stdarg_va_list.h:12:27'],
    NULL:['vcruntime.h:228:17', resource + '__stddef_null.h:23:9'],
};
const macroPairs = [
    ['sal.h:2722:9', 'sal.h:2723:9'], ['stdint.h:108:17', 'limits.h:64:17'],
    ['corecrt_wconio.h:20:9', 'corecrt_wctype.h:21:9'], ['errno.h:24:13', 'stdlib.h:218:13'],
    ['corecrt_wstdio.h:27:13', 'mbstring.h:23:13'], ['ctype.h:112:21', 'stdlib.h:833:17'],
    ['stdlib.h:75:13', '__msvc_stdlib.hpp:73:9', 'corecrt_startup.h:129:13'],
    ['direct.h:26:17', 'dos.h:32:17'],
];
const redeclared = [
    ['stdlib.h:293:34', 'corecrt_math.h:500:38'],
    ['xlocinfo:93:47', 'locale.h:162:29'], ['xlocinfo:102:47', 'locale.h:170:29'],
    ['xlocinfo:91:24', 'locale.h:149:31'], ['xlocinfo:87:55', 'locale.h:143:31'],
    ['xlocinfo:89:55', 'locale.h:147:31'], ['xlocinfo:100:24', 'locale.h:159:31'],
    ['xlocinfo:96:58', 'locale.h:153:31'], ['xlocinfo:98:58', 'locale.h:157:31'],
    ['syncstream:35:7', 'iosfwd:212:7'],
];
const aliases = new Map([
    ['abs', ['cstdlib:41']], ['signbit', ['cmath:1133']], ['isfinite', ['cmath:1134']],
    ['isalnum', ['cctype:21']], ['lgamma', ['cmath:1034']], ['localeconv', ['clocale:22']],
    ['size_t', ['cstdio:35', 'cstddef:29', 'cstdlib:37', 'ctime:22', 'cstring:24', 'cwchar:32', 'cuchar:22']],
    ['ptrdiff_t', ['cstddef:28']],
    ['mbstate_t', ['cwchar:31', 'cuchar:21']], ['FILE', ['cstdio:37']],
    ['tm', ['ctime:24', 'cwchar:33']],
    ...Object.entries({int8_t:21, int32_t:23, int64_t:24, uint8_t:25, uint16_t:26,
        uint32_t:27, uint64_t:28, uint_least32_t:36, intmax_t:48, uintmax_t:50, uintptr_t:51})
        .map(([w, n]) => [w, ['cstdint:' + n]]),
]);
function equivalent(line, word, kind, dest) {
    if (word === 'type_info' && ['vcruntime_typeinfo.h:74:24', 'vcruntime_typeinfo.h:137:30'].includes(dest)) {
        return {mode:'exact', evidence:'global-type-info', required:['vcruntime_typeinfo.h:74:24'],
            allowed:['vcruntime_typeinfo.h:137:30']};
    }
    const redecl = redeclared.find(g => g.includes(dest));
    if (redecl) return {mode:'oneOf', evidence:'redeclaration:' + word, alternatives:redecl};
    if (kind === 'MACRO_INSTANTIATION') {
        const group = macroPairs.find(g => g.includes(dest));
        if (group) {
            const expansion = group.map(p => line(...p.split(':')).trim().replace(/\s+/g, ' '));
            if (new Set(expansion).size !== 1) throw Error('macro tokens differ at ' + dest);
            return {mode:'oneOf', evidence:'identical-macro:' + word, alternatives:group};
        }
    }
    if (kind === 'NAMESPACE_REF' && namespaces[dest]) {
        const usr = namespaces[dest];
        return {mode:'oneOf', evidence:usr, alternatives:groups.get(usr)};
    }
    // Fixed Win64 non-CLR ABI. Both header families spell the same typedefs
    // and NULL expands to the integer literal 0 in both C++ headers.
    if (Object.hasOwn(abi, word) && (abi[word].includes(dest) ||
        (!dest && (word === 'size_t' || word === 'ptrdiff_t') && kind !== 'INVALID_FILE')))
        return {mode:'oneOf', evidence:'win64:' + word, alternatives:abi[word]};
    if (kind === 'TYPE_REF' && dest) {
        const [h, n] = dest.split(':');
        const declarations = {
            atomic: {1288:669, 1346:775, 1404:880, 1462:985},
            flat_map: {1235:315, 1236:312, 1237:304, 1238:301, 1239:302, 1240:303, 1416:303},
            memory: {1593:1316},
        };
        const base = declarations[h]?.[n];
        if (base && line(h, n).trim().startsWith('using typename '))
            return {mode:'oneOf', evidence:'base-using:' + dest,
                alternatives:[dest, location(line, h, base, word)]};
    }
}

function imports(line, word, dest) {
    if (word === 'terminate' && dest === 'corecrt_terminate.h:33:48') return ['exception:38:21'];
    const items = aliases.get(word);
    if (!items) return [];
    const sites = [];
    for (const loc of items) {
        const [h, n] = loc.split(':');
        if (line(h, n).trim() !== '_EXPORT_STD using _CSTD ' + word + ';') throw Error(loc);
        sites.push(location(line, h, n, word));
    }
    return sites.filter(t => t !== dest);
}

const td = Object.keys(resources).find(s => s.endsWith('/builtins.td'));
const builtins = new Map();
function builtin(line, word) {
    if (!word.startsWith('__builtin_')) return;
    if (!builtins.size) {
        for (const [i, text] of line(td, 0).entries()) {
            if (!text.includes('let Spellings')) continue;
            for (const m of text.matchAll(/"(__builtin_\w+)"/g)) {
                const t = td + ':' + (i + 1) + ':' + (m.index + 2);
                builtins.set(m[1], builtins.has(m[1]) ? null : t);
            }
        }
    }
    const dest = builtins.get(word);
    if (dest && word === '__builtin_assume_aligned')
        return {mode:'oneOf', evidence:'msvc-intrinsic', alternatives:[dest, 'intrin0.inl.h:310:26']};
    if (dest) return {mode:'exact', evidence:'builtin-spelling', required:[dest]};
    return {mode:'open', evidence:'builtin-family'};
}
module.exports = {equivalent, imports, builtin};
