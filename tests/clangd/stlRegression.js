'use strict';
// Replay physical MSVC F12 positions. The historical index is comparison data only.
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const {adapter, exe, base} = require('./dev');
const {Clangd, key} = require(path.join(adapter, 'clangd'));
const plan = require('./stl23/f12-regression.json');
const hash = file => crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex');
const difference = (a, b) => a.filter(t => !b.includes(t));

function grade(test, actual) {
    const missing = difference(test.required || [], actual);
    // Equivalent definitions depend on include order. Keep the physical
    // differences in the report even when the declaration is interchangeable.
    if (test.anyOf && !test.anyOf.some(t => actual.includes(t))) missing.push(...test.anyOf);
    const forbidden = (test.forbidden || []).filter(t => actual.includes(t));
    const added = difference(actual, test.current);
    const removed = difference(test.current, actual);
    const changed = added.length + removed.length > 0;
    let status;
    if (!actual.length || missing.length || forbidden.length) status = 'failed';
    else if (test.verifiedBy) {
        const supported = [...(test.required || []), ...(test.anyOf || [])];
        status = difference(actual, supported).length ? 'review' : 'passed';
    }
    else if (test.group === 'watch') status = changed ? 'review' : 'pending';
    else if (added.some(t => !test.required.includes(t))) status = 'review';
    else status = 'passed';
    return {...test, actual, status, added, removed, missing, forbiddenHits:forbidden};
}

function prepare(manifest, cases) {
    const files = new Map();
    for (const {path:file} of manifest.files) {
        const name = path.basename(file).toLowerCase();
        if (!(name in plan.headers)) continue;
        assert(!files.has(name), 'Ambiguous MSVC header: ' + name);
        assert.equal(hash(file), plan.headers[name], 'MSVC header changed: ' + name);
        files.set(name, file);
    }
    assert.equal(files.size, Object.keys(plan.headers).length, 'Incomplete MSVC snapshot');
    const ids = new Set(), sites = new Set();
    const phases = [new Map(), new Map()];
    for (const t of cases) {
        assert(!ids.has(t.id) && !sites.has(t.at), 'Duplicate case ' + t.at);
        ids.add(t.id);
        sites.add(t.at);
        assert(['issue','watch','guard'].includes(t.group) && t.current.length);
        if (t.group !== 'watch') {
            assert(t.required.length && !t.required.some(k => t.forbidden.includes(k)), t.at);
        }
        if (t.partial) {
            assert(t.group === 'watch' && !t.verifiedBy && t.required.length, t.at);
            assert(!t.required.some(k => (t.forbidden || []).includes(k)), t.at);
        }
        if (t.verifiedBy) {
            const allowed = [...(t.required || []), ...(t.anyOf || [])];
            assert(allowed.length && !allowed.some(k => t.forbidden.includes(k)), t.at);
        }
        for (const k of [t.at, ...t.current, ...t.history, ...(t.required || []),
                         ...(t.anyOf || []), ...(t.forbidden || [])]) {
            const [header, l, c] = k.split(':');
            assert(files.has(header) && Number(l) > 0 && Number(c) > 0, k);
        }
        const [name, line, column] = t.at.split(':');
        const file = files.get(name), phase = phases[Number(t.group === 'guard')];
        if (!phase.has(file)) phase.set(file, []);
        phase.get(file).push({test:t, position:{line:line-1, character:column-1}});
    }
    return {files, phases};
}

function targets(hits, file, pos, files) {
    const before = (p,q) => p.line < q.line || (p.line === q.line && p.character < q.character);
    const result = new Set();
    for (const {path:target, range:{start,end}} of hits) {
        if (key(file) === key(target) && !before(pos, start) &&
            (before(pos, end) ||
             (pos.line === start.line && pos.character === start.character))) continue;
        const name = path.basename(target).toLowerCase();
        // Do not accept a different SDK's same-named file.
        const label = files.has(name) && key(files.get(name)) === key(target) ? name : key(target);
        result.add([label, start.line+1, start.character+1].join(':'));
    }
    return [...result].sort();
}

async function run() {
    const manifest = JSON.parse(fs.readFileSync(path.resolve(__dirname,
        '../../build/mkvoc_type_probe/stdlib-f12/native/manifest.json')));
    const {files, phases} = prepare(manifest, plan.cases);
    const root = fs.mkdtempSync(path.join(base, 'dev-stl-regression-'));
    console.log(root);
    const file = path.join(root, 'all.cpp');
    fs.writeFileSync(file, plan.includes.map(h => '#include <'+h+'>\r\n').join(''));
    const cl = path.resolve(manifest.vc, '../bin/Hostx64/x64/cl.exe');
    const commands = [{file,directory:root,arguments:[cl,'/nologo','/TP','/std:c++23',
        '/MT','/EHsc','/utf-8','/permissive-','/c',file]}];
    const log = fs.createWriteStream(path.join(root, 'clangd.log'));
    let publish, idle, indexed = false, rest = '';
    const stdlib = new Promise(resolve => { publish = resolve; });
    const drained = new Promise(resolve => { idle = resolve; });
    const report = {binary:hash(exe), fixture:hash(require.resolve('./stl23/f12-regression.json')),
        source:hash(file), counts:{}, complete:false, results:[]};
    const client = new Clangd(exe, {root, directory:root, commands}, chunk => {
        log.write(chunk);
        const lines = (rest + chunk).split('\n');
        rest = lines.pop();
        for (const l of lines) {
            if (l.includes('Project index:')) indexed = true;
            if (indexed && l.includes('Background index idle')) idle();
            if (l.includes('Published standard library navigation data')) publish();
        }
    });
    const token = {isCancellationRequested:false, onCancellationRequested:()=>({dispose(){}})};
    const exited = client.exited.then(code => { throw Error('dev clangd exited: '+code); });
    async function wait(promise, stage) {
        let timer;
        try {
            return await Promise.race([promise, exited, new Promise((_, reject) => {
                timer = setTimeout(() => reject(Error('Time limit: '+stage)), 120000);
            })]);
        } finally { clearTimeout(timer); }
    }
    try {
        await wait(client.ready.then(()=>drained).then(()=>client.request('sync',null)), 'index');
        for (const [phase, batch] of phases.entries()) {
            console.log(phase ? 'Previously fixed' : 'Issues and uncertain cases', batch.size, 'files');
            for (const [header, queries] of batch) {
                const text = fs.readFileSync(header,'utf8').replace(/^\uFEFF/,'').replace(/\r\n/g,'\n');
                const lines = text.split('\n');
                const version = phase + 1;
                client.update(header, version, text, false);
                await wait(stdlib, 'STL indexing');
                async function query({test,position}) {
                    const {line,character} = position;
                    assert.equal(lines[line].slice(character,character+test.word.length),test.word,test.at);
                    const hits = await client.query('definition',header,version,position,token);
                    return grade(test,targets(hits,header,position,files));
                }
                for (let j=0; j<queries.length; j+=64) {
                    const rows = await wait(Promise.all(queries.slice(j,j+64).map(query)), header);
                    for (const row of rows) {
                        report.results.push(row);
                        const k = row.group + '/' + row.status;
                        report.counts[k] = (report.counts[k] || 0) + 1;
                    }
                }
                client.close(header);
                fs.writeFileSync(path.join(root,'progress.json'),JSON.stringify({
                    completed:report.results.length,total:plan.cases.length,counts:report.counts}));
            }
        }
        assert.equal(report.results.length, plan.cases.length);
        report.complete = true;
        console.log(report.counts);
        if (report.results.some(t => t.status === 'failed')) process.exitCode = 1;
        else if (report.results.some(t => t.status === 'review')) process.exitCode = 2;
    } catch (err) {
        report.error = String(err);
        throw err;
    } finally {
        client.dispose();
        await client.exited;
        log.end();
        fs.writeFileSync(path.join(root,'results.json'), JSON.stringify(report,null,2));
    }
}

if (require.main === module) run().catch(err => { console.error(err); process.exitCode = 3; });
module.exports = {grade, targets};
