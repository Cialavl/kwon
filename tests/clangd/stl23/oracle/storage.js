'use strict';
const {location} = require('./families');

// Fields named directly on *this in a specific class body. Restrict by source
// region as a name can occur in several specializations of the same template.
const fields = {
    expected: { _Value:[[250, 1138, 1209]], _Unexpected:[[250, 1213, 1210], [1240, 1928, 1929]] },
    any: { _Storage:[[112, 342, 374]] },
    variant: { _Head:[[364, 374, 348], [413, 423, 383]] },
    iterator: { _First:[[593, 832, 845]], _Second:[[596, 840, 846]] },
    xmemory: { _Value:[[2271, 2275, 2267]] },
    optional: { _Value:[[133, 180, 127]] },
    ranges: { _Val:[[205, 356, 361], [429, 498, 503], [530, 539, 544]] },
    '__msvc_ranges_to.hpp': { _Val:[[154, 286, 291]] },
    memory: { _Storage:[
        [2126, 2149, 2144], [2391, 2391, 2396], [2437, 2437, 2444],
        [2474, 2494, 2481], [2522, 2537, 2526], [2561, 2576, 2565],
        [2745, 2745, 2752], [2806, 2806, 2813], [2857, 2882, 2870], [2910, 2927, 2914],
    ] },
};
const states = ['No', 'Int', 'UInt', 'Long_long', 'ULong_long', 'Bool', 'Char',
    'Float', 'Double', 'Long_double', 'Pointer', 'CString', 'String', 'Custom'];

module.exports = function storage(line, h, n, word) {
    let dest = fields[h]?.[word]?.find(([lo, hi]) => n >= lo && n <= hi)?.[2];
    if (h === '__msvc_ranges_tuple_formatter.hpp' && n >= 306 && n <= 332) {
        const index = (n - 306) / 2;
        if (word === '_' + states[index] + '_state') dest = 374 + index;
    }
    if (dest) return {mode:'exact', evidence:'implicit-object:' + h + ':' + dest,
        required:[location(line, h, dest, word)]};
};
