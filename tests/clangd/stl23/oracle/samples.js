'use strict';

// Build a separate index of concrete source locations. No LSP observations.
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const zlib = require('node:zlib');
const spec = require('./source.json');
const sha = bytes => crypto.createHash('sha256').update(bytes).digest('hex');

function sources() {
    const directory = path.resolve(__dirname, '../../../../tools/probes/sdk_samples');
    const files = fs.readdirSync(directory).filter(f => f.endsWith('.cpp') && f !== 'containers_inst.cpp').sort();
    const prefix = spec.includes.map(h => '#include <' + h + '>\r\n').join('');
    assert.equal(sha(prefix), spec.source);
    const samples = [];
    for (const file of files) {
        const sample = fs.readFileSync(path.join(directory, file), 'utf8').replace(/^\uFEFF/, '').replace(/\r\n?/g, '\n');
        for (const [model, type, char] of [['narrow','unsigned long long','char'], ['wide','long','wchar_t']]) {
            const code = prefix + '#define KWON_SDK_PREAMBLE\nusing KwonElement = ' + type +
                ';\nusing KwonChar = ' + char + ';\n' + sample;
            samples.push([file.slice(0, -4) + '-' + model, sha(code)]);
        }
    }
    return samples;
}

function collect(work) {
    const samples = sources();
    assert.equal(samples.length, 30);
    const locations = new Map();
    samples.forEach(([name, digest], i) => {
        const data = JSON.parse(fs.readFileSync(path.join(work, name + '.json')));
        assert.equal(digest, data.source, name);
        for (const [at, targets] of Object.entries(data.rows)) {
            if (!locations.has(at)) locations.set(at, new Map());
            const dests = locations.get(at);
            for (const target of targets) {
                if (!dests.has(target)) dests.set(target, []);
                dests.get(target).push(i);
            }
        }
    });
    const rows = [...locations.keys()].sort().map(at => [at, [...locations.get(at)].sort()]);
    const content = Buffer.from(JSON.stringify({samples, rows}) + '\n');
    console.log('samples', samples.length, 'locations', rows.length, 'digest', sha(content));
    return content;
}

if (require.main === module) {
    const data = collect(process.argv[2]);
    fs.writeFileSync(process.argv[3], zlib.gzipSync(data, {level:9}));
}
module.exports = {sources, collect};
