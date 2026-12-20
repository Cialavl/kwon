'use strict';

// Answer construction is separate from evaluation. The earlier guard set
// can contribute partial constraints but cannot close an unresolved case.
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const zlib = require('node:zlib');
const spec = require('./source.json');
const {location:targetLocation} = require('./families');
const rules = require('./rules');
const {imports} = require('./equivalence');
const hash = bytes => crypto.createHash('sha256').update(bytes).digest('hex');
const file = name => path.join(__dirname, name);
const read = name => fs.readFileSync(file(name));
const split = at => at.split(':');
const unique = xs => [...new Set(xs)].sort();

function list(key) {
    const bytes = zlib.gunzipSync(read(key + '.jsonl.gz'));
    assert.equal(hash(bytes), spec[key], key);
    return bytes.toString().trimEnd().split('\n').map(JSON.parse);
}

function openSource(paths, resource) {
    const files = JSON.parse(fs.readFileSync(paths)).byName;
    const headers = new Map();
    for (const [name, fingerprint] of Object.entries({...spec.headers, ...spec.resources})) {
        const src = name.startsWith('@workspace/') ? path.join(resource, 'share/clang/basic/builtins.td') :
            name.startsWith('@clang/') ?
            path.join(resource, name.slice('@clang/lib/clang/23/'.length)) : files[name];
        const bytes = fs.readFileSync(src);
        assert.equal(hash(bytes), fingerprint, name);
        headers.set(name, bytes.toString('utf8').replace(/^\uFEFF/, '').split(/\r?\n/));
    }
    return (name, line) => {
        if (line === 0) return headers.get(name);
        const row = headers.get(name)?.[+line - 1];
        assert(row !== undefined, name + ':' + line);
        return row;
    };
}

function checkToken(line, at, word) {
    const [h, n, c] = split(at);
    const row = line(h, n);
    assert.equal(row.slice(+c - 1).match(/^\w+/)?.[0], word, at);
    assert(!/\w/.test(row.charAt(+c - 2)), at);
}

function author(points, line) {
    const decisions = new Map(), index = new Map();
    for (const [, at, word] of points) {
        checkToken(line, at, word);
        const key = at.slice(0, at.lastIndexOf(':')) + ':' + word;
        if (!index.has(key)) index.set(key, []);
        index.get(key).push(at);
    }
    function rule(file) {
        return (word, sites, targets, evidence, mode = 'exact', prefix, excluded = []) => {
            function locate(target) {
                const [h, n, col] = typeof target === 'number' ? [file, target] : split(target);
                if (col) {
                    checkToken(line, target, word);
                    return target;
                }
                return targetLocation(line, h, n, word);
            }
            const required = unique(targets.map(locate)), forbidden = unique(excluded.map(locate));
            for (const n of sites) {
                const key = [file, n, word].join(':');
                const matches = (index.get(key) || []).filter(at =>
                    !prefix || prefix.test(line(file, n).slice(0, +split(at)[2] - 1)));
                assert(matches.length, key);
                for (const at of matches) {
                    assert(!decisions.has(at), at);
                    if (mode === 'oneOf') decisions.set(at, {mode, evidence, alternatives:required, forbidden});
                    else if (mode === 'context' || mode === 'optional') decisions.set(at, {mode, evidence, allowed:required});
                    else decisions.set(at, {mode, evidence, required, forbidden});
                }
            }
        };
    }
    require('./decisions')(rule);
    require('./integer')(rule);
    require('./allocators')(rule);
    require('./values')(rule);
    require('./dispatch')(rule);
    require('./headers')(rule);
    require('./syntax')(rule);
    require('./receivers')(rule);
    return decisions;
}

function generate(paths, resource) {
    const points = list('positions'), facts = list('facts');
    const enabled = new Map(list('internal').map(([at, kind, decls]) => [at, {kind, decls}]));
    assert.equal(points.length, 297223);
    assert.equal(facts.length, points.length);
    const line = openSource(paths, resource), manual = author(points, line);
    const reconcile = require('./evidence').evidence(read, hash);
    const rows = [], counts = {}, seen = new Set();
    for (let i = 0; i < points.length; ++i) {
        const [id, at, word] = points[i], [location, kind, decls] = facts[i];
        assert.equal(at, location);
        assert.equal(id, i + 1);
        assert(!seen.has(at), at);
        seen.add(at);
        for (const [, start, body] of decls) {
            if (start) checkToken(line, start, word);
            if (body) checkToken(line, body, word);
        }
        let verdict = manual.get(at) || rules({at, word, kind, decls, line});
        if (verdict.evidence === 'erased-argument' && enabled.has(at)) {
            const active = rules({at, word, ...enabled.get(at), line});
            if (active.mode === 'exact' && active.required[0] !== at)
                verdict = {mode:'optional', evidence:'internal-check:' + active.evidence, allowed:active.required};
        }
        verdict = reconcile(points[i], verdict, t => checkToken(line, t, word));
        const {mode, evidence, required = [], forbidden = [], alternatives = []} = verdict;
        assert(['exact', 'model', 'lower', 'none', 'open', 'oneOf', 'optional', 'context'].includes(mode), at);
        assert.equal(alternatives.length > 0, mode === 'oneOf', at);
        assert.equal(required.length > 0, ['exact', 'model', 'lower'].includes(mode), at);
        assert(!required.includes(at) && !required.some(t => forbidden.includes(t)), at);
        const extra = (mode === 'exact' && ['crt-typedef', 'TYPE_REF/TYPEDEF_DECL', 'TYPE_REF/STRUCT_DECL',
            'DECL_REF_EXPR/FUNCTION_DECL'].includes(evidence))
            || evidence.startsWith('win64:') || evidence === 'redeclaration:abs'
            ? imports(line, word, required[0]) : verdict.allowed || [];
        const allowed = extra.filter(t => t !== at && !(evidence === 'global-type-info' &&
            /^(?:vcruntime_typeinfo|eh)\.h:/.test(at)));
        if (hVariant(at, word, required)) allowed.push('variant:1024:20');
        if (word === 'reset' && at.startsWith('optional:') && +split(at)[1] >= 358)
            allowed.push('optional:697:20');
        if (word === '_Mbstatet' && /^(?:iosfwd|__msvc_string_view\.hpp):/.test(at))
            allowed.push('cstdio:33:13', 'cwchar:29:13');
        if (word === 'lconv' && manual.has(at)) allowed.push('clocale:21:25');
        if (word === 'type_info' && manual.has(at)) allowed.push('vcruntime_typeinfo.h:137:30');
        if (word === 'get' && /^memory:(1912|1949):/.test(at)) allowed.push('memory:1787:20');
        assert(!allowed.includes(at) && !allowed.some(t => forbidden.includes(t)), at);
        assert(!alternatives.includes(at) && !alternatives.some(t => forbidden.includes(t)), at);
        for (const t of [...required, ...forbidden, ...alternatives, ...allowed]) checkToken(line, t, word);
        const source = manual.has(at) ? 'line' : 'rule';
        counts[mode] = (counts[mode] || 0) + 1;
        rows.push(JSON.stringify([id, at, word, source, mode, evidence, unique(required), unique(forbidden),
            unique(alternatives), unique(allowed)]));
    }
    const bytes = Buffer.from(rows.join('\n') + '\n');
    return {bytes, counts, manual:manual.size};
}

function hVariant(at, word, required) {
    const [h, n] = split(at);
    return h === 'variant' && word === '_Storage' && +n >= 1007 && +n <= 1144 && required.length === 1;
}

if (require.main === module) {
    const [, , paths, resource, output] = process.argv;
    const {bytes, counts, manual} = generate(paths, resource);
    console.log({counts, manual, digest:hash(bytes)});
    if (output) fs.writeFileSync(output, zlib.gzipSync(bytes, {level:9}));
}

module.exports = {generate, list, hash, openSource};
