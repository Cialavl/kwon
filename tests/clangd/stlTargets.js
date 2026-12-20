'use strict';
// Replay the unresolved targets from the frozen MSVC run. Keep every candidate.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const {base, adapter, exe} = require('./dev');
const {Clangd, key} = require(path.join(adapter, 'clangd'));
const {read} = require('./stl23/history/read');
const {grade} = require('./stlRegression');
const plan = require('./stl23/f12-regression.json');
const checks = new Map(plan.cases.map(t => [t.at, t]));
const sha = f => crypto.createHash('sha256').update(fs.readFileSync(f)).digest('hex');
const diff = (a, b) => a.filter(t => !b.includes(t));

function evaluate(row, actual, probes) {
    if (probes) {
        // Keep the frozen verdict visible. Require every independently
        // witnessed target as well, without accepting arbitrary additions.
        const original = row.positive;
        const evidence = Object.keys(probes).filter(id => probes[id].rows[row.at]);
        const expected = [...new Set([...original,
            ...evidence.flatMap(id => probes[id].rows[row.at])])].sort();
        const excluded = row.negative || [];
        assert(!expected.some(t => excluded.includes(t)), row.at);
        const missing = diff(expected, actual);
        const extra = diff(actual, expected);
        const forbidden = actual.filter(t => excluded.includes(t));
        const status = !actual.length ? 'empty' : forbidden.length ? 'forbidden' :
            missing.length ? 'missing' : extra.length ? 'review' : 'exact';
        const originalExact = !diff(original,actual).length && !diff(actual,original).length;
        return {at:row.at, word:row.word, group:row.result, reason:row.reason,
            before:row.actual, original, originalExact, evidence, expected, excluded,
            actual, missing, extra, forbidden, status};
    }
    const related = row.result === 'inactive';
    // The watch list records observations. A match there only rules out
    // a change and must not promote a name to a verified binding.
    const observation = related && row.test?.group === 'watch' && !row.test.required;
    const original = related ? (row.test?.current || row.fixtures[0][1]) :
        row.positive || (row.reference.length ? row.reference : row.instance);
    const check = checks.get(row.at);
    const expected = check?.required || original;
    assert(expected.length, row.at);
    const excluded = [...new Set([...(check?.forbidden || []), ...(row.negative || [])])];
    assert(!expected.some(t => excluded.includes(t)), row.at);
    const missing = diff(expected, actual);
    const extra = diff(actual, expected);
    const forbidden = actual.filter(t => excluded.includes(t));
    const status = !actual.length ? 'empty' : forbidden.length ? 'forbidden' :
        missing.length ? 'missing' : extra.length ? 'review' : observation ? 'unchanged' : 'exact';
    return {at:row.at, word:row.word, group:row.result, reason:row.reason, before:row.actual,
        original, oldGrade:row.test && grade(row.test, actual).status,
        evidence:check?.verifiedBy || row.reason, expected, excluded,
        actual, missing, extra, forbidden, status};
}

async function run(vc, ucrt, option) {
    const general = option === '--general' || option === '--wrong';
    assert(vc && ucrt && (!option || option === '--related' || general),
        'stlTargets.js <MSVC include> <UCRT include> [--related|--wrong|--general]');
    const snapshot = require.resolve(general ? './stl23/history/dev-20261220-3fa4c35.json' :
        './stl23/history/dev-20261220-ff3263f.json');
    const meta = require(snapshot);
    const proof = general && require.resolve('./stl23/history/dev-20261220-stl125-evidence.json');
    const evidence = proof && require(proof);
    if (general) {
        assert.equal(evidence.snapshot,meta.sha256);
        assert.equal(evidence.libclang,meta.libclang);
    }
    const related = option === '--related';
    const root = fs.mkdtempSync(path.join(base, 'dev-stl-targets-'));
    console.log(root);
    const headers = new Map(), names = new Map(), groups = new Map();
    for (const [name, hash] of Object.entries(meta.headerHashes)) {
        const matches = [vc, ucrt, path.join(ucrt, 'sys')].map(dir => path.resolve(dir, name))
            .filter(f => fs.existsSync(f) && sha(f) === hash);
        assert.equal(matches.length, 1, name);
        headers.set(name, matches[0]);
        names.set(key(matches[0]), name);
    }
    let total = 0;
    read(snapshot, row => {
        if (general) {
            if (row.result !== 'wrong' && (option === '--wrong' ||
                !['mixed','partial'].includes(row.result))) return;
            assert(row.positive?.length && !row.positive.some(t=>row.negative?.includes(t)), row.at);
        } else if (related) {
            if (row.result !== 'inactive' || !(row.test || row.fixtures)) return;
        } else if (!['missing', 'wrong', 'model_wrong', 'mixed'].includes(row.result)) return;
        const [name] = row.at.split(':');
        if (!groups.has(name)) groups.set(name, []);
        groups.get(name).push(row);
        ++total;
    });
    assert.equal(total, general ? (option === '--wrong' ? 4 : 125) : related ? 127 : 662);
    const file = path.join(root, 'all.cpp');
    fs.writeFileSync(file, plan.includes.map(h => '#include <'+h+'>\r\n').join(''));
    assert.equal(sha(file), meta.current.source);
    const cl = path.resolve(vc,'../bin/Hostx64/x64/cl.exe');
    const commands = [{file,directory:root,arguments:[cl,...meta.args,file]}];
    const log = fs.createWriteStream(path.join(root, 'clangd.log'));
    let publish, idle, indexed = false, rest = '';
    const ready = new Promise(resolve => { publish = resolve; });
    const drained = new Promise(resolve => { idle = resolve; });
    const report = {binary:sha(exe), snapshot:meta.sha256, source:sha(file),
        fixture:sha(require.resolve('./stl23/f12-regression.json')), runner:sha(__filename),
        client:sha(path.join(adapter,'clangd.js')), total, complete:false, counts:{}, results:[]};
    const texts = new Map();
    function headerLines(name) {
        if (!texts.has(name))
            texts.set(name,fs.readFileSync(headers.get(name),'utf8')
                .replace(/^\uFEFF/,'').split(/\r?\n/));
        return texts.get(name);
    }
    if (general) report.evidence = sha(proof);
    const client = new Clangd(exe, {root, directory:root, commands}, chunk => {
        log.write(chunk);
        const lines = (rest + chunk).split('\n');
        rest = lines.pop();
        for (const l of lines) {
            if (l.includes('Published standard library navigation data')) publish();
            if (l.includes('Project index:')) indexed = true;
            if (indexed && l.includes('Background index idle')) idle();
        }
    });
    const token = {isCancellationRequested:false,onCancellationRequested:()=>({dispose(){}})};
    const exited = client.exited.then(code => { throw Error('dev clangd exited: '+code); });
    async function wait(promise) {
        let timer;
        try {
            return await Promise.race([promise, exited, new Promise((_, reject) => {
                timer = setTimeout(() => reject(Error('deadline')), 120000);
            })]);
        } finally { clearTimeout(timer); }
    }
    try {
        await wait(client.ready.then(()=>drained).then(()=>client.request('sync',null)));
        for (const [name, rows] of groups) {
            const header = headers.get(name);
            const text = fs.readFileSync(header,'utf8').replace(/^\uFEFF/,'').replace(/\r\n/g,'\n');
            const lines = text.split('\n');
            client.update(header, 1, text, false);
            await wait(ready);
            async function query(row) {
                const [, l, c] = row.at.split(':');
                const pos = {line:l-1, character:c-1};
                assert.equal(lines[l-1].slice(c-1, +c-1+row.word.length), row.word, row.at);
                const hits = await client.query('definition',header,1,pos,token);
                assert(Array.isArray(hits), row.at);
                const ranges = hits.map(({path:p,range:{start:s,end:e}}) =>
                    [names.get(key(p)) || key(p), s.line+1,s.character+1,e.line+1,e.character+1]);
                const targets = ranges.filter(([h,i,j,u,v]) =>
                    !(name===h && i===+l && j<=+c && (j===+c || u>+l || v>+c)));
                const actual = [...new Set(targets.map(t=>t.slice(0,3).join(':')))].sort();
                if (general) {
                    for (const [h,i,j,u,v] of ranges) {
                        assert(headers.has(h),row.at);
                        assert.equal(i,u,row.at);
                        assert.equal(headerLines(h)[i-1].slice(j-1,v-1),row.word,row.at);
                    }
                }
                return {...evaluate(row, actual, evidence?.probes), ranges};
            }
            for (let i=0; i<rows.length; i+=48) {
                for (const item of await wait(Promise.all(rows.slice(i,i+48).map(query)))) {
                    const k = item.group + '/' + item.status;
                    report.counts[k] = (report.counts[k] || 0) + 1;
                    report.results.push(item);
                }
            }
            client.close(header);
        }
        assert.equal(report.results.length, total);
        assert.equal(sha(exe),report.binary);
        assert.equal(sha(require.resolve('./stl23/f12-regression.json')),report.fixture);
        assert.equal(sha(__filename),report.runner);
        if (general) {
            assert.equal(sha(proof),report.evidence);
            assert.equal(new Set(report.results.map(row => row.at)).size,total);
            report.originalExact = report.results.filter(row => row.originalExact).length;
        }
        report.complete = true;
        console.log(report.counts);
        if (report.results.some(r=>!['exact','unchanged'].includes(r.status))) process.exitCode = 1;
    } finally {
        client.dispose();
        await client.exited;
        log.end();
        fs.writeFileSync(path.join(root, 'results.json'), JSON.stringify(report,null,1));
    }
}
if (require.main === module) run(...process.argv.slice(2)).catch(e=>{console.error(e);process.exitCode=3;});
