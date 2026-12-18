'use strict';
// Run only with an isolated VS Code profile and a fixture containing the
// consumer's actual installed module commands and its matching source tree.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vscode=require('vscode');

exports.run=async function() {
    const root=vscode.workspace.workspaceFolders[0].uri.fsPath;
    const fixture=JSON.parse(fs.readFileSync(path.join(root,'external-case.json'),'utf8'));
    const ext=vscode.extensions.getExtension('kwon-local.kwon-cpp-ifc');
    const report={version:ext.packageJSON.version,results:[]};
    try {
        await ext.activate();
        for (const caller of [fixture.source,fixture.installed]) {
            const doc=await vscode.workspace.openTextDocument(caller);
            assert.equal(doc.languageId,'cpp');
            assert.equal(vscode.workspace.getWorkspaceFolder(doc.uri),undefined);
            const {calls,declaration,definition}=require('./transition').transition(caller,fixture.declaration,fixture.body);
            for (const {line,character:column} of calls) {
                assert.ok(column>=0);
                for (const op of ['Declaration','Definition','Implementation']) {
                    const hits=await vscode.commands.executeCommand('vscode.execute'+op+'Provider',
                        doc.uri,new vscode.Position(line,column+3));
                    const locations=hits.map(hit=>[(hit.uri||hit.targetUri).fsPath.toLowerCase(),
                        (hit.range||hit.targetSelectionRange).start.line+1]);
                    report.results.push({caller,line:line+1,op,locations});
                    const expected=op==='Declaration' ? [fixture.declaration,declaration.line+1] : [fixture.body,definition.line+1];
                    assert.deepEqual(locations,[[expected[0].toLowerCase(),expected[1]]]);
                }
            }
        }
        report.ok=true;
    } catch(error) {
        report.error=String(error);
        throw error;
    } finally {
        fs.writeFileSync(path.join(root,'results.json'),JSON.stringify(report,null,2));
    }
};
