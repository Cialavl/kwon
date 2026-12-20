'use strict';

const assert = require('node:assert/strict');
const zlib = require('node:zlib');
const spec = require('./source.json');
const {sources} = require('./samples');

function evidence(read, hash) {
    const sample = zlib.gunzipSync(read('samples.json.gz'));
    assert.equal(hash(sample), spec.samples);
    const {samples, rows} = JSON.parse(sample);
    assert.deepEqual(samples, sources());
    const probes = new Map(rows);
    assert.equal(probes.size, rows.length);
    const bytes = read('../f12-regression.json');
    assert.equal(hash(bytes), spec.guards);
    // Only explicit constraints can narrow an open question. Do not load
    // history/current or infer exclusions from an incomplete set of examples.
    const guards = new Map();
    for (const {at, word, id, required, forbidden, verifiedBy, partial, group} of JSON.parse(bytes).cases) {
        if (required?.length && (verifiedBy || partial || group === 'guard' || group === 'issue')) {
            guards.set(at, {word, id, required, forbidden:forbidden || [], why:verifiedBy || partial || group});
        }
    }

    return function reconcile(point, verdict, check) {
        const [id, at, word] = point;
        const guard = guards.get(at);
        const bindings = probes.get(at) || [];
        const outside = [];
        for (const [target, ids] of bindings) {
            check(target);
            assert(target !== at && ids.length > 0);
            assert(ids.every(i => Number.isInteger(i) && i >= 0 && i < samples.length));
            if (!verdict.required?.includes(target)) outside.push(target);
        }
        if (guard) {
            assert.equal(guard.id, id);
            assert.equal(guard.word, word);
            const missing = guard.required.filter(t => ![verdict.required, verdict.allowed, verdict.alternatives]
                .some(xs => xs?.includes(t)));
            assert(!guard.forbidden.some(t => verdict.required?.includes(t)), at);
            if (verdict.mode === 'open') {
                assert(!outside.some(t => guard.forbidden.includes(t)), at);
                return {mode:'lower', evidence:'guard:' + guard.why, required:guard.required, forbidden:guard.forbidden};
            }
            assert(!missing.length, 'guard conflict ' + at);
        }
        // Implicit instantiations can refer to the parameter in a prototype;
        // the declaration in the function body takes precedence. Likewise the
        // first call of a compiler builtin does not declare the builtin.
        if (outside.length && verdict.mode === 'exact' && !verdict.evidence.endsWith('/PARM_DECL') &&
            verdict.evidence !== 'builtin-spelling') {
            return {mode:'open', evidence:'conflicting-instance:' + verdict.evidence};
        }
        return verdict;
    };
}

module.exports = {evidence};
