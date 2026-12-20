'use strict';

// Inspect one decision before looking at any archived answer.
const path = require('node:path');
const fs = require('node:fs');
const assert = require('node:assert/strict');
const zlib = require('node:zlib');
const {list, openSource, hash} = require('./catalog');
const spec = require('./source.json');
const lock = require('./lock.json');

const [key, paths, resource] = process.argv.slice(2);
const read = name => fs.readFileSync(path.join(__dirname, name));
assert.equal(hash(read('source.json')), lock.spec);
function unpack(name, expected) {
    const raw = zlib.gunzipSync(read(name));
    assert.equal(hash(raw), expected);
    return raw.toString();
}
const points = list('positions');
const point = points.find(([id, at]) => key === String(id) || key === at);
assert(point, 'Specify an ID or header:line:column');
const [id, at] = point;
const row = JSON.parse(unpack('answers.jsonl.gz',lock.digest).split('\n')[id-1]);
assert.deepEqual(row.slice(0,3), point);
const {samples, rows} = JSON.parse(unpack('samples.json.gz',spec.samples));
const instances = (new Map(rows).get(at) || []).map(([loc, refs]) => [loc,refs.map(i => samples[i][0])]);
const [, , word, source, mode, evidence, required, forbidden, alternatives, allowed] = row;
const fact = list('facts')[id-1];
assert.equal(fact[0], at);
console.log(JSON.stringify({id, at, word, source, mode, evidence, required, forbidden, alternatives,
    allowed, fact, instances}, null, 2));
if (paths) {
    const line = openSource(paths, resource);
    for (const pos of new Set([at, ...required, ...forbidden, ...alternatives, ...allowed,
        ...instances.map(([loc]) => loc)])) {
        const [h,n,c] = pos.split(':');
        const text = line(h,n);
        console.log(pos + '  ' + text.slice(0,c-1) + '【' + word + '】' + text.slice(+c-1+word.length));
    }
}
