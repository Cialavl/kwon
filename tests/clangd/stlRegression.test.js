'use strict';
const assert = require('node:assert/strict');
const test = require('node:test');
const {grade} = require('./stlRegression');
const {cases} = require('./stl23/f12-regression.json');

test('confirmed targets stay required and new candidates need review', () => {
    for (const t of cases.filter(t => t.verifiedBy)) {
        const required = t.required || [];
        const baseline = required.concat((t.anyOf || []).slice(0, 1));
        assert.equal(grade(t, baseline).status, 'passed', t.at);
        for (const target of required) {
            assert.equal(grade(t, baseline.filter(k => k !== target)).status, 'failed', t.at);
        }
        for (const target of t.forbidden) {
            assert.equal(grade(t, baseline.concat(target)).status, 'failed', t.at);
        }
        assert.equal(grade(t, baseline.concat('extra:1:1')).status, 'review', t.at);
    }
});

test('equivalent declarations still report their physical differences', () => {
    for (const t of cases.filter(t => t.anyOf)) {
        for (const target of t.anyOf) {
            const result = grade(t, (t.required || []).concat(target));
            assert.equal(result.status, 'passed', t.at);
            assert.equal(result.added.includes(target), !t.current.includes(target), t.at);
        }
        assert.equal(grade(t, (t.required || []).concat('extra:1:1')).status, 'failed', t.at);
    }
});

test('a partial instance confirms a required target without approving the other candidates', () => {
    for (const t of cases.filter(t => t.partial)) {
        assert.equal(grade(t, t.current).status, 'pending', t.at);
        assert.equal(grade(t, t.current.concat('extra:1:1')).status, 'review', t.at);
        for (const target of t.required) {
            assert.equal(grade(t, t.current.filter(k => k !== target)).status, 'failed', t.at);
        }
    }
});
