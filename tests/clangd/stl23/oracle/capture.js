'use strict';

// Preserve the exact raw response (including order, endpoints, self and
// empty) as a lossless delta against the immutable first run.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {cohort, original, baseline, review} = require('./cohort');
const {read} = require('../history/read');
const {hash} = require('./catalog');
const json = p => JSON.parse(fs.readFileSync(p));
const digest = x => hash(JSON.stringify(x));
function configuration(root, freeze) {
    const requested = freeze.commands[0].arguments.slice(1,-1);
    assert.deepEqual(requested, ['/nologo','/TP','/std:c++23','/MT','/EHsc','/utf-8','/permissive-','/c']);
    const effective = '--driver-mode=cl /nologo /MT /EHsc /utf-8 /permissive- /c /TP ' + baseline.effectiveStandard;
    const log = fs.readFileSync(path.join(root,'clangd.log'),'utf8');
    const plans = log.split('\n').filter(s => s.includes('--driver-mode=cl '));
    assert.equal(plans.length, json(path.join(root,'progress.json')).headers);
    const inferred = plans.filter(s => !s.includes(' ' + effective + ' "-resource-dir='));
    assert(inferred.every(s => s.includes(' ' + effective.replace(' /TP ', ' ') + ' "-resource-dir=')));
    const resources = require('./source.json').resources;
    for (const [name, expected] of Object.entries(resources)) {
        const file = name.startsWith('@workspace/') ? 'share/clang/Basic/Builtins.td' :
            name.slice('@clang/lib/clang/23/'.length);
        const bytes = fs.readFileSync(path.join(root, '.kwon/toolchain/clang/23-p1467', file));
        assert.equal(hash(bytes), expected, file);
    }
    return {requested, effective, inferred:inferred.length, resources:digest(resources)};
}
function raw(root, points) {
    const result = new Map(), diagnostics = {};
    const records = path.join(root, 'records');
    for (const entry of fs.readdirSync(records)) {
        const {name, version, errors, rows} = json(path.join(records, entry));
        assert.equal(entry, name + '.json');
        if (version !== 1 || !Array.isArray(errors)) diagnostics[name] = null;
        else if (errors.length) diagnostics[name] = errors.length;
        for (const [l,c,w,hits] of rows) {
            const at = [name,l,c].join(':');
            assert(!result.has(at), at);
            for (const [h,s,a,e,b] of hits) {
                assert(h && [s,a,e,b].every(x => Number.isInteger(x) && x > 0), at);
                assert(s < e || s === e && a <= b, at);
            }
            result.set(at, [w,hits]);
        }
    }
    assert.equal(result.size, points.length);
    const byID = [];
    for (const [id, at, word] of points) {
        const hit = result.get(at);
        assert.equal(hit?.[0], word, at);
        byID[id] = hit[1];
    }
    return {byID, diagnostics};
}
function capture(root) {
    const progress = json(path.join(root, 'progress.json'));
    const freeze = json(path.join(root, 'freeze.json'));
    const points = cohort(freeze.scope);
    assert.equal(progress.complete, true);
    assert.equal(progress.failed, 0);
    assert.equal(progress.done, points.length);
    assert.equal(freeze.points, digest(points));
    assert.equal(freeze.headers, digest(require('./source.json').headers));
    assert.equal(freeze.source, baseline.current.source);
    assert.equal(freeze.adapter, baseline.current.client);
    const {byID, diagnostics} = raw(root, points);
    const delta = [];
    read(original, ({id, at, actual, ranges}) => {
        if (review.has(id)) assert.deepEqual(review.get(id).old, actual, at);
        if (byID[id] && JSON.stringify(byID[id]) !== JSON.stringify(ranges))
            delta.push([id, byID[id]]);
    });
    delta.sort((a,b) => a[0]-b[0]);
    const {commands, ...meta} = freeze;
    return {...meta, baseline:baseline.content, config:configuration(root, freeze),
        progress, diagnostics, raw:digest(byID), delta};
}
if (require.main === module) {
    const [, , root, out] = process.argv;
    const result = capture(root);
    fs.writeFileSync(out, JSON.stringify(result) + '\n', {flag:'wx'});
    console.log(result.scope, result.progress.done, 'changed', result.delta.length, result.diagnostics);
}
module.exports = {capture, digest, configuration};
