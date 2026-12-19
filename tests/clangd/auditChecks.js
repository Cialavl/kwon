'use strict';
const fs=require('node:fs');
const path=require('node:path');
const key=p=>path.resolve(p).toLowerCase();
const read=p=>fs.readFileSync(p,'utf8').replace(/^\uFEFF/,'').replace(/\r\n/g,'\n');

function positions(rows) {
    if (!Array.isArray(rows) || !rows.length) throw new Error('missing-or-empty-outline');
    const result=[];
    function walk(symbols) {
        for (const sym of symbols) {
            const pos=(sym.selectionRange||sym.range)?.start;
            if (!Number.isInteger(pos?.line) || !Number.isInteger(pos?.character))
                throw new Error('missing-symbol-position');
            result.push({name:sym.name,pos});
            if (sym.children) walk(sym.children);
        }
    }
    walk(rows);
    return result;
}

function location(file,range) {
    const {start,end}=range;
    return JSON.stringify([key(file),start.line,start.character,end.line,end.character]);
}

// Pair actual returns with raw LSP results. Never equate unrelated copies
// just because their bytes happen to be identical.
function difference(event,returned) {
    if (!event) return 'missing-audit-event';
    if (!Array.isArray(returned) || !returned.length) return 'no-returned-target';
    if (!Array.isArray(event.raw) || !event.raw.length) return 'no-clangd-target';
    const remaining=returned.map(hit=>location(hit.path,hit.range));
    for (const hit of event.raw) {
        let index=remaining.indexOf(location(hit.path,hit.range));
        if (index<0) {
            const mirror=event.aliases?.get(key(hit.path));
            if (mirror && read(hit.path)===read(mirror))
                index=remaining.indexOf(location(mirror,hit.range));
        }
        if (index<0) return 'missing-or-changed-target';
        remaining.splice(index,1);
    }
    if (remaining.length) return 'extra-target';
}

function indexErrors(log) {
    return log.split(/\r?\n/).filter(line=>
        /Failed to (?:compile |build module |write background-index)|index may be incomplete|Indexing .* failed/.test(line));
}

async function waitForIndex(output) {
    // A cold project can take longer than the old fixed 180s deadline.
    // Require an idle notification *after* restore and bound stalled runs.
    let offset=0,deadline=Date.now()+180000;
    while (true) {
        const text=output.text;
        const restored=text.indexOf('Project index: restored');
        if (restored>=0 && text.includes('Background index idle',restored)) return;
        if (text.length>offset && /Indexed |Built module |Project index: restored/.test(text.slice(Math.max(0,offset-32))))
            deadline=Date.now()+180000;
        offset=text.length;
        if (Date.now()>deadline) throw new Error('clangd index stalled');
        await new Promise(r=>setTimeout(r,250));
    }
}

function checkCoverage({files,doneFiles,totalSymbols,compared,exactMatches,astTargetDiffs}) {
    return files>0 && files===doneFiles && totalSymbols>0 && totalSymbols===compared &&
        compared===exactMatches && astTargetDiffs===0;
}

module.exports={positions,difference,indexErrors,checkCoverage,waitForIndex};
