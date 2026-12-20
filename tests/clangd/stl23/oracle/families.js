'use strict';

// Physical primary declaration -> specialization in the same header.
// Check identity as well as spelling, e.g. std::ranges::less is not std::less.
const transparent = {
    type_traits: {2516:2528},
    xutility: {761:854, 772:866, 783:878, 794:890, 806:902, 818:914, 830:926, 842:938},
    functional: {43:155, 54:166, 65:177, 78:189, 89:200, 100:211, 110:221, 121:232, 132:243, 143:254},
};
const special = {
    'limits:70': {
        bool:146, char:189, 'signed char':235, 'unsigned char':280, char8_t:326, char16_t:372,
        char32_t:417, wchar_t:462, short:507, int:552, long:596, 'long long':641, intmax_t:641,
        'unsigned short':686, 'unsigned int':732, 'unsigned long':776, 'unsigned long long':821,
        uintmax_t:821, float:865, double:915, 'long double':965,
    },
    '__msvc_string_view.hpp:478': {char16_t:481, char32_t:484, wchar_t:487,
        'unsigned short':491, char:631, char8_t:635},
    'complex:1324': {float:1033, double:1124, 'long double':1215},
    'coroutine:100': {'':56, void:56, noop_coroutine_promise:201},
    'format:730': {char:770, wchar_t:866},
    'type_traits:2542': {float:2545, double:2568, 'long double':2591},
    'semaphore:52': {'1':204},
    '__msvc_tzdb.hpp:100': {__std_tzdb_time_zones_info:103, __std_tzdb_current_zone_info:110,
        __std_tzdb_sys_info:117, '__std_tzdb_leap_info[]':124},
    'ppltasks.h:2942': {void:3960},
    'ppltasks.h:2401': {void:2687},
    'future:825': {void:886},
    'future:913': {void:966},
};
const specialNames = new Set(['hash', 'allocator', 'ctype', 'codecvt', 'time_put',
    'bad_expected_access', '_RunAllParam', '_Compressed_pair', 'pointer_traits',
    'iterator_traits', 'clock_time_conversion', 'array', 'regex_traits', 'chunk_view']);

function location(line, h, n, word) {
    const row = line(h, n).split('//')[0].split(' noexcept(')[0];
    const decl = row.trimStart().startsWith('using ' + word + ' ') ? row.split('=')[0] : row;
    const matches = [...decl.matchAll(/\w+/g)].filter(m => m[0] === word);
    if (word === 'id' && matches.length === 2 && /locale::id .*\bid;/.test(decl))
        return [h, n, matches[1].index + 1].join(':');
    if (matches.length !== 1) throw Error([h, n, word].join(':'));
    return [h, n, matches[0].index + 1].join(':');
}

function specialization(line, word, dest, text) {
    const [h, n] = dest.split(':'), family = h + ':' + n;
    const args = text.slice(word.length).match(/^\s*<\s*([^<>]*?)\s*>/);
    const arg = args && args[1];
    const op = transparent[h]?.[n], cases = special[family];
    if (family === 'utility:164') {
        if (arg === '') return {mode:'exact', evidence:'empty-tuple', required:['tuple:223:7']};
        if (/^tuple<(?:string,|_This, _Rest\.\.\.>)/.test(text))
            return {mode:'exact', evidence:'nonempty-tuple', required:['tuple:307:7']};
        return {mode:'open', evidence:'tuple-pack'};
    }
    let target;
    if (family === 'complex:82' && /^_Fmp_t<[^,<>]+, 2>/.test(text)) target = 85;
    if (op && (arg === '' || arg === 'void')) target = op;
    if (cases && Object.hasOwn(cases, arg)) target = cases[arg];
    if (family === 'vector:459' && /^vector<\s*bool\s*[,>]/.test(text)) target = 2912;
    if (family === 'memory:3381' && /^unique_ptr<[^,<>]*\[\]\s*[,>]/.test(text)) target = 3526;
    if (family === 'ppltasks.h:6046' && /^_RunAllParam<::std::vector<_ElementType>>/.test(text)) target = 6069;
    if (target) return {mode:'exact', evidence:'specialization:' + family,
        required:[location(line, h, target, word)]};
    if (op || cases || specialNames.has(word) || family === 'vector:459' || family === 'memory:3381')
        return {mode:'open', evidence:'template-family:' + family};
}

// Match a member of a specific container representation, not a bare identifier.
const containers = {
    xstring: {_Mysize:517, _Myres:518, _Bx:513},
    list: {_Mysize:584, _Myhead:583},
    forward_list: {_Myhead:417},
    deque: {_Map:593, _Mapsize:594, _Mysize:596},
    xtree: {_Mysize:793, _Myhead:792},
    vector: {_Myfirst:437, _Mylast:438, _Myend:439, _Mysize:2908},
};
const nodes = {
    list: {_Next:289, _Prev:290, _Myval:291},
    forward_list: {_Next:243, _Myval:244},
    xtree: {_Left:336, _Parent:337, _Right:338, _Color:339, _Isnil:340, _Myval:341},
};

function member(line, h, word, prefix) {
    const bind = (owner, n, why) => ({mode:'exact', evidence:why,
        required:[location(line, owner, n, word)]});
    if (h === 'xstring') {
        if (prefix.endsWith('_Bx.') && (word === '_Ptr' || word === '_Buf'))
            return bind(h, word === '_Ptr' ? 497 : 496, 'string-buffer');
        if (word === '_Ptr' && /(?:_First|_Last|_Where|_Iter)\.$/.test(prefix))
            return bind(h, 230, 'string-iterator');
        if (word === '_Ptr' && prefix.endsWith('_Result.')) return bind(h, 1243, 'string-result');
        if (word === '_Check_offset' || word === '_Clamp_suffix_size')
            return bind(h, word === '_Check_offset' ? 467 : 485, 'string-bounds');
    }
    if (h === 'vector' && word === '_Myptr') return bind(h, 2457, 'vector-bool-iterator');
    if (['list', 'forward_list', 'xtree', 'xhash', 'map', 'unordered_map'].includes(h)
            && prefix.endsWith('_Newnode.') && ['_Ptr', '_Release'].includes(word))
        return bind('xmemory', word === '_Ptr' ? 1170 : 1174, 'node-construction');
    const it = {list:81, forward_list:80, xtree:127, vector:225};
    if (word === '_Ptr' && it[h] && /(?:_Where|_First|_Last|_It|_Hint|_After|_Right)\.$/.test(prefix))
        return bind(h, it[h], 'container-iterator');
    if (['xhash', 'unordered_map', 'unordered_set'].includes(h)) {
        if (word === '_Mypair') {
            if (prefix.endsWith('_Vec.')) return bind('xhash', 263, 'bucket-vector');
            if (prefix.endsWith('_List.')) return bind('list', 1870, 'bucket-list');
            if (prefix.endsWith('_Traitsobj.')) return bind('xhash', 110, 'hash-traits');
        }
        if (word === '_Ptr' && /(?:_Hint|_First|_Last|_Bucket_lo|_Bucket_hi|_P[lL]ist|_Insert_before|_Inserted|_Next_inserted)\.$/.test(prefix))
            return bind('list', 81, 'bucket-list-iterator');
        if (h === 'xhash' && prefix.endsWith('->') && nodes.list[word])
            return bind('list', nodes.list[word], 'bucket-list-node');
    }
    if (h === 'utility' && (word === 'first' || word === 'second') && /(?:_Pr|_Right)\.$/.test(prefix))
        return bind(h, word === 'first' ? 517 : 518, 'pair-member');
    const field = containers[h]?.[word];
    if (field && /(?:_Myval2\.|_My_data\.|_Right_data\.|_Left_data\.|_Scary->|_Right_scary->|_Container->)$/.test(prefix))
        return {mode:'exact', evidence:'container-data', required:[location(line, h, field, word)]};
    const node = nodes[h]?.[word];
    if (node && prefix.endsWith('->') && !prefix.endsWith('this->'))
        return {mode:'exact', evidence:'node-link', required:[location(line, h, node, word)]};
    if (word === '_Myval2' && /_Mypair\.$/.test(prefix) && Object.hasOwn(containers, h)) {
        // Both empty and stateful first subobjects are possible. The evidence
        // is intentionally scoped to those instantiations.
        return {mode:'model', evidence:'compressed-pair-empty-and-stateful',
            required:[1544, 1571].map(n => location(line, 'xmemory', n, word))};
    }
}
module.exports = {location, specialization, member};
