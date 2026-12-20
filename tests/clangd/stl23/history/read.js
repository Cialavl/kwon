'use strict';

// Read an archived dev run without the original SDK, build directory or clangd.
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const zlib = require('node:zlib');

const hash = bytes => crypto.createHash('sha256').update(bytes).digest('hex');

function read(manifest, visit) {
    const meta = JSON.parse(fs.readFileSync(manifest, 'utf8'));
    assert.equal(meta.format, 1);
    const archive = fs.readFileSync(path.join(path.dirname(manifest), meta.file));
    assert.equal(hash(archive), meta.sha256, 'archive checksum');
    const bytes = zlib.gunzipSync(archive);
    assert.equal(hash(bytes), meta.content, 'content checksum');
    const seen = new Set(), ids = new Set(), results = {}, raw = {};
    for (const text of bytes.toString('utf8').trimEnd().split('\n')) {
        const row = JSON.parse(text);
        const {id, at, ranges, actual, result} = row;
        assert(!seen.has(at) && !ids.has(id), at);
        seen.add(at);
        ids.add(id);
        const [file, line, column] = at.split(':');
        const hits = new Set();
        for (const [name, l, c, endLine, endColumn] of ranges) {
            if (name === file && l === +line && c <= +column &&
                (c === +column || endLine > l || endColumn > +column)) continue;
            hits.add([name, l, c].join(':'));
        }
        assert.deepEqual([...hits].sort(), actual, at);
        const kind = !ranges.length ? 'empty' : !hits.size ? 'self' : hits.size > 1 ? 'multi' : 'one';
        raw[kind] = (raw[kind] || 0) + 1;
        results[result] = (results[result] || 0) + 1;
        visit(row);
    }
    assert.equal(seen.size, meta.current.positions);
    assert.deepEqual(raw, meta.raw.raw);
    assert.deepEqual(results, meta.counts.result);
    return {positions:seen.size, raw, results};
}

if (require.main === module) {
    const [, , file, filter] = process.argv;
    const summary = read(file, row => {
        if (filter && (filter === row.at || filter === row.result)) console.log(JSON.stringify(row));
    });
    console.error(summary);
}

module.exports = {read};
