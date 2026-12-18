'use strict';
// Keep all three modes under one VS Code workspace and one Kwon session.
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const vscode = require('vscode');
const root = path.resolve(__dirname,'../../build/standard_matrix');
const modes = [17,20,23];

function anchors(mode,name) {
    const folder = path.join(root,'reference',String(mode),name);
    const read = key => JSON.parse(fs.readFileSync(path.join(folder,key+'.json'),'utf8')).rows;
    const clang = new Map(read('clang').map(([l,c,w,r])=>[JSON.stringify([l,c,w]),r]));
    const rows = [];
    for (const [line,col,word,targets] of read('sbr')) {
        const key = JSON.stringify([line,col,word]);
        const cc = clang.get(key);
        if (!cc || targets.length!==1 || cc.length!==1) continue;
        const [file,row,ch,,generated] = targets[0];
        if (generated || file!=='tests/'+name+'/test.cpp' || row!==cc[0][0] || ch!==cc[0][1]) continue;
        rows.push({key,line,col,word,row,ch});
    }
    return rows;
}

exports.run = async function() {
    const report = {vscode:vscode.version,cases:[]};
    try {
        const kwon = vscode.extensions.getExtension('kwon-local.kwon-cpp-ifc');
        await kwon.activate();
        report.extension = kwon.packageJSON.version;
        const docs = new Map();
        const names = fs.readdirSync(path.join(root,'buffers','17','tests')).sort();
        for (const name of names) {
            for (const mode of modes) {
                const file = path.join(root,'buffers',String(mode),'tests',name,'test.cpp');
                const doc = await vscode.workspace.openTextDocument(vscode.Uri.file(file));
                assert.equal(doc.languageId,'cpp');
                docs.set(mode+name,doc);
            }
        }
        report.documents = docs.size;
        for (const name of names) {
            const seen = new Set();
            for (const mode of modes) {
                const doc = docs.get(mode+name);
                const rows = anchors(mode,name);
                // First consensus anchor, plus the first that did not occur
                // in a lower language mode. Never select by Kwon's prediction.
                const checks = new Set([rows[0],rows.find(x=>!seen.has(x.key))]);
                for (const row of rows) seen.add(row.key);
                for (const x of checks) {
                    if (!x) continue;
                    const pos = new vscode.Position(x.line-1,x.col-1);
                    assert.equal(doc.getText(doc.getWordRangeAtPosition(pos)),x.word);
                    const hits = await vscode.commands.executeCommand('vscode.executeDefinitionProvider',doc.uri,pos);
                    const actual = hits.map(h=>[(h.uri||h.targetUri).fsPath,(h.range||h.targetRange).start]);
                    const ok = actual.length===1 && actual[0][0].toLowerCase()===doc.uri.fsPath.toLowerCase() &&
                        actual[0][1].isEqual(new vscode.Position(x.row-1,x.ch-1));
                    report.cases.push({mode,name,...x,actual,ok});
                }
            }
        }
        report.correct = report.cases.filter(x=>x.ok).length;
        assert.equal(report.documents,27);
        assert.equal(report.correct,report.cases.length);
    } catch(e) {
        report.error = String(e.stack);
        throw e;
    } finally {
        fs.writeFileSync(path.join(root,'host.json'),JSON.stringify(report,null,2));
    }
};
