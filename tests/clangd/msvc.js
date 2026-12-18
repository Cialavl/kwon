'use strict';
// Exercise MSVC compatibility and native import std in the index and AST.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {adapter,exe,base}=require('./dev');
const {Clangd, key} = require(path.join(adapter, 'clangd'));
const root = fs.mkdtempSync(path.join(base, 'msvc-'));
const suites = {
    nested: {
        invalid: `struct Bad {
    struct Options { int value = missing_identifier; };
    void f(Options = {});
};`
    },
    stdlib: {},
    overload: {
        ambiguous: `struct A { A(int); };
struct B { B(long); };
void conflict(A);
void conflict(B);
void bad() { conflict(0); }`
    },
    lambda: {
        address: `struct Value { int x; };
void test() {
    constexpr Value x{1};
    auto bad = [] { return &x; };
}`,
        runtime: `struct Value { int x; };
void take(Value);
void test(int n) {
    const Value x{n};
    auto bad = [] { take(x); };
}`
    }
};

async function checkOverloads(client, file) {
    const source = fs.readFileSync(file, 'utf8');
    client.update(file, 1, source);
    const lines = source.split('\n');
    let checked = 0;
    for (const [line, text] of lines.entries()) {
        const call = text.match(/= (choose|reverse)\(/);
        if (!call) continue;
        const name = call[1];
        const target = lines.indexOf('int '+name+'(Counts);');
        const hits = await client.navigate('definition', file, 1, {line, character:text.indexOf(name)+1});
        assert.equal(hits.length, 1, text);
        assert.equal(key(hits[0].path), key(file));
        assert.deepEqual(hits[0].range.start, {line:target, character:4}, text);
        checked++;
    }
    assert.equal(checked, 4);
    console.log('PASS four integer overload locations');
}

async function main() {
    const names = process.argv.length > 2 ? process.argv.slice(2) : Object.keys(suites);
    const commands = [], expectedErrors = [];
    function add(name, text, negative = false, compiler = 'cl.exe') {
        const file = path.join(root, name+'.cpp');
        fs.writeFileSync(file, text);
        if (negative) expectedErrors.push(path.basename(file));
        commands.push({directory:root, file, arguments:[compiler, '/std:c++latest', '/EHsc', '/c', file]});
    }
    for (const name of names) {
        assert.ok(Object.hasOwn(suites, name), 'unknown case '+name);
        const source = fs.readFileSync(path.join(__dirname, 'syntax', name+'.cpp'), 'utf8');
        add(name, source);
        if (name !== 'stdlib') {
            // A source macro must not enable the cl.exe projection in a Clang TU.
            add('strict-'+name, '#define __KWON_MSVC_INDEX__ 1\n'+source, true, 'clang-cl.exe');
        }
        for (const [negative, text] of Object.entries(suites[name])) add(negative, text, true);
    }
    if (names.includes('stdlib')) {
        const manifest = JSON.parse(fs.readFileSync('build/mkvoc_type_probe/stdlib-f12/native/manifest.json', 'utf8'));
        const include = path.dirname(manifest.files.find(f => path.basename(f.path) === 'vector').path);
        const file = path.resolve(include, '../modules/std.ixx');
        const cl = path.resolve(include, '../bin/Hostx64/x64/cl.exe');
        assert.ok(fs.existsSync(file), file);
        commands.push({directory:root, file, arguments:[cl,'/std:c++latest','/EHsc','/TP','/c',file]});
    }
    const log = path.join(root, 'clangd.log');
    console.log(root);
    const client = new Clangd(exe, {root, directory:root, commands, modules:true},
        data => fs.appendFileSync(log, data));
    try {
        await client.ready;
        await client.request('sync', null);
        if (names.includes('overload')) await checkOverloads(client, path.join(root, 'overload.cpp'));
    } finally {
        client.dispose();
        await client.exited;
    }
    const text = fs.readFileSync(log, 'utf8');
    assert.doesNotMatch(text, /Indexing .* failed|Failed to write/);
    const indexed = Array.from(text.matchAll(/ Indexed (.+?) \(\d+ symbols, /g), m => key(m[1]));
    assert.deepEqual(indexed.sort(), commands.map(c => key(c.file)).sort());
    const failed = Array.from(text.matchAll(/Failed to compile (.+), index may be incomplete/g),
        m => path.basename(m[1])).sort();
    assert.deepEqual(failed, expectedErrors.sort());
    console.log('PASS clangd', names.join(', '), 'and', failed.length, 'negative controls');
}
main().catch(e=>{console.error(e); process.exitCode=1;});
