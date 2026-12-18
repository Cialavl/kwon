'use strict';
// Check transport and UTF-16 position conversion independently of the Python harness.
const fs = require('node:fs');
const path = require('node:path');
const vscode = require('vscode');
const assert = require('node:assert/strict');
const dir = path.resolve(__dirname,'../../build/cpp17_compare');
const source = path.resolve('C:/Cpp_Libs/llvm/abseil-cpp-20250814.1');

function position(file,offset) {
    const lines = fs.readFileSync(path.join(source,file)).subarray(0,offset)
        .toString('utf8').replace(/^\uFEFF/,'').split('\n');
    return new vscode.Position(lines.length-1,lines.at(-1).length);
}

exports.run = async function() {
    const report = {vscode:vscode.version,cases:[]};
    try {
        const ext = vscode.extensions.getExtension('kwon-local.kwon-cpp-ifc');
        await ext.activate();
        report.extension = ext.packageJSON.version;
        for (const name of ['base/internal/cycleclock','container/internal/raw_hash_set',
                            'debugging/internal/demangle','strings/ascii']) {
            const file = 'absl/'+name+'.cc';
            const doc = await vscode.workspace.openTextDocument(vscode.Uri.file(path.join(source,file)));
            assert.equal(doc.languageId,'cpp');
            const rows = JSON.parse(fs.readFileSync(path.join(dir,'reference',file+'.json'),'utf8')).rows;
            const kinds = new Set();
            for (const [off,word,target,dest,kind] of rows) {
                if (kinds.has(kind)) continue;
                kinds.add(kind);
                const pos = position(file,off);
                const hits = await vscode.commands.executeCommand('vscode.executeDefinitionProvider',doc.uri,pos);
                const expected = position(target,dest);
                const ok = hits.length===1 &&
                    (hits[0].uri||hits[0].targetUri).fsPath.toLowerCase()===path.join(source,target).toLowerCase() &&
                    (hits[0].range||hits[0].targetRange).start.isEqual(expected);
                report.cases.push({file,word,kind,line:pos.line+1,target,targetLine:expected.line+1,ok});
            }
        }
        report.correct = report.cases.filter(x=>x.ok).length;
    } catch(e) {
        report.error = String(e.stack);
        throw e;
    } finally {
        fs.writeFileSync(path.join(dir,'host.json'),JSON.stringify(report,null,2));
    }
};
