'use strict';

// Read-only audit of the frozen decisions against the pre-existing dev archive.
// The archive labels are used for coverage counts only, after comparison.
const assert = require('node:assert/strict');
const path = require('node:path');
const fs = require('node:fs');
const {read} = require('../history/read');
const {load, compare} = require('./compare');
const lock = require('./lock.json');

const archive = path.join(__dirname, '../history/dev-20261220-3d6683c.json');
const alerts = new Set(['missing','incomplete','wrong','mixed','review-forbidden']);
const earlier = new Set(['wrong','partial','mixed','missing','model_wrong','model_mixed']);
const answers = load();
const {code, results, summary} = compare(archive);
assert.equal(code, 1);
assert.deepEqual(summary, require('./review/summary.json'));
const counts = {}, previous = {};
let deleted = 0;
read(archive, ({at, id, result, actual}) => {
    const row = answers[id-1];
    const state = results.get(at);
    if (earlier.has(result)) {
        assert.equal(row[3], 'line', at);
        assert(alerts.has(state), at);
        previous[state] = (previous[state] || 0) + 1;
    }
    if (row[3] === 'line' && row[2] === 'addressof') {
        assert.deepEqual(row[6], ['type_traits:1646:27']);
        assert.deepEqual(row[7], ['type_traits:1651:12']);
        if (actual.includes(row[7][0])) {
            assert.equal(state, 'mixed');
            deleted++;
        }
    }
    if (row[3] === 'line') counts[row[4]] = (counts[row[4]] || 0) + 1;
});
assert.deepEqual(previous, {mixed:87, incomplete:20, wrong:8, missing:3});
assert.deepEqual(counts, lock.handCounts);
assert.equal(deleted, 430);

for (const [file, n] of Object.entries({
    hand:lock.manual, pending:lock.unresolved, limited:lock.conditional,
    conflicts:lock.instanceConflicts, differences:summary.differences,
})) {
    const rows = fs.readFileSync(path.join(__dirname,'review',file+'.csv'),'utf8').trimEnd().split('\n').slice(1);
    assert.equal(rows.length,n,file);
    let last = 0;
    for (const text of rows) {
        const [,key,at,word] = /^"(\d+)","([^"]+)","(\w+)"/.exec(text);
        const id = Number(key);
        assert(id > last);
        last = id;
        const row = answers[id-1];
        assert.deepEqual(row.slice(0,3), [id,at,word]);
        if (file === 'hand' || file === 'conflicts') assert.equal(row[3],'line',at);
        if (file === 'differences') assert(text.includes('","'+results.get(at)+'","'),at);
    }
}
console.log({positions:results.size, previous, deleted, manual:lock.manual,
    pending:lock.unresolved, conditional:lock.conditional, differences:summary.differences});
