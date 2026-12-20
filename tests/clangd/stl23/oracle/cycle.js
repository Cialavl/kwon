'use strict';

// Offline replay. Raw observations never write or change a manual decision.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {grade, load} = require('./compare');
const {cohort, review, original, baseline} = require('./cohort');
const {read} = require('../history/read');
const {digest} = require('./capture');
const {csv} = require('./snapshot');
const root = path.join(__dirname, 'review');
const equal = (a,b) => JSON.stringify(a) === JSON.stringify(b);
const format = hits => hits.map(t => t.join(':')).join(' | ') || '∅';
const inc = (obj, key) => obj[key] = (obj[key] || 0) + 1;

function targets(at, ranges) {
    const [h,l,c] = at.split(':');
    const hits = new Set();
    for (const [name,s,a,e,b] of ranges) {
        if (name === h && s === +l && a <= +c && (a === +c || e > s || b > +c)) continue;
        hits.add([name,s,a].join(':'));
    }
    return [...hits].sort();
}

function replay(runs, output) {
    const answers = load(), observations = [], hand = new Map(), last = new Map();
    const events = new Map(), history = [], scores = [], rejected = new Map();
    const additional = new Map();
    let outstanding = 0;
    const changes = [['轮次','编号','位置','标识符','原始范围','上次范围','当前范围','原判定','核实','依据','结果']];
    let previousFull;
    read(original, ({id,at,word,ranges,actual}) => {
        assert.deepEqual(answers[id-1].slice(0,3), [id,at,word]);
        assert.deepEqual(targets(at,ranges), actual);
        if (review.has(id)) assert.deepEqual(review.get(id).old, actual);
        observations[id] = ranges;
    });
    for (const name of fs.readdirSync(root).filter(f => /^check-\d+\.jsonl$/.test(f))) {
        for (const text of fs.readFileSync(path.join(root,name),'utf8').trimEnd().split('\n')) {
            const event = JSON.parse(text);
            const {id,at,word,run,reason} = event;
            assert.deepEqual(answers[id-1].slice(0,3), [id,at,word]);
            assert(reason.trim().length && !events.has(run + '/' + id), text);
            events.set(run + '/' + id, event);
        }
    }
    for (const run of runs) {
        assert(/^[a-z0-9-]+$/.test(run) && !history.includes(run));
        const record = JSON.parse(fs.readFileSync(path.join(root,run + '.json')));
        const {scope,progress,delta,diagnostics} = record;
        const points = cohort(scope);
        assert.equal(record.baseline, baseline.content);
        assert.equal(record.source, baseline.current.source);
        assert.equal(record.adapter, baseline.current.client);
        assert.equal(record.config.resources,digest(require('./source.json').resources));
        assert(record.config.effective.endsWith(' ' + baseline.effectiveStandard));
        assert.equal(record.headers, digest(require('./source.json').headers));
        assert.equal(record.points, digest(points));
        assert(progress.complete && !progress.failed && progress.done === points.length);
        const changed = new Map(delta);
        assert.equal(changed.size, delta.length);
        const byID = [], errors = [], counts = {}, labels = {};
        const exportRows = output && scope === 'full' && run === runs.at(-1);
        const verdicts = [['编号','位置','标识符','来源','原始目标','当前目标','原分','判定','依据']];
        const semantic = scope === 'full' ? [] : null;
        const score = {run,scope,checked:points.length,comparedToOriginal:delta.length,
            changedTargets:0,comparedToPrevious:0,unreviewed:0,failed:0,counts,errors,raw:{}};
        const seenHeaders = new Set();
        for (const [id,at,word] of points) {
            const row = answers[id-1], item = review.get(id);
            const header = at.split(':')[0];
            if (!seenHeaders.has(header)) {
                const count = Object.hasOwn(diagnostics, header) ? diagnostics[header] : 0;
                if (count !== (baseline.diagnostics[header] || 0)) errors.push([header, count]);
                seenHeaders.add(header);
            }
            const first = observations[id];
            const now = byID[id] = changed.get(id) || first;
            if (changed.has(id)) assert(!equal(first, now), at);
            changed.delete(id);
            const prev = last.get(id) || {run:'original', value:first};
            const moved = !equal(prev.value, now);
            const actual = targets(at, now);
            inc(score.raw,!now.length ? 'empty' : !actual.length ? 'self' : actual.length === 1 ? 'one' : 'multi');
            if (!equal(first,now) && !equal(targets(at,first),actual)) score.changedTargets++;
            const g = grade(row, actual);
            const event = events.get(run + '/' + id);
            let pending = false;
            if (event) {
                assert(moved, at);
                assert.equal(event.prev, prev.run, at);
                assert.deepEqual(event.before, prev.value, at);
                assert.deepEqual(event.after, now, at);
                events.delete(run + '/' + id);
                assert(['修复','限定修复','所属声明','等价','历史错误','回退','仍有问题'].includes(event.decision));
                if (['回退','仍有问题'].includes(event.decision)) {
                    rejected.set(id,event.decision);
                } else {
                    if (event.additionalRequired) {
                        assert(event.decision === '历史错误' && (item?.priority === 8 || row[4] === 'model'), at);
                        const more = additional.get(id) || new Set();
                        for (const target of event.additionalRequired) {
                            assert(actual.includes(target) && !row[7].includes(target), at);
                            more.add(target);
                        }
                        additional.set(id, more);
                    }
                    rejected.delete(id);
                    hand.set(id, {value:event.after, event});
                }
            }
            if (moved) {
                score.comparedToPrevious++;
                if (!event) {
                    score.unreviewed++;
                    outstanding++;
                    rejected.set(id,'变化待核实');
                    pending = true;
                }
                last.set(id, {run, value:now});
            }
            const accepted = hand.get(id);
            const known = item && item.priority <= 4;
            const verified = accepted && equal(accepted.value, now);
            const more = additional.get(id);
            const againstReview = item && (item.forbidden.some(t => actual.includes(t) &&
                !(row[4] === 'model' && more?.has(t))) ||
                item.missing.some(t => !actual.includes(t)));
            const initial = ['match','none','model-match','context','partial-evidence','optional','open'].includes(g.state);
            const owner = verified && accepted.event.decision === '所属声明' &&
                ['none','open'].includes(row[4]) && actual.length === 1 &&
                actual[0].startsWith(at.slice(0,at.lastIndexOf(':')+1));
            // A newly proved specialization can strengthen an incomplete
            // answer, but never replace an existing requirement or ban.
            const extended = more && equal(actual, [...row[6], ...more].sort());
            let status;
            if (pending) status = '变化待核实';
            else if (rejected.has(id)) status = rejected.get(id);
            else if (verified && !againstReview && !g.bad.length && !g.miss.length &&
                !g.owesOne && (more ? extended : initial || owner)) status = '变化已核实';
            else if (accepted || !equal(first, now)) status = '违反手工结论';
            else if (known) status = '原问题仍在';
            else if (item?.priority === 5) status = '属性落点未变';
            else if (item?.priority === 6) status = '间接落点未变';
            else if (item?.priority === 8 || row[3] !== 'line') status = '原观测未变';
            else if (initial) status = '符合原手工判据';
            else status = '违反手工结论';
            if (rejected.has(id) || ['违反手工结论','原问题仍在'].includes(status)) score.failed++;
            inc(counts,status);
            const source = verified ? '变化已手工核实' :
                item?.priority === 6 ? '已核实间接落点' :
                row[3] === 'line' && item?.priority !== 8 ? '原手工判据' : 'clangd 原观测';
            inc(labels,source);
            if (semantic) semantic[id] = now.length === 0 ? 'empty' : actual.length === 0 ? 'self' : actual;
            if (exportRows) verdicts.push([id,at,word,source,targets(at,first),actual,g.state,
                status,accepted?.event.reason || item?.reason || (row[3] === 'line' ? row[5] : '')]);
            if (moved) changes.push([run,id,at,word,format(first),format(prev.value),format(now),
                g.state,event?.decision || '',event?.reason || '',status]);
        }
        assert.equal(changed.size, 0);
        assert.equal(seenHeaders.size, progress.headers);
        assert.equal(digest(byID), record.raw);
        score.outstanding = outstanding;
        score.passed = !score.failed && !errors.length && !outstanding && scope === 'full';
        score.labels = labels;
        if (semantic) {
            score.normalized = digest(semantic);
            score.stable = Boolean(score.passed && previousFull?.passed &&
                previousFull.binary === record.binary && previousFull.normalized === score.normalized);
            previousFull = {...score, binary:record.binary};
        }
        if (exportRows) {
            for (const [id,item] of review)
                if (item.priority === 7)
                    verdicts.push([id,item.at,item.word,'配置排除',item.old,'','未发请求','忽略',item.reason]);
            assert.equal(verdicts.length, answers.length+1);
            fs.mkdirSync(output,{recursive:true});
            csv(path.join(output,'positions.csv'),verdicts);
        }
        scores.push(score);
        history.push(run);
    }
    for (const event of events.values()) assert(!history.includes(event.run), event.at);
    if (output) {
        fs.mkdirSync(output, {recursive:true});
        csv(path.join(output,'changes.csv'),changes);
        fs.writeFileSync(path.join(output,'scores.json'), JSON.stringify(scores,null,2) + '\n');
    }
    return scores;
}
if (require.main === module) {
    const [, , destination, ...runs] = process.argv;
    const series = path.join(root,'series.json');
    if (fs.existsSync(series)) {
        const {runs:history, files} = JSON.parse(fs.readFileSync(series));
        for (const [file, expected] of Object.entries(files)) {
            assert.equal(require('./catalog').hash(fs.readFileSync(path.join(root,file))), expected, file);
        }
        if (!runs.length) runs.push(...history);
        assert.deepEqual(runs.slice(0,history.length),history,'prior reviews must be replayed in order');
    }
    assert(runs.length && destination, 'expected output directory and run list');
    const results = replay(runs,destination);
    console.log(results.at(-1));
    if (!results.at(-1).stable) process.exitCode = 1;
}
module.exports = {replay};
