'use strict';
// Exercise the same module provider and PCM from a background TU and an open file.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {adapter, exe, base} = require('./dev');
const {Clangd, key} = require(path.join(adapter, 'clangd'));

async function main() {
    const root = fs.mkdtempSync(path.join(base, 'native-modules-'));
    console.log(root);
    const commands = [];
    function source(name, text) {
        const file = path.join(root, name);
        fs.writeFileSync(file, text);
        commands.push({directory:root, file,
            arguments:['cl.exe', '/TP', '/std:c++latest', '/EHsc', '/c', file]});
        return file;
    }
    const api = source('api.ixx', `export module PublicAPI;
#define INTERNAL_MACRO 1
export inline int exposed() { return 1; }
int notExported();
module :private;
int privateOnly() { return 2; }
`);
    // A pp-import must occupy one logical line (C++23 [cpp.pre]).
    const text = `import \\
    PublicAPI;
#ifdef INTERNAL_MACRO
#error imported a macro
#endif
int value() { return exposed(); }
`;
    const good = source('good.cpp', text);
    source('hidden.cpp', 'import PublicAPI;\nint a = notExported();\n');
    source('private.cpp', 'import PublicAPI;\nint b = privateOnly();\n');
    // A linkage specification changes module attachment. Do not suppress
    // mismatched_owning_module in the MSVC command adapter.
    source('attachment.ixx', `export module Attachment;
export extern "C++" {
    struct Service { void matching(); void mismatched(); };
}
export void named();
`);
    source('matching.cpp', 'module Attachment;\nextern "C++" { void Service::matching() {} }\n');
    source('named.cpp', 'module Attachment;\nvoid Service::mismatched() {}\n');
    source('global.cpp', 'module Attachment;\nextern "C++" void named() {}\n');
    const log = path.join(root, 'clangd.log');
    const client = new Clangd(exe, {root, directory:root, commands, modules:true},
        data => fs.appendFileSync(log, data));
    try {
        await client.ready;
        await client.request('sync', null);
        client.update(good, 1, text);
        const hits = await client.navigate('definition', good, 1, {line:5, character:24});
        assert.equal(hits.length, 1);
        assert.equal(key(hits[0].path), key(api));
        assert.deepEqual(hits[0].range.start, {line:2, character:18});
        const outline = await client.query('outline', good, 1);
        assert.ok(outline.some(s => s.name === 'value'));
        assert.ok(!outline.some(s => ['notExported', 'privateOnly'].includes(s.name)));
    } finally {
        client.dispose();
        await client.exited;
    }
    const logs = fs.readFileSync(log, 'utf8');
    assert.doesNotMatch(logs, /Failed to build module|Scanning modules dependencies .* failed|Indexing .* failed/);
    const errors = Array.from(logs.matchAll(/Failed to compile (.+), index may be incomplete/g),
        m => path.basename(m[1])).sort();
    assert.deepEqual(errors, ['global.cpp', 'hidden.cpp', 'named.cpp', 'private.cpp']);
    assert.equal((logs.match(/ Indexed /g) || []).length, commands.length);
    assert.match(logs, /Built module PublicAPI to .*\.kwon[\\/]modules.*\.pcm/);
    assert.ok(!fs.existsSync(path.join(root,'.cache','clangd')));
    assert.ok(fs.existsSync(path.join(root,'.kwon','modules')));
    assert.equal(fs.readFileSync(good, 'utf8'), text);
    console.log('PASS native PCM, exported definition, line splice, macro isolation, visibility and module attachment');
}
main().catch(e => { console.error(e); process.exitCode = 1; });
