'use strict';

// Offline audit. A baseline build must never import this module.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const zlib = require('node:zlib');
const {hash, list} = require('./catalog');
const {read} = require('../history/read');
const spec = require('./source.json');
const {csv, header, unresolved, conditional} = require('./snapshot');

function grade(row, actual) {
    const [, at, , , mode, , required, forbidden, alternatives, allowed] = row;
    assert(!actual.includes(at), at);
    const targets = new Set(actual);
    const miss = required.filter(t => !targets.has(t));
    const bad = actual.filter(t => forbidden.includes(t));
    const rest = actual.filter(t => !required.includes(t) && !alternatives.includes(t) &&
        !allowed.includes(t) && !forbidden.includes(t));
    const owesOne = alternatives.length && !alternatives.some(t => targets.has(t));
    const absent = miss.length > 0 || Boolean(owesOne);
    const hit = required.length > miss.length || (alternatives.length && !owesOne);
    let state;
    if (mode === 'open') state = 'open';
    else if (mode === 'context') state = rest.length ? 'review-context' : 'context';
    else if (mode === 'none') state = actual.length ? 'unexpected' : 'none';
    else if (mode === 'optional') state = rest.length ? 'review-lexical' : 'optional';
    else if (!targets.size) state = 'missing';
    else if (mode === 'lower') {
        if (bad.length) state = hit ? 'mixed' : rest.length ? 'review-forbidden' : 'wrong';
        else state = absent ? 'incomplete' : 'partial-evidence';
    } else if (!hit && !bad.length && !rest.length) state = 'indirect-only';
    else if (!hit) state = 'wrong';
    else if (bad.length || rest.length) state = 'mixed';
    else if (absent) state = 'incomplete';
    else state = mode === 'model' ? 'model-match' : 'match';
    return {state, miss, owesOne:Boolean(owesOne), bad, rest};
}

function unpack(name, expected) {
    const content = zlib.gunzipSync(fs.readFileSync(path.join(__dirname, name)));
    assert.equal(hash(content), expected, name);
    return content.toString();
}

function load() {
    const lock = require('./lock.json');
    assert.equal(hash(fs.readFileSync(path.join(__dirname, 'source.json'))), lock.spec);
    const raw = unpack('answers.jsonl.gz', lock.digest);
    const points = list('positions');
    const rows = raw.trimEnd().split('\n').map(JSON.parse);
    assert.equal(rows.length, 297223);
    const counts = {};
    for (let i = 0; i < rows.length; i++) {
        const row = rows[i];
        assert.deepEqual(row.slice(0,3), points[i]);
        assert.equal(row[0], i + 1);
        counts[row[4]] = (counts[row[4]] || 0) + 1;
    }
    assert.deepEqual(counts, lock.counts);
    assert.equal(rows.filter(r => r[3] === 'line').length, lock.manual);
    assert.equal(rows.filter(r => unresolved(r[4])).length, lock.unresolved);
    assert.equal(rows.filter(r => conditional(r[4])).length, lock.conditional);
    return rows;
}

function compare(manifest, output) {
    const meta = JSON.parse(fs.readFileSync(manifest));
    assert.deepEqual(meta.headerHashes, spec.headers);
    assert.equal(meta.compiler, spec.compiler);
    assert.equal(meta.sdk, spec.sdk);
    assert.deepEqual(meta.probeFlags, spec.flags);
    assert.equal(meta.current.source, spec.source);
    assert.equal(meta.current.positions, 297223);
    assert.equal(meta.effectiveStandard, '/std:c++23preview');
    assert.equal(meta.failureCount, 0);
    const answers = load();
    const lock = require('./lock.json');
    const counts = {}, modes = {}, results = new Map();
    const alerts = [];
    const sources = {line:{}, rule:{}};
    read(manifest, ({id, at, word, actual}) => {
        const row = answers[id-1];
        assert.deepEqual(row.slice(0,3), [id, at, word]);
        const [, , , source, mode] = row;
        const {state, miss, owesOne, bad, rest} = grade(row, actual);
        results.set(at, state);
        counts[state] = (counts[state] || 0) + 1;
        modes[mode] ??= {};
        modes[mode][state] = (modes[mode][state] || 0) + 1;
        const group = sources[source];
        group[state] = (group[state] || 0) + 1;
        if (!['match','model-match','none','optional','open','context','partial-evidence'].includes(state)) {
            alerts.push([...row, state, actual, miss, owesOne ? row[8] : [], bad, rest]);
        }
    });
    assert.equal(results.size, answers.length);
    const summary = {baseline:lock.digest, archive:meta.content, counts, modes, sources,
        differences:alerts.length, pending:lock.unresolved, conditional:lock.conditional,
        ruleOnly:answers.length-lock.manual};
    if (output) {
        const ordered = rs => rs.sort((a,b) => a[0]-b[0]);
        fs.mkdirSync(output, {recursive:true});
        csv(path.join(output, 'differences.csv'), [
            [...header,'状态','实际','缺少','未命中等价组','命中禁止','其余候选'], ...ordered(alerts)]);
        fs.writeFileSync(path.join(output, 'summary.json'), JSON.stringify(summary, null, 2) + '\n');
    }
    // Never give a clean exit with incomplete evidence, even after all alerts
    // have been fixed. Conditional and model-only verdicts stay separate.
    const code = alerts.length ? 1 : summary.pending || summary.conditional || summary.ruleOnly ? 2 : 0;
    return {summary, results, code};
}

if (require.main === module) {
    try {
        const [, , manifest, output] = process.argv;
        const {summary, code} = compare(manifest, output);
        console.log(JSON.stringify(summary, null, 2));
        process.exitCode = code;
    } catch (error) {
        console.error(error);
        process.exitCode = 3;
    }
}
module.exports = {grade, compare, load};
