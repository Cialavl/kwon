'use strict';

// No history reader here. The scratch manifest is used only as a map of SDK paths.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const zlib = require('node:zlib');
const {hash, list, generate, openSource} = require('./catalog');
const {collect} = require('./samples');
const spec = require('./source.json');
const rules = require('./rules');
const header = ['编号','位置','标识符','来源','范围','依据','必须','禁止','至少一个','允许附带'];
const unresolved = mode => ['open','lower','context'].includes(mode);
const conditional = mode => ['optional','model'].includes(mode);

function csv(filename, rows) {
    function encode(v) {
        const str = Array.isArray(v) ? v.join(' | ') : String(v);
        return '"' + str.replaceAll('"', '""').replace(/\r?\n/g, ' ') + '"';
    }
    fs.writeFileSync(filename, '\uFEFF' + rows.map(r => r.map(encode).join(',')).join('\n') + '\n');
}

function verifyInputs(work, points) {
    const read = name => fs.readFileSync(path.join(work, name));
    const facts = read('facts.jsonl').toString().trimEnd().split('\n').map(JSON.parse);
    const byLocation = new Map(facts.map(row => [row[0], row]));
    assert.equal(facts.length, points.length);
    assert.equal(byLocation.size, points.length);
    const ordered = points.map(([,at]) => JSON.stringify(byLocation.get(at))).join('\n') + '\n';
    assert.equal(hash(ordered), spec.facts);
    assert.equal(hash(read('internal.jsonl')), spec.internal);
    assert.equal(hash(collect(work)), spec.samples);
    assert.deepEqual(JSON.parse(read('namespaces.json')), spec.namespaces);
    const resources = Object.fromEntries(Object.entries(spec.resources).filter(([h]) => h.startsWith('@clang/')));
    assert.deepEqual(JSON.parse(read('resource.json')), resources);
}

function snapshot(paths, resource, output, work) {
    if (work) verifyInputs(work, list('positions'));
    const {bytes, counts, manual} = generate(paths, resource);
    const read = name => fs.readFileSync(path.join(__dirname, name));
    const line = openSource(paths, resource);
    const facts = list('facts');
    const samples = zlib.gunzipSync(read('samples.json.gz'));
    assert.equal(hash(samples), spec.samples);
    const bindings = new Map(JSON.parse(samples).rows);
    const hand = [], pending = [], conflicts = [], limited = [];
    const handCounts = {};
    for (const text of bytes.toString().trimEnd().split('\n')) {
        const row = JSON.parse(text);
        const [id, at, word, source, mode] = row;
        const observed = (bindings.get(at) || []).map(([target]) => target);
        if (unresolved(mode)) pending.push([...row, observed]);
        if (conditional(mode)) limited.push(row);
        if (source !== 'line') continue;
        handCounts[mode] = (handCounts[mode] || 0) + 1;
        hand.push(row);
        const [,kind,decls] = facts[id-1];
        const base = rules({at,word,kind,decls,line});
        if (base.mode === 'exact' && observed.some(t => !base.required.includes(t))) {
            conflicts.push([...row,base.required,observed]);
        }
    }
    assert.equal(hand.length, manual);
    const lock = {spec:hash(read('source.json')), digest:hash(bytes), counts, manual, handCounts,
        instanceConflicts:conflicts.length, unresolved:pending.length, conditional:limited.length};
    const review = path.join(output, 'review');
    fs.mkdirSync(review, {recursive:true});
    fs.writeFileSync(path.join(output, 'answers.jsonl.gz'), zlib.gzipSync(bytes,{level:9}));
    fs.writeFileSync(path.join(output, 'lock.json'), JSON.stringify(lock,null,2) + '\n');
    csv(path.join(review,'hand.csv'), [header,...hand]);
    csv(path.join(review,'conflicts.csv'), [[...header,'原始规则目标','具体实例绑定'],...conflicts]);
    csv(path.join(review,'pending.csv'), [[...header,'实例观察（不代表完整答案）'],...pending]);
    csv(path.join(review,'limited.csv'), [header,...limited]);
    return lock;
}

if (require.main === module) console.log(snapshot(...process.argv.slice(2)));
module.exports = {snapshot, csv, header, unresolved, conditional};
