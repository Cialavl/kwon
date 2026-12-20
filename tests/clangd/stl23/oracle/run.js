'use strict';

// node run.js <SDK manifest> <new run label> reset|failures|reviewed|full
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {fileURLToPath, pathToFileURL} = require('node:url');
const {adapter, base, exe} = require('../../dev');
const {Clangd, key} = require(path.join(adapter, 'clangd'));
const {baseline, cohort} = require('./cohort');
const {hash} = require('./catalog');
const {headers} = require('./source.json');
const [, , manifest, label, scope, sequence = 'original'] = process.argv;
assert(['original', 'reverse-string'].includes(sequence));
assert(label && /^stl-[a-z0-9-]+$/.test(label));
const read = file => fs.readFileSync(file, 'utf8').replace(/^\uFEFF/, '');
const sha = file => hash(fs.readFileSync(file));
const {vc, files, byName} = JSON.parse(read(manifest));
const points = cohort(scope);
const root = path.join(base, label);
const put = (name, data) => fs.writeFileSync(path.join(root, name), JSON.stringify(data));
const clientPath = path.join(adapter, 'clangd.js');
const binary = sha(exe);
const original = baseline.current;
const orderBytes = require('node:zlib').gunzipSync(fs.readFileSync(path.join(__dirname,'order.json.gz')));
assert.equal(hash(orderBytes),'444c9a400f1c252ae318729ec6eba71c3fdc5b8a7cff1ff7004b937befce6ddb');
const order = new Map();
JSON.parse(orderBytes).forEach((ids, rank) => ids.forEach(id => order.set(id,rank)));
assert.deepEqual(files.map(entry => path.basename(entry.path).toLowerCase()), Object.keys(headers));
const names = new Map(Object.entries(byName).map(([name, file]) => [key(file), name]));
const groups = new Map();
for (const [id, at, word] of points) {
    const [name, l, c] = at.split(':');
    if (!groups.has(name)) groups.set(name, []);
    groups.get(name).push([+l, +c, word, order.get(id) ?? 2]);
}
const file = path.join(root, 'all.cpp');
const source = require('../f12-regression.json').includes.map(h => '#include <' + h + '>\r\n').join('');
const commands = [{file, directory:root, arguments:[path.resolve(vc, '../bin/Hostx64/x64/cl.exe'),
    '/nologo','/TP','/std:c++23','/MT','/EHsc','/utf-8','/permissive-','/c',file]}];
function check() {
    assert.equal(sha(exe), binary);
    assert.equal(sha(path.resolve(base, '../../../native/llvm-23.1.7-x64/bin/clangd.exe')), binary);
    assert.equal(sha(clientPath), original.client);
    assert.equal(hash(source), original.source);
    assert.equal(names.size, Object.keys(headers).length);
    for (const [name, digest] of Object.entries(headers)) assert.equal(sha(byName[name]), digest, name);
}
check();
fs.mkdirSync(root);
fs.mkdirSync(path.join(root, 'records'));
fs.writeFileSync(file, source);
put('freeze.json', {scope, sequence, binary, script:sha(__filename), adapter:sha(clientPath), source:sha(file),
    headers:hash(JSON.stringify(headers)), points:hash(JSON.stringify(points)), commands});
const progress = {start:new Date(), done:0, total:points.length, headers:0, failed:0, complete:false};
const log = fs.createWriteStream(path.join(root, 'clangd.log'));
let pending = '', indexed = false;
const ready = Promise.withResolvers(), idle = Promise.withResolvers();
const client = new Clangd(exe, {root, directory:root, commands}, chunk => {
    const lines = (pending + chunk).split('\n');
    pending = lines.pop();
    for (const l of lines) {
        if (!/textDocument\/(definition|symbolInfo)/.test(l) || /error|fail|stale|cancel/i.test(l))
            log.write(l + '\n');
        if (l.includes('Project index:')) indexed = true;
        if (indexed && l.includes('Background index idle')) idle.resolve();
        if (l.includes('Published standard library navigation data')) ready.resolve();
    }
});
const token = {isCancellationRequested:false, onCancellationRequested:() => ({dispose(){}})};
const stopped = client.exited.then(code => { throw Error('clangd exited ' + code); });
async function wait(promise, stage) {
    let timer;
    const timeout = new Promise((_, reject) => {
        timer = setTimeout(() => reject(Error('timeout ' + stage)), 210000);
    });
    try { return await Promise.race([promise, stopped, timeout]); }
    finally { clearTimeout(timer); }
}
function location(p, {start, end}) {
    const name = names.get(key(p)) || key(p).replace(key(root), '@workspace')
        .replace(key(path.resolve(exe, '../..')), '@clang').replaceAll('\\', '/');
    return [name, start.line + 1, start.character + 1, end.line + 1, end.character + 1];
}
const info = v => v?.uri ? location(fileURLToPath(v.uri), v.range) : null;
async function run() {
    await wait(client.ready.then(() => idle.promise).then(() => client.request('sync', null)), 'index');
    for (const entry of files) {
        const name = path.basename(entry.path).toLowerCase(), sites = groups.get(name);
        if (!sites) continue;
        const f = byName[name], uri = pathToFileURL(f).href;
        assert.equal(key(entry.path), key(f));
        const text = read(f).replaceAll('\r\n', '\n'), lines = text.split('\n');
        progress.active = name;
        put('progress.json', progress);
        client.update(f, 1, text, false);
        await wait(ready.promise, 'STL data');
        async function query([l,c,w]) {
            assert.equal(lines[l-1].slice(c-1, c-1+w.length), w, [name,l,c].join(':'));
            const position = {line:l-1, character:c-1};
            const [hits, symbols] = await Promise.all([
                client.query('definition', f, 1, position, token),
                client.request('textDocument/symbolInfo', {textDocument:{uri}, position}, token)
            ]);
            assert(Array.isArray(hits));
            return [l, c, w, hits.map(t => location(t.path, t.range)), (symbols || []).map(s =>
                [s.name,s.containerName,s.id,info(s.declarationRange),info(s.definitionRange)])];
        }
        const rows = [];
        sites.sort((a,b) => a[3] - b[3]);
        if (sequence === 'reverse-string' && name === 'xstring') sites.reverse();
        for (let i = 0; i < sites.length; i += 48) {
            const batch = await wait(Promise.all(sites.slice(i,i+48).map(query)), name + ' ' + i);
            rows.push(...batch);
            progress.done += batch.length;
            if (i % 960 === 0) put('progress.json', progress);
        }
        if (!client.diagnostics.has(uri)) await wait(client.request('sync', null), 'diagnostics');
        const diag = [...client.diagnostics.values()].find(d => key(fileURLToPath(d.uri)) === key(f) && d.version === 1);
        put('records/' + name + '.json', {name, rows, version:diag?.version,
            errors:diag?.diagnostics?.filter(d => d.severity === 1).map(d => [d.range.start,d.message])});
        progress.headers++;
        client.close(f);
        if (progress.headers % 25 === 0) console.log(name, progress.headers, progress.done);
    }
    assert.equal(progress.done, points.length);
    assert.equal(progress.headers, groups.size);
    check();
    assert.equal(sha(file), original.source);
    progress.complete = true;
    progress.end = new Date();
    delete progress.active;
    console.log(progress);
}
run().catch(error => {
    progress.failed++;
    progress.error = String(error);
    console.error(error);
    process.exitCode = 1;
}).finally(async () => {
    put('progress.json', progress);
    client.dispose();
    await client.exited;
    log.end();
});
