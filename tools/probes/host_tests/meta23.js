'use strict';
// The reference is held by the test host. Kwon receives only documents and cursor positions.
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const vscode = require('vscode');
const base = path.resolve(__dirname,'../../build/meta23');
const source = path.resolve('C:/Cpp_Libs/llvm/cpp-reflection-c01c947de5bbc27f8d3b824420cefb3364df9fdb');

function choice(rows) {
    const set = new Set(rows.map(x=>JSON.stringify(x.slice(0,3))));
    if (set.size>1) return false;
    if (!rows.length || rows.some(x=>x[4])) return null;
    return [...set][0];
}

async function locations(doc,line,col,word) {
    const p = new vscode.Position(line-1,col-1);
    assert.equal(doc.lineAt(p).text.slice(p.character,p.character+word.length),word);
    const hits = await vscode.commands.executeCommand('vscode.executeDefinitionProvider',doc.uri,p);
    return hits.map(h=>{
        const pos = (h.range||h.targetRange).start;
        return [path.relative(source,(h.uri||h.targetUri).fsPath).split(path.sep).join('/'),pos.line+1,pos.character+1];
    });
}

exports.run = async function() {
    const report = {vscode:vscode.version,correct:0,total:0,agree:0,agreeCorrect:0,errors:[],
        crossFile:{correct:0,total:0,queries:[]}};
    try {
        const ext = vscode.extensions.getExtension('kwon-local.kwon-cpp-ifc');
        await ext.activate();
        report.extension = ext.packageJSON.version;
        const rows = JSON.parse(fs.readFileSync(path.join(base,'reference.json'),'utf8')).rows;
        const docs = new Map();
        report.closed = [];
        for (const [file,line,col,word,ms,cc] of rows) {
            const a = choice(ms), b = choice(cc);
            if (a===false || b===false || !(a||b) || (a&&b&&a!==b)) continue;
            const expected = JSON.parse(a||b);
            if (!file.endsWith('.hpp') || !expected[0].endsWith('.cpp')) continue;
            const doc = await vscode.workspace.openTextDocument(vscode.Uri.file(path.join(source,file)));
            const target = path.join(source,expected[0]).toLowerCase();
            assert(!vscode.workspace.textDocuments.some(x=>x.uri.fsPath.toLowerCase()===target));
            const actual = await locations(doc,line,col,word);
            report.closed.push({file,line,col,word,expected,actual});
            assert.deepEqual(actual,[expected]);
        }
        assert(report.closed.length>0);
        for (const file of [...new Set(rows.map(r=>r[0]))].sort()) {
            const doc = await vscode.workspace.openTextDocument(vscode.Uri.file(path.join(source,file)));
            assert.equal(doc.languageId,'cpp');
            docs.set(file,doc);
        }
        report.documents = docs.size;
        for (const [file,line,col,word,ms,cc] of rows) {
            const a = choice(ms), b = choice(cc);
            if (a===false || b===false || !(a||b) || (a&&b&&a!==b)) continue;
            const [target,l,c] = JSON.parse(a||b);
            const doc = docs.get(file);
            const places = await locations(doc,line,col,word);
            const ok = places.length===1 && places[0][0].toLowerCase()===target.toLowerCase() &&
                places[0][1]===l && places[0][2]===c;
            report.total++;
            if (file!==target) {
                report.crossFile.total++;
                if (ok) report.crossFile.correct++;
                report.crossFile.queries.push([file,line,col,word,[target,l,c],places]);
            }
            if (a&&b) report.agree++;
            if (ok) {
                report.correct++;
                if (a&&b) report.agreeCorrect++;
            } else report.errors.push([file,line,col,word,[target,l,c],places]);
        }
        assert.equal(report.total,1870);
        assert.equal(report.crossFile.total,175);
        assert(report.correct/report.total>=0.98);
    } catch (e) {
        report.error = String(e.stack);
        throw e;
    } finally {
        fs.writeFileSync(path.join(base,'host-cross.json'),JSON.stringify(report,null,2));
    }
};
