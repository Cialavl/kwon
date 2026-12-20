'use strict';

const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const {hash, list} = require('./catalog');
const original = path.join(__dirname, '../history/dev-20261220-3d6683c.json');
const baseline = require(original);
assert.equal(baseline.content, '35f4624b140f6ac54ff3e8bc80817300d7cb69d72ee39a60d9763fc8bd72dc3c');
const bytes = fs.readFileSync(path.join(__dirname, 'review/priority-869.csv'));
assert.equal(hash(bytes), 'e0f5160c126cce48cd834c41630c88345a2bf747e044612b90e45276482d5cd9');
const review = new Map();
const targets = field => field ? field.split(' | ').sort() : [];
for (const line of bytes.toString().trim().split(/\r?\n/).slice(1)) {
    const fields = line.slice(1, -1).split('","');
    assert.equal(fields.length, 20);
    const [priority, id, at, word, , verdict, , , , reason] = fields;
    review.set(+id, {at, word, verdict, reason, priority:+priority, old:targets(fields[12]),
        forbidden:targets(fields[14]), missing:targets(fields[15])});
}
assert.equal(review.size, 869);
const scopes = {reset:3, failures:632, reviewed:861, full:297215};
function cohort(scope) {
    const tracked = scope === 'tracked';
    const follow = scope.startsWith('after-');
    const prior = follow && scope.slice('after-'.length);
    if (follow) assert(/^[a-z0-9-]+$/.test(prior));
    const changed = new Set(follow ? require('./review/' + prior + '.json').delta.map(d => d[0]) : []);
    // Keep restored observations even if their raw response has returned
    // to the original. Bind this selection to the archived review series.
    if (tracked)
        for (const id of require('./review/series.json').reviewed) changed.add(id);
    const extra = [...changed].filter(id => !review.has(id)).length;
    const selected = [];
    for (const point of list('positions')) {
        const [id, at, word] = point;
        const item = review.get(id);
        if (item) assert.deepEqual([item.at, item.word], [at, word]);
        // Only for the frozen default SDK configuration. Never send either
        // an F12 or a symbolInfo request for the erased assertion arguments.
        if (item?.priority === 7) continue;
        if (scope === 'full' || changed.has(id) || item && (tracked || follow || scope === 'reviewed' ||
            scope === 'failures' && item.priority <= 4 ||
            scope === 'reset' && item.priority === 1)) selected.push(point);
    }
    assert.equal(selected.length, follow || tracked ? scopes.reviewed + extra : scopes[scope], scope);
    return selected;
}
module.exports = {original, baseline, review, cohort};
